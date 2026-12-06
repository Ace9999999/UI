import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import pilot_ops, pilot_suboperators
from backend.pilot_store import initialize, now, password_hash, session_key, store
from tests.totp_fixture import operator_code


class SuboperatorPermissionsTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory(dir=Path(".runtime").resolve()))
        self.password = "isolated-test-password"
        self.enterContext(patch.dict(os.environ, {
            "TRADING_PILOT_DB_PATH": str(Path(directory) / "permissions.sqlite3"),
            "PILOT_ADMIN_LOGIN": "admin@example.test",
            "PILOT_ADMIN_PASSWORD": self.password,
            "PILOT_TOTP_KEY": "ad"*32,
        }))
        self.client = self.enterContext(TestClient(pilot_ops.app))
        with store(write=True) as db:
            for login, role in (("operator", "operator"), ("assigned", "tester"), ("other", "tester")):
                db.execute("INSERT INTO pilot_users(login,password,role,created) VALUES (?,?,?,?)",
                           (f"{login}@example.test", password_hash(self.password), role, now()))
            self.accounts = {row["role"] if row["role"] != "tester" else row["login"].split("@")[0]: row["id"]
                             for row in db.execute("SELECT id,login,role FROM pilot_users")}
        self.admin = self.sign_in("admin", self.password)
        self.path = "/api/ops/subaccounts"

    def sign_in(self, login, password, account=None):
        response = self.client.post("/api/ops/login", json={"login": f"{login}@example.test", "password": password,
            **({"totp_code":operator_code(account)} if account else {})})
        self.assertEqual(response.status_code, 200, response.text)
        return {"Authorization": "Bearer " + response.json()["token"]}

    def create(self, **fields):
        response = self.client.post(self.path, headers=self.admin, json={
            "login": "delegate@example.test", "customer_ids": [self.accounts["assigned"]], **fields,
        })
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_version_19_preserves_existing_accounts_assignments_and_sessions(self):
        account = self.create()
        actor = self.sign_in("delegate", account["initial_password"], account)
        token = session_key(actor["Authorization"].removeprefix("Bearer "), "operations")
        with store(write=True) as db:
            db.execute("DROP TABLE pilot_suboperator_permissions")
            db.execute("DELETE FROM pilot_schema_versions WHERE version=19")
        initialize()
        with store() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM pilot_schema_versions WHERE version=19").fetchone()[0], 1)
            self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(db.execute("SELECT user_id FROM pilot_sessions WHERE token=?", (token,)).fetchone()[0],
                             account["id"])
        restored = self.client.get(self.path, headers=self.admin).json()[0]
        self.assertEqual(restored["customer_ids"], [self.accounts["assigned"]])
        self.assertTrue(restored["enabled"])
        self.assertEqual(restored["permissions"], ["funding", "orders"])
        changed = self.client.patch(f"{self.path}/{account['id']}", headers=self.admin, json={"permissions": []})
        self.assertEqual(changed.status_code, 200, changed.text)
        initialize()
        self.assertEqual(self.client.get(self.path, headers=self.admin).json()[0]["permissions"], [])

    def test_only_admin_can_replace_permissions_and_invalid_changes_are_atomic(self):
        account = self.create(permissions=[])
        self.assertEqual(account["permissions"], [])
        actor = self.sign_in("delegate", account["initial_password"], account)
        path = f"{self.path}/{account['id']}"
        for headers in (self.sign_in("operator", self.password), actor):
            response = self.client.patch(path, headers=headers, json={"permissions": ["trade"]})
            self.assertEqual(response.status_code, 403, response.text)
        for invalid in (["trade", "trade"], ["admin"], "trade"):
            response = self.client.patch(path, headers=self.admin, json={
                "customer_ids": [self.accounts["other"]], "permissions": invalid,
            })
            self.assertEqual(response.status_code, 422, response.text)
        unchanged = self.client.get(self.path, headers=self.admin).json()[0]
        self.assertEqual(unchanged["customer_ids"], [self.accounts["assigned"]])
        self.assertEqual(unchanged["permissions"], [])
        changed = self.client.patch(path, headers=self.admin, json={"permissions": ["trade"]})
        self.assertEqual(changed.status_code, 200, changed.text)
        self.assertEqual(changed.json()["permissions"], ["trade"])
        with store(write=True) as db:
            actor = {"id": account["id"], "role": "suboperator"}
            assigned = self.accounts["assigned"]
            pilot_suboperators.require_permission(db, actor, assigned, "trade")
            with self.assertRaises(HTTPException) as denied:
                pilot_suboperators.require_permission(db, actor, self.accounts["other"], "trade")
            self.assertEqual(denied.exception.status_code, 404)
            pilot_suboperators.update(db, account["id"], None, [], self.accounts["admin"], now())
            with self.assertRaises(HTTPException) as denied:
                pilot_suboperators.require_permission(db, actor, assigned, "trade")
            self.assertEqual(denied.exception.status_code, 404)

    def test_read_permissions_follow_current_scope_in_existing_session(self):
        account = self.create()
        actor = self.sign_in("delegate", account["initial_password"], account)
        path = f"{self.path}/{account['id']}"
        assigned = f"/api/ops/customers/{self.accounts['assigned']}"
        other = f"/api/ops/customers/{self.accounts['other']}"
        order_id = str(uuid4())
        receipt = f"/orders/{order_id}"
        with store(write=True) as db:
            db.execute("""INSERT INTO pilot_orders
                (id,user_id,route,market,symbol,side,kind,quantity,reserved_price,status,created,updated)
                VALUES (?,?,'local','US','AAPL','buy','limit',1,100,'pending',?,?)""",
                       (order_id, self.accounts["assigned"], now(), now()))
        self.assertEqual(self.client.get(assigned + "/orders", headers=actor).status_code, 200)
        self.assertEqual(self.client.get(assigned + "/funding", headers=actor).status_code, 200)
        self.assertEqual(self.client.get("/api/ops/dashboard", headers=actor).json()["orders"]["total"], 1)
        changed = self.client.patch(path, headers=self.admin, json={"permissions": ["funding"]})
        self.assertEqual(changed.status_code, 200, changed.text)
        for suffix in ("/orders", receipt):
            denied = self.client.get(assigned + suffix, headers=actor)
            self.assertEqual(denied.status_code, 403, denied.text)
            self.assertEqual(denied.json(), {"detail": "suboperator_permission_required"})
        summary = self.client.get("/api/ops/dashboard", headers=actor).json()
        self.assertEqual(summary["permissions"], ["funding"])
        self.assertEqual(summary["orders"], {"recent": [], "today": 0, "pending": 0, "total": 0})
        self.assertEqual(self.client.get(assigned + "/funding", headers=actor).status_code, 200)
        self.assertEqual(self.client.get(assigned + f"/funding?order_id={order_id}", headers=actor).status_code, 403)
        self.assertEqual(self.client.get(assigned, headers=actor).status_code, 200)
        for suffix in ("/orders", "/funding", receipt):
            self.assertEqual(self.client.get(other + suffix, headers=actor).status_code, 404)
        changed = self.client.patch(path, headers=self.admin, json={"permissions": ["orders"]})
        self.assertEqual(changed.status_code, 200, changed.text)
        allowed = self.client.get(assigned + receipt, headers=actor)
        self.assertEqual(allowed.status_code, 200, allowed.text)
        self.assertEqual(allowed.json()["order"]["id"], order_id)
        denied = self.client.get(assigned + "/funding", headers=actor)
        self.assertEqual(denied.status_code, 403, denied.text)
        self.assertEqual(denied.json(), {"detail": "suboperator_permission_required"})
        self.assertEqual(self.client.get(assigned + "/funding", headers=self.admin).status_code, 200)
