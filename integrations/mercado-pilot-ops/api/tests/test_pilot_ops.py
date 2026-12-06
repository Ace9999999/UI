import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from backend import pilot_ops, pilot_server
from backend.pilot_store import initialize, now, password_hash, session_fingerprint, store
from tests.totp_fixture import operator_code


class OperationsTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory(dir=Path(".runtime").resolve()))
        self.enterContext(patch.dict(os.environ, {
            "TRADING_PILOT_DB_PATH": str(Path(directory) / "isolated.sqlite3"),
            "PILOT_ADMIN_LOGIN": "admin@example.test", "PILOT_ADMIN_PASSWORD": "isolated-test-password",
            "PILOT_MARKET_MODE": "demo", "PILOT_ECB_FX": "0", "PILOT_TUNNEL_MODE": "invite",
            "PILOT_INVITE_CODE": "legacy-fixture-shared", "PILOT_MANAGED_INVITES_ONLY": "1",
            "PILOT_TOTP_KEY": "ad"*32,
        }))
        self.public = self.enterContext(TestClient(pilot_server.app))
        self.private = self.enterContext(TestClient(pilot_ops.app))
        with store(write=True) as db:
            db.execute("INSERT INTO pilot_users(login,password,role,created) VALUES (?,?,'operator',?)",
                       ("readonly@example.test", password_hash("isolated-test-password"), now()))
        self.admin = self.login("admin")
        self.operator = self.login("readonly")

    def login(self, name):
        response = self.private.post("/api/ops/login", json={
            "login": f"{name}@example.test", "password": "isolated-test-password"})
        self.assertEqual(response.status_code, 200, response.text)
        return {"Authorization": "Bearer " + response.json()["token"]}

    def invite(self, region="MX"):
        response = self.private.post("/api/ops/invites", headers=self.admin, json={"region": region})
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def register(self, invite, name="client@example.test"):
        return self.public.post("/api/pilot/register", json={
            "login": name, "password": "isolated-test-password", "invite": invite})

    def test_customer_login_failures_cannot_lock_out_operations(self):
        wrong = {"login": "admin@example.test", "password": "wrong-password"}
        codes = [self.public.post("/api/pilot/login", json=wrong).status_code for _ in range(13)]
        self.assertEqual(codes[-1], 429, codes)
        self.login("admin")

    def test_customer_login_does_not_confirm_operations_passwords(self):
        for name in ("admin", "readonly"):
            answers = [self.public.post("/api/pilot/login", json={
                "login": f"{name}@example.test", "password": password})
                for password in ("isolated-test-password", "wrong-password")]
            self.assertEqual([(r.status_code, r.json()) for r in answers],
                             [(401, {"detail": "bad_login"})] * 2)

    def test_session_isolation_between_customer_and_operations(self):
        result = self.register(self.invite()["code"])
        self.assertEqual(result.status_code, 201, result.text)
        registered = {"Authorization": "Bearer " + result.json()["token"]}
        password = "isolated-test-password"
        with store() as db:
            count = db.execute("SELECT COUNT(*) FROM pilot_sessions").fetchone()[0]
        for name in ("admin", "readonly"):
            result = self.public.post("/api/pilot/login", json={"login": f"{name}@example.test", "password": password})
            self.assertEqual(result.status_code, 401, result.text)
        result = self.private.post("/api/ops/login", json={"login": "client@example.test", "password": password})
        self.assertEqual(result.status_code, 403, result.text)
        with store() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM pilot_sessions").fetchone()[0], count)

        result = self.public.post("/api/pilot/login", json={"login": "client@example.test", "password": password})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["role"], "tester")
        client = {"Authorization": "Bearer " + result.json()["token"]}
        for session in (registered, client):
            self.assertEqual(self.public.get("/api/pilot/me", headers=session).status_code, 200)
            self.assertEqual(self.private.get("/api/ops/customers", headers=session).status_code, 401)
            self.assertEqual(self.private.post("/api/ops/logout", headers=session).status_code, 401)
            self.assertEqual(self.public.get("/api/pilot/me", headers=session).status_code, 200)
        for session in (self.admin, self.operator):
            for path in ("/me", "/portfolio", "/markets", "/funding/transactions"):
                self.assertEqual(self.public.get("/api/pilot" + path, headers=session).status_code, 401)
            self.assertEqual(self.public.post("/api/pilot/logout", headers=session).status_code, 401)
            self.assertEqual(self.private.get("/api/ops/customers", headers=session).status_code, 200)

        with store(write=True) as db:
            db.execute("UPDATE pilot_users SET role='operator' WHERE login='client@example.test'")
            db.execute("UPDATE pilot_users SET role='tester' WHERE login='readonly@example.test'")
        self.assertEqual(self.private.get("/api/ops/customers", headers=client).status_code, 401)
        self.assertEqual(self.public.get("/api/pilot/me", headers=self.operator).status_code, 401)
        self.assertEqual(self.public.get("/api/pilot/me", headers=client).status_code, 401)
        self.assertEqual(self.private.get("/api/ops/customers", headers=self.operator).status_code, 401)
        self.assertEqual(self.private.post("/api/ops/logout", headers=self.admin).status_code, 200)
        self.assertEqual(self.private.get("/api/ops/customers", headers=self.admin).status_code, 401)

    def test_v7_invalidates_legacy_sessions_and_can_restart_with_new_sessions(self):
        result = self.register(self.invite()["code"])
        self.assertEqual(result.status_code, 201, result.text)
        legacy = {"legacy-customer": "client@example.test", "legacy-ops": "admin@example.test"}
        with store(write=True) as db:
            db.execute("DELETE FROM pilot_schema_versions WHERE version > 6")
            for token, login in legacy.items():
                db.execute("INSERT INTO pilot_sessions SELECT ?, id, ? FROM pilot_users WHERE login=?",
                           (session_fingerprint(token), now() + 3600, login))
        for token in legacy:
            auth = {"Authorization": "Bearer " + token}
            self.assertEqual(self.public.get("/api/pilot/me", headers=auth).status_code, 401)
            self.assertEqual(self.private.get("/api/ops/customers", headers=auth).status_code, 401)
        initialize()
        with store() as db:
            self.assertEqual(
                [row[0] for row in db.execute("SELECT version FROM pilot_schema_versions ORDER BY version")],
                list(range(1, 27)),
            )
            self.assertEqual(db.execute("SELECT COUNT(*) FROM pilot_sessions").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM pilot_wallets").fetchone()[0], 3)
        admin = self.login("admin")
        initialize()
        self.assertEqual(self.private.get("/api/ops/customers", headers=admin).status_code, 200)
        with store() as db:
            # The previous version compares the unscoped SHA-256 of the presented token.
            digest = session_fingerprint(admin["Authorization"].removeprefix("Bearer "))
            self.assertIsNone(db.execute("SELECT 1 FROM pilot_sessions WHERE token=?", (digest,)).fetchone())

    def test_invitation_is_region_checked_and_redeemed_once(self):
        self.assertEqual(self.register("legacy-fixture-shared").status_code, 403)
        invite = self.invite()
        self.assertEqual(self.register(invite["code"], "+40700123456").status_code, 403)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda n: self.register(invite["code"], f"client-{n}@example.test"), range(2)))
        self.assertEqual(sorted(res.status_code for res in results), [201, 403])
        rows = self.private.get("/api/ops/invites", headers=self.operator).json()
        self.assertEqual((rows[0]["id"], rows[0]["status"]), (invite["id"], "redeemed"))
        self.assertNotIn(invite["code"], str(rows))
        wallets = self.private.get(f"/api/ops/customers/{rows[0]['redeemed_by']}", headers=self.operator).json()["wallets"]
        self.assertEqual({wallet["currency"] for wallet in wallets}, {"USD", "MXN", "RON"})
        stopped = self.invite("RO")
        self.assertEqual(self.private.post(f"/api/ops/invites/{stopped['id']}/disable", headers=self.admin).status_code, 200)
        self.assertEqual(self.register(stopped["code"]).status_code, 403)
        expired = self.invite()
        with patch("backend.pilot.now", return_value=expired["expires"]):
            self.assertEqual(self.register(expired["code"]).status_code, 403)

    def test_product_controls_require_administrator_and_preserve_customer_session_on_migration(self):
        result = self.register(self.invite()["code"])
        self.assertEqual(result.status_code, 201, result.text)
        client = {"Authorization": "Bearer " + result.json()["token"]}
        path = "/api/ops/product-controls/stock"
        for headers, status in (({}, 401), (client, 401), (self.operator, 403)):
            self.assertEqual(self.private.get(path, headers=headers).status_code, status)
            response = self.private.post(path, headers=headers, json={"action": "pause", "market": "US", "symbol": "AAPL"})
            self.assertEqual(response.status_code, status, response.text)
        with store(write=True) as db:
            db.execute("DROP TABLE pilot_stock_controls")
            db.execute("DROP TABLE pilot_wallet_controls")
            db.execute("DROP TABLE pilot_offer_applications")
            db.execute("DROP TABLE pilot_offer_controls")
            db.execute("DELETE FROM pilot_schema_versions WHERE version=11")
        initialize()
        initialize()
        self.assertEqual(self.private.get(path, headers=self.admin).status_code, 200)
        self.assertEqual(self.public.get("/api/pilot/me", headers=client).status_code, 200)
        with store() as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM pilot_wallets").fetchone()[0], 3)

    def test_product_controls_change_customer_catalog_and_quant_transfers(self):
        response = self.register(self.invite()["code"])
        self.assertEqual(response.status_code, 201, response.text)
        client = {"Authorization": "Bearer " + response.json()["token"]}
        owner = self.public.get("/api/pilot/me", headers=client).json()["id"]
        path = "/api/ops/product-controls"
        stock = {"market": "US", "symbol": "AAPL"}
        wallet = {"owner": owner, "currency": "USD"}

        def action(kind, verb, data, status=200):
            response = self.private.post(f"{path}/{kind}", headers=self.admin, json={"action": verb, **data})
            self.assertEqual(response.status_code, status, response.text)
            return response.json()

        def market():
            data = self.public.get("/api/pilot/markets", headers=client).json()
            return next(group for group in data["markets"] if group["code"] == "US")

        def order(side):
            return self.public.post("/api/pilot/orders", headers=client, json={
                **stock, "id": str(uuid4()), "route": "local", "side": side, "kind": "market", "quantity": 1,
            })

        self.assertEqual(order("buy").json()["status"], "filled")
        action("stock", "pause", stock)
        self.assertFalse(next(row for row in market()["assets"] if row["symbol"] == "AAPL")["buy_enabled"])
        self.assertEqual(order("buy").json(), {"detail": "stock_paused"})
        action("stock", "withdraw", stock)
        group = market()
        self.assertNotIn("AAPL", [row["symbol"] for row in group["assets"]])
        self.assertIn("AAPL", [row["symbol"] for row in group["exit_assets"]])
        self.assertEqual(order("sell").json()["status"], "filled")
        self.assertEqual(self.public.get("/api/pilot/chart/US/AAPL", headers=client).status_code, 404)
        action("stock", "publish", stock)
        self.assertIn("AAPL", [row["symbol"] for row in market()["assets"]])

        def transfer(verb):
            return self.public.post("/api/pilot/quant/allocations", headers=client, json={
                "id": str(uuid4()), "currency": "USD", "action": verb, "amount": 100,
            })

        action("quant", "open", wallet)
        self.assertEqual(transfer("add").status_code, 200)
        action("quant", "pause", wallet)
        self.assertEqual(transfer("add").json(), {"detail": "quant_wallet_restricted"})
        self.assertEqual(action("quant", "close", wallet, 409), {"detail": "quant_wallet_funded"})
        self.assertEqual(transfer("remove").status_code, 200)
        self.assertEqual(action("quant", "close", wallet)["item"]["status"], "closed")

    def test_managed_offers_flow_between_customer_and_operator_with_ledger(self):
        response = self.register(self.invite()["code"])
        self.assertEqual(response.status_code, 201, response.text)
        client = {"Authorization": "Bearer " + response.json()["token"]}
        outsider_response = self.register(self.invite()["code"], "outsider@example.test")
        self.assertEqual(outsider_response.status_code, 201, outsider_response.text)
        outsider = {"Authorization": "Bearer " + outsider_response.json()["token"]}
        owner = self.public.get("/api/pilot/me", headers=client).json()["id"]
        stamp = now()
        shared = {"title": {"es-MX": "Ensayo", "ro-RO": "Probă"}, "opens": stamp - 30,
                  "closes": stamp + 60, "customer_ids": [owner]}

        def change(kind, action, status=200, **data):
            response = self.private.post(f"/api/ops/product-controls/{kind}", headers=self.admin,
                                         json={"action": action, **data})
            self.assertEqual(response.status_code, status, response.text)
            return response.json()

        def offer(kind, **terms):
            key = change(kind, "save", **shared, **terms)["item"]["id"]
            self.assertEqual(change(kind, "publish", id=key)["item"]["status"], "published")
            return key

        fund = offer("fund", currency="MXN", nav=100, min_amount=100, max_amount=1000, capacity=1000)
        visible = self.public.get("/api/pilot/funds", headers=client).json()["products"]
        hidden = self.public.get("/api/pilot/funds", headers=outsider).json()["products"]
        self.assertIn(fund, [row["id"] for row in visible])
        self.assertNotIn(fund, [row["id"] for row in hidden])
        identifier = str(uuid4())
        response = self.public.post(f"/api/pilot/funds/{fund}/subscriptions", headers=client,
                                    json={"id": identifier, "amount": 100})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["subscription"]["review_status"], "pending")
        change("fund", "pause", id=fund)
        rejected = self.private.post("/api/ops/product-controls/applications", headers=self.admin,
                                     json={"action": "reject", "kind": "fund", "id": identifier})
        self.assertEqual(rejected.status_code, 200, rejected.text)
        fund_state = self.public.get("/api/pilot/funds", headers=client).json()
        self.assertEqual(fund_state["offer_titles"][fund], shared["title"])
        self.assertNotIn(fund, self.public.get("/api/pilot/funds", headers=outsider).json()["offer_titles"])
        ledger = fund_state["ledger"]
        self.assertEqual(sum(row["hold_delta"] for row in ledger if row["subscription_id"] == identifier), 0)

        block = offer("block", market="US", symbol="AAPL", price=100, lot=1, max_quantity=10, capacity=10)
        identifier = str(uuid4())
        response = self.public.post(f"/api/pilot/block-trades/{block}/orders", headers=client,
                                    json={"id": identifier, "quantity": 2, "price": 100})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["order"]["review_status"], "pending")
        self.assertEqual(self.public.post(f"/api/pilot/block-trades/orders/{identifier}/confirm", headers=client).status_code, 409)
        approved = self.private.post("/api/ops/product-controls/applications", headers=self.admin,
                                     json={"action": "approve", "kind": "block", "id": identifier})
        self.assertEqual(approved.status_code, 200, approved.text)
        state = self.public.get("/api/pilot/block-trades", headers=client).json()
        self.assertEqual(next(row for row in state["orders"] if row["id"] == identifier)["status"], "filled")

        ipo = offer("ipo", currency="USD", price=100, max_quantity=10, supply=10, allocates=stamp + 60)
        identifier = str(uuid4())
        response = self.public.post(f"/api/pilot/ipos/{ipo}/subscriptions", headers=client,
                                    json={"id": identifier, "quantity": 3, "price": 100})
        self.assertEqual(response.status_code, 200, response.text)
        request = {"action": "approve", "kind": "ipo", "id": identifier, "quantity": 2}
        self.assertEqual(self.private.post("/api/ops/product-controls/applications", headers=self.admin, json=request).status_code, 409)
        with patch("backend.pilot_ops.now", return_value=stamp + 61):
            approved = self.private.post("/api/ops/product-controls/applications", headers=self.admin, json=request)
        self.assertEqual(approved.status_code, 200, approved.text)
        state = self.public.get("/api/pilot/ipos", headers=client).json()
        self.assertEqual(state["offer_titles"][ipo], shared["title"])
        self.assertEqual(next(row for row in state["subscriptions"] if row["id"] == identifier)["allocated"], 2)
        self.assertEqual(sum(row["hold_delta"] for row in state["ledger"] if row["subscription_id"] == identifier), 0)

    def test_fund_redemption_reconciles_portfolio_wallet_and_history_after_restart(self):
        result = self.register(self.invite()["code"])
        self.assertEqual(result.status_code, 201, result.text)
        client = {"Authorization": "Bearer " + result.json()["token"]}
        outsider_result = self.register(self.invite()["code"], "other@example.test")
        outsider = {"Authorization": "Bearer " + outsider_result.json()["token"]}
        owner = self.public.get("/api/pilot/me", headers=client).json()["id"]
        identifier = str(uuid4())
        stamp = now()
        with patch("backend.pilot.now", return_value=stamp):
            response = self.public.post("/api/pilot/funds/diversified/subscriptions", headers=client,
                                        json={"id": identifier, "amount": 10000})
        self.assertEqual(response.status_code, 200, response.text)
        endpoint = f"/api/pilot/funds/subscriptions/{identifier}/redeem"
        payload = {"id": str(uuid4()), "units": 30000}
        self.assertEqual(self.public.post(endpoint, headers=client, json=payload).status_code, 409)
        self.assertEqual(self.public.post(endpoint, headers=outsider, json=payload).status_code, 404)
        with patch("backend.pilot.now", return_value=stamp + 61):
            first = self.public.post(endpoint, headers=client, json=payload)
            self.assertEqual(first.status_code, 200, first.text)
            self.assertEqual(first.json()["redemption"]["cash"], 3000)
            self.assertEqual(first.json()["subscriptions"][0]["remaining_units"], 70000)
            self.assertEqual(first.json()["available"]["MXN"], 993000)
            initialize()
            duplicate = self.public.post(endpoint, headers=client, json=payload)
            self.assertEqual(duplicate.json()["available"]["MXN"], 993000)
            self.assertEqual(self.public.post(endpoint, headers=client, json=payload | {"units": 30001}).status_code, 409)
            overflow = self.public.post(endpoint, headers=client, json={"id": str(uuid4()), "units": 70001})
            self.assertEqual(overflow.status_code, 409)
            second = self.public.post(endpoint, headers=client, json={"id": str(uuid4()), "units": 70000})
        self.assertEqual(second.status_code, 200, second.text)
        self.assertEqual(second.json()["available"]["MXN"], 1000000)
        statement = self.public.get("/api/pilot/funding/transactions?currency=MXN", headers=client).json()
        self.assertEqual(sorted(r["cash_delta"] for r in statement["events"] if r["event"] == "redeem"), [3000, 7000])
        ops = self.private.get(f"/api/ops/customers/{owner}/products", headers=self.admin).json()
        self.assertEqual(ops["funds"][0]["remaining_units"], 0)

    def test_subaccounts_scope_assignment_and_revoke_credentials(self):
        owners = []
        for email in ("client@example.test", "other@example.test"):
            result = self.register(self.invite()["code"], email)
            self.assertEqual(result.status_code, 201, result.text)
            bearer = {"Authorization": "Bearer " + result.json()["token"]}
            owners.append(self.public.get("/api/pilot/me", headers=bearer).json()["id"])
        visible, hidden = owners
        path = "/api/ops/subaccounts"
        login = "delegate@example.test"
        form = {"login": login, "customer_ids": [visible]}
        self.assertEqual(self.private.post(path, headers=self.operator, json=form).status_code, 403)
        response = self.private.post(path, headers=self.admin, json=form)
        self.assertEqual(response.status_code, 201, response.text)
        account = response.json()
        url = f"{path}/{account['id']}"
        password = account["initial_password"]
        self.assertNotIn(password, self.private.get(path, headers=self.admin).text)

        def sign_in(secret, window=0):
            return self.private.post("/api/ops/login", json={"login": login, "password": secret,
                                                             "totp_code": operator_code(account, window)})

        def headers(result):
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json()["role"], "suboperator")
            return {"Authorization": "Bearer " + result.json()["token"]}

        actor = headers(sign_in(password, -1))
        self.assertEqual(self.public.post("/api/pilot/login", json={"login": login, "password": password}).status_code, 401)
        self.assertEqual([r["id"] for r in self.private.get("/api/ops/customers", headers=actor).json()], [visible])
        self.assertEqual([r["id"] for r in self.private.get("/api/ops/dashboard", headers=actor).json()["customers"]], [visible])
        for suffix in ("", "/funding", "/orders", "/products", f"/orders/{uuid4()}"):
            self.assertEqual(self.private.get(f"/api/ops/customers/{hidden}{suffix}", headers=actor).status_code, 404)
        self.assertEqual(self.private.get(f"/api/ops/customers/{visible}/funding", headers=actor).status_code, 200)
        for route in ("/invites", "/content", "/audit", "/subaccounts", "/product-controls/fund"):
            self.assertEqual(self.private.get("/api/ops" + route, headers=actor).status_code, 403)

        self.assertEqual(self.private.patch(url, headers=self.admin, json={"customer_ids": [hidden]}).status_code, 200)
        self.assertEqual(self.private.get(f"/api/ops/customers/{visible}", headers=actor).status_code, 404)
        self.assertEqual(self.private.get(f"/api/ops/customers/{hidden}", headers=actor).status_code, 200)
        changed = self.private.post(url + "/reset-password", headers=self.admin).json()["initial_password"]
        self.assertEqual(self.private.get("/api/ops/customers", headers=actor).status_code, 401)
        self.assertEqual(sign_in(password).status_code, 401)
        actor = headers(sign_in(changed))
        self.assertEqual(self.private.patch(url, headers=self.admin, json={"enabled": False}).status_code, 200)
        self.assertEqual(self.private.get("/api/ops/customers", headers=actor).status_code, 401)
        self.assertEqual(sign_in(changed).status_code, 401)
        self.assertEqual(self.private.patch(url, headers=self.admin, json={"enabled": True}).status_code, 200)
        headers(sign_in(changed, 1))

    def test_admin_can_add_and_publish_a_new_simulated_stock(self):
        result = self.register(self.invite()["code"])
        client = {"Authorization": "Bearer " + result.json()["token"]}
        path = "/api/ops/product-controls/stock"
        stock = {"market": "US", "symbol": "PILOTTEST"}
        data = {"action": "save", **stock, "name": "Isolated fixture", "exchange": "Simulation", "price": 1200}

        def trade(side):
            return self.public.post("/api/pilot/orders", headers=client, json={
                **stock, "id": str(uuid4()), "route": "local", "side": side, "kind": "market", "quantity": 1,
            })

        self.assertEqual(self.private.post(path, headers=self.operator, json=data).status_code, 403)
        draft = self.private.post(path, headers=self.admin, json=data)
        self.assertEqual(draft.status_code, 200, draft.text)
        self.assertEqual(draft.json()["item"]["status"], "delisted")
        self.assertEqual(trade("buy").status_code, 409)
        self.assertEqual(self.private.post(path, headers=self.admin, json=data).status_code, 409)
        self.assertEqual(self.private.post(path, headers=self.admin, json={"action": "publish", **stock}).status_code, 200)
        response = self.public.get("/api/pilot/chart/US/PILOTTEST", headers=client)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()["candles"])
        response = trade("buy")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "filled")
        portfolio = self.public.get("/api/pilot/portfolio", headers=client).json()
        self.assertEqual([(row["symbol"], row["quantity"]) for row in portfolio["positions"]], [("PILOTTEST", 1)])
        with patch.dict(os.environ, {"PILOT_US_DATA_SOURCE": "disabled"}):
            self.assertEqual(trade("buy").json(), {"detail": "stock_demo_only"})
            self.assertEqual(self.public.get("/api/pilot/chart/US/PILOTTEST", headers=client).json()["candles"], [])
        self.assertEqual(self.private.post(path, headers=self.admin, json={"action": "withdraw", **stock}).status_code, 200)
        self.assertEqual(trade("sell").json()["status"], "filled")

    def test_cn_features_upgrade_preserves_v11_pending_business_and_sessions(self):
        registered = self.register(self.invite()["code"])
        self.assertEqual(registered.status_code, 201, registered.text)
        client = {"Authorization": "Bearer " + registered.json()["token"]}
        identifier = str(uuid4())
        payload = {"id": identifier, "amount": 10000}
        clock = now()
        with patch("backend.pilot.now", return_value=clock):
            response = self.public.post("/api/pilot/funds/diversified/subscriptions", headers=client, json=payload)
            self.assertEqual(response.status_code, 200, response.text)
            before = self.public.get("/api/pilot/funds", headers=client).json()
            with store(write=True) as db:
                for table in ("pilot_fund_redemptions", "pilot_suboperator_audit", "pilot_suboperator_customers",
                              "pilot_suboperators", "pilot_stock_catalog", "pilot_fund_terms", "pilot_block_terms"):
                    db.execute(f"DROP TABLE {table}")
                db.execute("DELETE FROM pilot_schema_versions WHERE version>=12")
            initialize()
            initialize()
            after = self.public.get("/api/pilot/funds", headers=client)
        self.assertEqual(after.status_code, 200, after.text)
        self.assertEqual(after.json(), before)
        with store() as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_term_fund_uses_frozen_tier_and_pays_once_at_maturity(self):
        result = self.register(self.invite()["code"])
        client = {"Authorization": "Bearer " + result.json()["token"]}
        path = "/api/ops/product-controls/fund"
        stamp = now()
        with store(write=True) as db:
            db.execute("UPDATE pilot_sessions SET expires=? WHERE token=?",
                       (stamp+172800, "v1:customer:"+session_fingerprint(result.json()["token"])))
        form = {"action":"save", "title":{"es-MX":"Plazo de prueba", "ro-RO":"Fond de probă"},
                "opens":stamp-10, "closes":stamp+86400, "currency":"MXN", "nav":100, "min_amount":1000,
                "max_amount":2000, "capacity":3000,
                "tiers":[{"principal":1000, "days":1, "profit_bps":500}, {"principal":2000, "days":2, "profit_bps":1000}]}
        response = self.private.post(path, headers=self.admin, json=form)
        self.assertEqual(response.status_code, 200, response.text)
        fund = response.json()["item"]["id"]
        self.assertEqual(self.private.post(path, headers=self.admin, json={"action":"publish","id":fund}).status_code, 200)
        identifier = str(uuid4())
        subscribe = f"/api/pilot/funds/{fund}/subscriptions"
        request = {"id":identifier, "amount":1000}
        self.assertEqual(self.public.post(subscribe, headers=client, json=request).status_code, 422)
        self.assertEqual(self.public.post(subscribe, headers=client, json=request | {"tier":1}).status_code, 422)
        self.assertEqual(self.public.post(subscribe, headers=client, json=request | {"tier":0}).status_code, 200)
        review = {"action":"approve","kind":"fund","id":identifier}
        with patch("backend.pilot_ops.now", return_value=stamp):
            self.assertEqual(self.private.post("/api/ops/product-controls/applications", headers=self.admin, json=review).status_code, 200)

        def fund_state(timestamp):
            with patch("backend.pilot.now", return_value=timestamp):
                response = self.public.get("/api/pilot/funds", headers=client)
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()

        before = fund_state(stamp + 86399)
        self.assertEqual(before["available"]["MXN"], 999000)
        self.assertEqual(before["subscriptions"][0]["term"], {"days":1,"profit":50,"due":stamp+86400,"matured":None})
        redemption = self.public.post(f"/api/pilot/funds/subscriptions/{identifier}/redeem", headers=client,
                                      json={"id":str(uuid4()), "units":1000})
        self.assertEqual(redemption.json(), {"detail":"fund_term_locked"})
        for moment in (stamp + 86400, stamp + 86401):
            after = fund_state(moment)
            self.assertEqual(after["available"]["MXN"], 1000050)
            self.assertEqual(after["subscriptions"][0]["remaining_units"], 0)
            payouts = [row["cash_delta"] for row in after["ledger"] if row["event"]=="mature"]
            self.assertEqual(payouts, [1050])
        statement = self.public.get("/api/pilot/funding/transactions?currency=MXN", headers=client).json()
        self.assertEqual([row["cash_delta"] for row in statement["events"] if row["event"]=="mature"], [1050])

    def test_block_discount_and_lock_apply_only_to_the_filled_block_shares(self):
        result = self.register(self.invite()["code"])
        token = result.json()["token"]
        client = {"Authorization":"Bearer "+token}
        stock = {"market":"US","symbol":"AAPL"}
        stamp = now()
        with store(write=True) as db:
            db.execute("UPDATE pilot_sessions SET expires=? WHERE token=?",
                       (stamp+172800, "v1:customer:"+session_fingerprint(token)))

        def order(side, quantity):
            return self.public.post("/api/pilot/orders", headers=client, json={
                **stock,"id":str(uuid4()),"route":"local","side":side,"kind":"market","quantity":quantity,
            })

        self.assertEqual(order("buy", 1).json()["status"], "filled")
        form = {"action":"save", "title":{"es-MX":"Bloque de prueba","ro-RO":"Bloc de probă"},
                "opens":stamp-10,"closes":stamp+3600,**stock,"reference_price":1000,"discount_bps":1000,
                "holding_days":1,"price":900,"lot":1,"max_quantity":2,"capacity":2}
        path = "/api/ops/product-controls/block"
        response = self.private.post(path, headers=self.admin, json=form | {"price":901})
        self.assertEqual(response.status_code, 422, response.text)
        response = self.private.post(path, headers=self.admin, json=form)
        self.assertEqual(response.status_code, 200, response.text)
        offer = response.json()["item"]["id"]
        self.assertEqual(self.private.post(path, headers=self.admin, json={"action":"publish","id":offer}).status_code, 200)
        identifier = str(uuid4())
        response = self.public.post(f"/api/pilot/block-trades/{offer}/orders", headers=client,
                                    json={"id":identifier,"price":900,"quantity":2})
        self.assertEqual(response.status_code, 200, response.text)
        with patch("backend.pilot_ops.now", return_value=stamp):
            response = self.private.post("/api/ops/product-controls/applications", headers=self.admin,
                                         json={"action":"approve","kind":"block","id":identifier})
        self.assertEqual(response.status_code, 200, response.text)
        state = self.public.get("/api/pilot/block-trades", headers=client).json()
        self.assertEqual(state["orders"][0]["locked_until"], stamp+86400)
        self.assertEqual(order("sell", 1).json()["status"], "filled")
        self.assertEqual(order("sell", 1).json(), {"detail":"insufficient_shares"})
        with patch("backend.pilot.now", return_value=stamp+86400):
            self.assertEqual(order("sell", 2).json()["status"], "filled")

    def test_permissions_and_capital_audit_reconcile_with_customer(self):
        invite = self.invite()
        result = self.register(invite["code"])
        self.assertEqual(result.status_code, 201, result.text)
        client = {"Authorization": "Bearer " + result.json()["token"]}
        owner = self.public.get("/api/pilot/me", headers=client).json()["id"]
        path = f"/api/ops/customers/{owner}/capital"
        change = {"id": str(uuid4()), "market": "US", "action": "allocate", "amount": 1234500, "reason": "Initial pilot allocation"}
        self.assertEqual(self.private.get("/api/ops/customers").status_code, 401)
        self.assertEqual(self.private.get("/api/ops/customers", headers=client).status_code, 401)
        self.assertEqual(self.private.post(path, headers=client, json=change).status_code, 401)
        self.assertEqual(self.private.post(path, headers=self.operator, json=change).status_code, 403)
        self.assertEqual(self.private.post("/api/ops/invites", headers=self.operator, json={"region": "RO"}).status_code, 403)
        self.assertEqual(self.public.get("/api/ops/customers", headers=client).status_code, 404)
        self.assertEqual(self.public.get("/api/pilot/admin", headers=client).status_code, 404)
        self.assertEqual(self.private.post(path, headers=self.admin, json=change).status_code, 200)
        self.assertEqual(self.private.post(path, headers=self.admin, json=change).status_code, 200)
        self.assertEqual(self.private.post(path, headers=self.admin, json=change | {"amount": 2}).status_code, 409)
        audit = self.private.get("/api/ops/audit", headers=self.operator).json()["items"]
        self.assertEqual(len(audit), 1)
        self.assertEqual((audit[0]["actor"], audit[0]["reason"], audit[0]["before_cash"], audit[0]["after_cash"]),
                         ("admin@example.test", change["reason"], 1000000, 1234500))
        ledger = self.public.get("/api/pilot/funding/transactions", headers=client).json()
        self.assertEqual(ledger["available"]["USD"], 1234500)
        self.assertEqual([(row["source"], row["cash_delta"], row["reference"]) for row in ledger["events"]],
                         [("capital", 234500, change["id"])])

        order = {"id": str(uuid4()), "market": "US", "symbol": "AAPL", "side": "buy",
                 "quantity": 1, "kind": "market", "route": "local"}
        with patch.dict(os.environ, {"PILOT_STOCK_SESSIONS":"0"}):
            self.assertEqual(self.public.post("/api/pilot/orders", headers=client, json=order).json()["status"], "filled")
        updated = change | {"id": str(uuid4()), "action": "reset", "market": "ALL", "amount": None}
        self.assertEqual(self.private.post(path, headers=self.admin, json=updated).status_code, 200)
        records = [row for row in self.private.get("/api/ops/audit", headers=self.operator).json()["items"]
                   if row["operation_id"] == updated["id"]]
        self.assertEqual({row["market"] for row in records}, {"US", "MX", "RO"})
        history = self.public.get("/api/pilot/orders/history", headers=client).json()["items"]
        self.assertEqual([(row["id"],row["archived"]) for row in history], [(order["id"],True)])
        archived = f"/api/pilot/orders/{order['id']}"
        self.assertTrue(self.public.get(archived, headers=client).json()["archived"])
        self.assertEqual(self.public.post(archived+"/cancel", headers=client).status_code, 404)
        self.assertEqual(self.private.get(f"/api/ops/customers/{owner}/orders/{order['id']}",
                                          headers=self.operator).json()["order"]["id"], order["id"])

    def test_eod_and_failed_feeds_are_visible_without_accepting_new_limits(self):
        from backend import pilot
        from backend.pilot_data import data
        from backend.pilot_twelve import DAILY_SOURCE

        result = self.register(self.invite()["code"])
        self.assertEqual(result.status_code, 201, result.text)
        client = {"Authorization": "Bearer " + result.json()["token"]}
        stamp = now()
        session = (stamp - 3600, stamp + 3600)
        record = {"source": DAILY_SOURCE, "asof": session[0] - 7200, "price": 3000, "quote_price": "30",
                  "change": None, "bid": None, "ask": None, "session_start": 0, "session_end": 0}
        with patch.dict(os.environ, {"PILOT_MX_DATA_SOURCE":"twelve_eod","PILOT_RO_DATA_SOURCE":"disabled"}), \
                patch.object(pilot.pilot_session, "regular_session", return_value=session), \
                patch.object(data, "_quotes", {("MX", "AMXB"):record}):
            quotes = self.public.get("/api/pilot/markets", headers=client).json()
            asset = next(row for market in quotes["markets"] if market["code"]=="MX"
                         for row in market["assets"] if row["symbol"]=="AMXB")
            self.assertEqual((asset["source"],asset["price"],asset["trading_state"]),(DAILY_SOURCE,3000,"unavailable"))
            order = {"id":str(uuid4()),"market":"MX","symbol":"AMXB","side":"buy","quantity":1,"limit_price":2800,
                     "kind":"limit","route":"local"}
            denied = self.public.post("/api/pilot/orders", headers=client, json=order)
            self.assertEqual((denied.status_code,denied.json()["detail"]),(409,"quote_unavailable"))
            health = {row[0]: row for row in data.market_health(stamp)}
            self.assertEqual((health["MX"][2],health["RO"][2],health["US"][2]),("eod","unavailable","demo"))
        self.assertEqual(self.public.get("/api/pilot/orders/history", headers=client).json()["items"], [])
