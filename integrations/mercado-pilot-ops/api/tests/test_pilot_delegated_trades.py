import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from backend import pilot_delegated_trades, pilot_ops, pilot_server
from backend.pilot_store import now, password_hash, store
from tests.totp_fixture import operator_code


class DelegatedOrdersTests(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory(dir=Path(".runtime").resolve()))
        self.password = "delegated-test-secret-2026"
        self.admin_login = "admin-delegated@example.test"
        self.enterContext(patch.dict(os.environ, {
            "TRADING_PILOT_DB_PATH": str(Path(temporary) / "delegated.sqlite3"),
            "PILOT_ADMIN_LOGIN": self.admin_login, "PILOT_ADMIN_PASSWORD": self.password,
            "PILOT_MARKET_MODE": "demo", "PILOT_ECB_FX": "0", "PILOT_STOCKS_ONLY": "1",
            "PILOT_STOCK_SESSIONS": "0", "PILOT_REQUIRE_FRESH_QUOTES": "0",
            "PILOT_TUNNEL_MODE": "invite", "PILOT_MANAGED_INVITES_ONLY": "1",
            "PILOT_TOTP_KEY": "ad"*32,
        }))
        self.public = self.enterContext(TestClient(pilot_server.app))
        self.ops = self.enterContext(TestClient(pilot_ops.app, raise_server_exceptions=False))
        self.admin = self.login(self.admin_login, self.password)
        self.owner, self.customer = self.register("delegated-customer@example.test")

    def login(self, login, password, account=None):
        response = self.ops.post("/api/ops/login", json={"login": login, "password": password,
            **({"totp_code":operator_code(account)} if account else {})})
        self.assertEqual(response.status_code, 200, response.text)
        return {"Authorization": f"Bearer {response.json()['token']}"}

    def register(self, login):
        invite = self.ops.post("/api/ops/invites", headers=self.admin, json={"region": "MX"})
        self.assertEqual(invite.status_code, 201, invite.text)
        response = self.public.post("/api/pilot/register", json={
            "login": login, "password": self.password, "invite": invite.json()["code"],
        })
        self.assertEqual(response.status_code, 201, response.text)
        headers = {"Authorization": f"Bearer {response.json()['token']}"}
        return self.public.get("/api/pilot/me", headers=headers).json()["id"], headers

    def suboperator(self, name, permissions):
        login = f"{name}@example.test"
        response = self.ops.post("/api/ops/subaccounts", headers=self.admin, json={
            "login": login, "customer_ids": [self.owner], "permissions": permissions,
        })
        self.assertEqual(response.status_code, 201, response.text)
        account = response.json()
        return account["id"], self.login(login, account["initial_password"], account)

    def order(self, **fields):
        return {"id": str(uuid4()), "market": "US", "symbol": "AAPL", "route": "local",
                "side": "buy", "kind": "market", "quantity": 1, "reason": "客户确认模拟买入", **fields}

    def submit(self, order, *, headers=None, owner=None):
        return self.ops.post(f"/api/ops/customers/{owner or self.owner}/delegated-orders",
                             headers=headers if headers is not None else self.admin, json=order)

    def assert_error(self, response, code, detail):
        self.assertEqual(response.status_code, code, response.text)
        self.assertEqual(response.json()["detail"], detail)

    def account_state(self):
        with store() as db:
            return tuple(db.execute(query, parameters).fetchone()[0] for query, parameters in (
                ("SELECT cash FROM pilot_wallets WHERE user_id=? AND route='local' AND market='US'", (self.owner,)),
                ("SELECT COUNT(*) FROM pilot_positions WHERE user_id=?", (self.owner,)),
                ("SELECT COUNT(*) FROM pilot_orders WHERE user_id=?", (self.owner,)),
                ("SELECT COUNT(*) FROM pilot_audit WHERE action='delegated_order'", ()),
                ("SELECT COUNT(*) FROM pilot_sessions", ()),
            ))

    def test_admin_order_and_concurrent_retry_share_one_fill_and_one_audit(self):
        order = self.order(reason="  客户确认模拟买入  ")
        before = self.account_state()
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(self.submit, (order, order)))
        for response in responses:
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["status"], "filled")
            self.assertTrue(response.json()["delegated"])
        self.assertEqual(responses[0].json(), responses[1].json())
        created = responses[0].json()
        self.assertEqual(self.account_state(), (before[0] - created["fill_price"], 1, 1, 1, before[4]))
        client_receipt = self.public.get(f"/api/pilot/orders/{order['id']}", headers=self.customer)
        self.assertEqual(client_receipt.status_code, 200, client_receipt.text)
        self.assertTrue(client_receipt.json()["delegated"])
        self.assertIsNone(client_receipt.json()["reason"])
        self.assertNotIn("actor", client_receipt.json())
        audit = self.ops.get("/api/ops/audit", headers=self.admin).json()["items"][0]
        self.assertEqual((audit["action"], audit["actor"], audit["user_id"], audit["order_id"], audit["reason"]),
                         ("delegated_order", self.admin_login, self.owner, order["id"], "客户确认模拟买入"))
        self.assert_error(self.submit(order | {"reason": "不同理由"}), 409, "order_conflict")

    def test_suboperator_needs_assignment_and_trade_permission_at_write(self):
        user_id, trade = self.suboperator("trade-only", ["trade"])
        _, read = self.suboperator("read-only", ["orders", "funding"])
        other, _ = self.register("out-of-scope@example.test")
        before = self.account_state()
        self.assert_error(self.submit(self.order(), headers=trade, owner=other), 404, "invalid_identity")
        self.assert_error(self.submit(self.order(), headers=read), 403, "suboperator_permission_required")
        self.assert_error(self.submit(self.order(), headers=self.customer), 401, "session_expired")
        self.assertEqual(self.account_state(), before)
        placed = self.order(kind="limit", limit_price=1)
        response = self.submit(placed, headers=trade)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "pending")
        audit = self.ops.get("/api/ops/audit", headers=self.admin).json()["items"][0]
        self.assertEqual(audit["actor"], "trade-only@example.test")
        self.assert_error(self.submit(placed), 409, "order_conflict")

        original = pilot_delegated_trades.find_quote

        def revoke_after_read(market, symbol):
            asset = original(market, symbol)
            with store(write=True) as db:
                db.execute("DELETE FROM pilot_suboperator_customers WHERE operator_id=?", (user_id,))
            return asset

        before = self.account_state()
        with patch.object(pilot_delegated_trades, "find_quote", side_effect=revoke_after_read):
            self.assert_error(self.submit(self.order(), headers=trade), 404, "invalid_identity")
        self.assertEqual(self.account_state(), before)

    def test_inputs_and_legacy_operator_cannot_delegate_a_self_order(self):
        with store(write=True) as db:
            db.execute("INSERT INTO pilot_users(login,password,role,created) VALUES (?,?,'operator',?)",
                       ("legacy@example.test", password_hash(self.password), now()))
        legacy = self.login("legacy@example.test", self.password)
        self.assert_error(self.submit(self.order(), headers=legacy), 403, "delegated_trade_required")
        for fields in ({"route": "paper"}, {"funding_quote_id": str(uuid4())}, {"reason": " "}, {"reason": "\0原因"},
                       {"customer_password": self.password}, {"quantity": "1"}):
            self.assertEqual(self.submit(self.order(**fields)).status_code, 422)
        order = self.order()
        response = self.public.post("/api/pilot/orders", headers=self.customer,
                                    json={key: value for key, value in order.items() if key != "reason"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assert_error(self.submit(order), 409, "order_conflict")

    def test_order_and_wallet_roll_back_when_audit_write_fails(self):
        with store(write=True) as db:
            db.execute("""CREATE TRIGGER reject_delegated_audit BEFORE INSERT ON pilot_delegated_orders
                BEGIN SELECT RAISE(ABORT,'test audit rejection'); END""")
        before = self.account_state()
        order = self.order()
        response = self.submit(order)
        self.assertEqual(response.status_code, 500, response.text)
        self.assertEqual(self.account_state(), before)
        with store(write=True) as db:
            db.execute("DROP TRIGGER reject_delegated_audit")
        response = self.submit(order)
        self.assertEqual(response.status_code, 200, response.text)

    def test_existing_stock_controls_and_locked_shares_apply(self):
        placed = self.submit(self.order())
        self.assertEqual(placed.status_code, 200, placed.text)
        with store(write=True) as db:
            db.execute("UPDATE pilot_wallets SET cash=0 WHERE user_id=? AND route='local' AND market='US'", (self.owner,))
        self.assert_error(self.submit(self.order()), 409, "insufficient_cash")
        self.assert_error(self.submit(self.order(side="sell", quantity=2)), 409, "insufficient_shares")
        block_id, timestamp = str(uuid4()), now()
        with store(write=True) as db:
            db.execute("""INSERT INTO pilot_block_orders
                (id,user_id,offer_id,market,symbol,currency,quantity,price,status,created,expires,updated)
                VALUES (?,?,'locked-fixture','US','AAPL','USD',1,1,'filled',?,?,?)""",
                       (block_id, self.owner, timestamp, timestamp + 3600, timestamp))
            db.execute("INSERT INTO pilot_block_terms(order_id,days,locked_until) VALUES (?,1,?)",
                       (block_id, timestamp + 86400))
        self.assert_error(self.submit(self.order(side="sell")), 409, "insufficient_shares")
        with store(write=True) as db:
            db.execute("""INSERT INTO pilot_stock_controls(market,symbol,status,actor,updated)
                SELECT 'US','AAPL','paused',id,? FROM pilot_users WHERE login=?""", (now(), self.admin_login))
        self.assert_error(self.submit(self.order()), 409, "stock_paused")
        with store(write=True) as db:
            db.execute("UPDATE pilot_block_terms SET released=? WHERE order_id=?", (timestamp, block_id))
        sold = self.submit(self.order(side="sell"))
        self.assertEqual(sold.status_code, 200, sold.text)
        self.assertEqual(sold.json()["status"], "filled")


if __name__ == "__main__":
    unittest.main()
