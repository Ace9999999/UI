import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from backend import pilot_ops, pilot_server
from backend.pilot_engagement import emit_notification
from backend.pilot_price_alerts import refresh_alerts
from backend.pilot_store import now, password_hash, store
from tests.totp_fixture import operator_code


CUSTOMER = "/api/pilot"
OPS = "/api/ops"
MIRROR = OPS + "/mirror" + CUSTOMER
PASSWORD = "isolated-mirror-test-password"


class CustomerMirrorTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {
            "TRADING_PILOT_DB_PATH": str(Path(folder) / "mirror.sqlite3"),
            "PILOT_PRIMARY_ADMIN_LOGIN": "primary@example.test",
            "PILOT_ADMIN_LOGIN": "primary@example.test", "PILOT_ADMIN_PASSWORD": PASSWORD,
            "PILOT_TOTP_KEY": "74"*32, "PILOT_TUNNEL_MODE": "invite",
            "PILOT_SUBOPERATOR_INVITES_ONLY": "1", "PILOT_MARKET_MODE": "demo",
            "PILOT_ECB_FX": "0", "PILOT_STOCK_SESSIONS": "0", "PILOT_STOCKS_ONLY":"1",
        }))
        self.ops = self.enterContext(TestClient(pilot_ops.app))
        self.web = self.enterContext(TestClient(pilot_server.app))
        self.main = self.login_ops("primary@example.test", PASSWORD)

    def call(self, client, method, path, code, auth=None, body=None):
        args = {"json": body} if body is not None else {}
        response = client.request(method, path, headers=auth, **args)
        self.assertEqual(response.status_code, code, response.text)
        return response.json()

    @staticmethod
    def auth(result):
        return {"Authorization": "Bearer " + result["token"]}

    def login_ops(self, login, password, account=None, offset=0):
        return self.auth(self.call(self.ops, "POST", OPS+"/login", 200, body={
            "login":login, "password":password, **({"totp_code":operator_code(account, offset)} if account else {})
        }))

    def operator(self, name, permissions=("orders", "funding", "trade")):
        account = self.call(self.ops,"POST",OPS+"/subaccounts",201,self.main, {
            "login":f"{name}@example.test", "customer_ids":[], "permissions":list(permissions),
        })
        self.assertRegex(account["invite_code"], r"^[0-9]{6}$")
        return account, self.login_ops(account["login"], account["initial_password"], account)

    def register(self, invite, name):
        user = self.auth(self.call(self.web, "POST", CUSTOMER+"/register",201,body={
            "login":f"{name}@example.test","password":PASSWORD,"invite":invite,"region":"RO",
        }))
        return self.call(self.web, "GET", CUSTOMER+"/me",200,user)["id"], user

    def mirror(self, owner, operator):
        result = self.call(self.ops,"POST",f"{OPS}/customers/{owner}/mirror",201,operator,{})
        return result, self.auth(result)

    def test_price_alerts_follow_customer_across_mirror_and_notify_once(self):
        account, operator = self.operator("alerts")
        owner, customer = self.register(account["invite_code"], "alert-owner")
        _, other = self.register(account["invite_code"], "alert-other")
        _, mirror = self.mirror(owner, operator)
        _, primary_mirror = self.mirror(owner, self.main)
        payload = {"id": str(uuid4()), "market": "US", "symbol": "AAPL",
                   "threshold": 15000, "direction": "above"}
        created = self.call(self.ops, "POST", MIRROR+"/price-alerts", 200, mirror, payload)
        self.assertEqual(self.call(self.web, "POST", CUSTOMER+"/price-alerts", 200, customer, payload), created)
        self.assertEqual(self.call(self.ops, "GET", MIRROR+"/price-alerts", 200, primary_mirror)["items"], [created])
        self.assertEqual(self.call(self.web, "GET", CUSTOMER+"/price-alerts", 200, other)["items"], [])
        self.call(self.web, "DELETE", CUSTOMER+"/price-alerts/"+payload["id"], 200, other)
        with patch("backend.pilot_price_alerts.replay", return_value=[{"symbol": "AAPL", "price": 17000, "stale": True}]):
            refresh_alerts(emit_notification)
        self.assertIsNone(self.call(self.web, "GET", CUSTOMER+"/price-alerts", 200, customer)["items"][0]["triggered"])
        with patch("backend.pilot_price_alerts.replay", return_value=[{"symbol": "AAPL", "price": 15000, "stale": False}]):
            refresh_alerts(emit_notification)
            refresh_alerts(emit_notification)
        alerts = self.call(self.web, "GET", CUSTOMER+"/price-alerts", 200, customer)["items"]
        self.assertIsNotNone(alerts[0]["triggered"])
        self.assertEqual(alerts[0]["observed_price"], 15000)
        notices = self.call(self.web, "GET", CUSTOMER+"/notifications", 200, customer)["items"]
        self.assertEqual([row["kind"] for row in notices], ["price_alert"])
        self.assertEqual(self.call(self.web, "GET", CUSTOMER+"/notifications", 200, other)["items"], [])
        self.call(self.web, "DELETE", CUSTOMER+"/price-alerts/"+payload["id"], 200, customer)
        self.assertEqual(self.call(self.ops, "GET", MIRROR+"/price-alerts", 200, mirror)["items"], [])

    def test_registration_binds_to_inviter_and_rejects_legacy_codes(self):
        first, assigned = self.operator("first")
        second, other = self.operator("second")
        self.assertNotEqual(first["invite_code"], second["invite_code"])
        legacy = self.call(self.ops,"POST",OPS+"/invites",201,self.main,{"region":"RO"})
        self.call(self.web,"POST",CUSTOMER+"/register",403,body={
            "login":"legacy@example.test","password":PASSWORD,"invite":legacy["code"],
        })
        owner, customer = self.register(first["invite_code"],"registered")
        repeat, _ = self.register(first["invite_code"],"repeat")
        self.assertEqual({row["id"] for row in self.call(self.ops,"GET",OPS+"/customers",200,assigned)}, {owner,repeat})
        self.assertEqual(self.call(self.ops,"GET",OPS+"/customers",200,other), [])
        self.assertEqual(self.call(self.ops,"GET",OPS+"/referral-invites",200,other)[0]["id"], second["id"])
        created = self.call(self.ops,"POST",OPS+"/customers",201,assigned,{"login":"by-staff@example.test"})
        self.assertEqual(created["operator_id"], first["id"])
        self.call(self.web,"POST",CUSTOMER+"/login",200,body={
            "login":created["login"],"password":created["initial_password"],
        })
        self.call(self.ops,"POST",OPS+"/customers",403,assigned,{
            "login":"other-staff@example.test","operator_id":second["id"],
        })
        self.call(self.ops,"POST",f"{OPS}/customers/{owner}/transfer",403,assigned,{"operator_id":second["id"]})
        self.call(self.ops,"POST",f"{OPS}/customers/{owner}/transfer",200,self.main,{"operator_id":second["id"]})
        self.call(self.ops,"GET",f"{OPS}/customers/{owner}",404,assigned)
        self.call(self.ops,"GET",f"{OPS}/customers/{owner}",200,other)
        self.call(self.web,"GET",CUSTOMER+"/me",200,customer)

    def test_ops_totp_credentials_are_one_time_and_customer_login_stays_unchanged(self):
        with patch.dict(os.environ, {"PILOT_TOTP_KEY":""}):
            self.call(self.ops,"POST",OPS+"/subaccounts",503,self.main,{
                "login":"first@example.test","customer_ids":[],
            })
        account = self.call(self.ops,"POST",OPS+"/subaccounts",201,self.main,{
            "login":"first@example.test","customer_ids":[],
        })
        payload = {"login":account["login"],"password":account["initial_password"]}
        result = self.call(self.ops,"POST",OPS+"/login",401,body=payload)
        self.assertEqual(result["detail"],"totp_required")
        with patch("backend.pilot_totp.now", wraps=now) as clock:
            clock.return_value = now()
            first = self.login_ops(account["login"],account["initial_password"],account)
            self.assertEqual(self.call(self.ops,"POST",OPS+"/login",401,body=payload|{
                "totp_code":operator_code(account),
            })["detail"],"invalid_totp")
        self.assertNotIn("totp",self.call(self.ops,"GET",OPS+"/subaccounts",200,self.main)[0])
        reset = self.call(self.ops,"POST",f"{OPS}/subaccounts/{account['id']}/reset-totp",200,self.main,{})
        self.call(self.ops,"GET",OPS+"/dashboard",401,first)
        self.login_ops(account["login"],account["initial_password"],reset)
        self.call(self.web,"POST",CUSTOMER+"/login",401,body=payload)

    def test_mirror_reuses_customer_permissions_and_is_revoked_on_transfer(self):
        first, assigned = self.operator("first")
        second, recipient = self.operator("second")
        owner, customer = self.register(first["invite_code"],"account")
        self.call(self.ops,"POST",f"{OPS}/customers/{owner}/mirror",404,recipient,{})
        grant, delegated = self.mirror(owner, assigned)
        main_grant, main_mirror = self.mirror(owner, self.main)
        self.call(self.ops,"GET",MIRROR+"/me",401,customer)
        self.call(self.web,"GET",CUSTOMER+"/me",401,delegated)
        self.assertEqual(self.call(self.ops,"GET",MIRROR+"/me",200,delegated),
                         self.call(self.web,"GET",CUSTOMER+"/me",200,customer))
        self.call(self.ops,"GET",MIRROR+"/orders/history",200,main_mirror)
        self.call(self.ops,"POST",MIRROR+"/admin/users/1/capital",404,delegated,{})
        change = str(uuid4())
        self.call(self.ops,"POST",MIRROR+"/profile/name",201,delegated,{"id":change,"name":"Delegated User"})
        self.assertEqual(self.call(self.web,"GET",CUSTOMER+f"/requests/name/{change}",200,customer)["item"]["status"],"pending")
        self.call(self.ops,"POST",MIRROR+"/orders",200,delegated,{
            "id":str(uuid4()),"route":"local","market":"US","symbol":"AAPL","side":"buy","kind":"market","quantity":1,
        })
        records = self.call(self.ops,"GET",f"{OPS}/customers/{owner}/account-events",200,self.main)["items"]
        self.assertTrue(any(row["actor"]==first["login"] and row["route"]=="profile/name" for row in records))
        self.assertTrue(any(row["actor"]==first["login"] and row["route"]=="orders" for row in records))
        self.call(self.ops,"POST",f"{OPS}/customers/{owner}/transfer",200,self.main,{"operator_id":second["id"]})
        self.call(self.ops,"GET",MIRROR+"/me",401,delegated)
        self.call(self.ops,"GET",MIRROR+"/me",401,main_mirror)
        self.call(self.ops,"GET",MIRROR+"/me",200,self.mirror(owner,recipient)[1])
        self.call(self.ops,"DELETE",f"{OPS}/customers/{owner}/mirror/{main_grant['id']}",200,self.main)
        self.assertIsInstance(grant["expires"], int)

    def test_toggles_enforce_login_and_withdrawal_and_keep_loan_ledger_balanced(self):
        account, delegate = self.operator("first",("funding","orders"))
        owner, customer = self.register(account["invite_code"],"customer")
        _, mirrored = self.mirror(owner, delegate)
        url = f"{OPS}/customers/{owner}/account-settings"
        self.call(self.ops,"PATCH",url,200,delegate,{"vip_level":3})
        self.assertEqual(self.call(self.web,"GET",CUSTOMER+"/me",200,customer)["vip_level"],3)
        self.call(self.ops,"PATCH",url,403,delegate,{"loans_enabled":True})
        self.call(self.ops,"POST",MIRROR+"/orders",403,mirrored,{
            "id":str(uuid4()),"route":"local","market":"US","symbol":"AAPL","side":"buy","kind":"market","quantity":1,
        })
        loan = str(uuid4())
        attempt = {"id":loan,"currency":"USD","amount":2500}
        self.call(self.web,"POST",CUSTOMER+"/loans",403,customer,attempt)
        self.call(self.ops,"PATCH",url,200,self.main,{"loans_enabled":True,"withdrawals_blocked":True})
        self.assertEqual(self.call(self.web,"POST",CUSTOMER+"/funding/withdrawals",403,customer,{
            "id":str(uuid4()),"currency":"USD","amount":100,"pin":"123456","bank_account_id":str(uuid4()),
        })["detail"],"withdrawal_restricted")
        self.call(self.ops,"POST",MIRROR+"/loans",201,mirrored,attempt)
        self.call(self.ops,"POST",f"{OPS}/requests/loan/{loan}/approve",403,delegate,{"reason":"denied"})
        self.assertEqual(self.call(self.ops,"GET",OPS+"/requests?kind=loan",200,self.main)["items"][0]["id"],loan)
        approval = {"reason":"authorized"}
        for _ in range(2):
            self.call(self.ops,"POST",f"{OPS}/requests/loan/{loan}/approve",200,self.main,approval)
        self.call(self.ops,"PATCH",url,200,self.main,{"loans_enabled":False})
        payment = {"id":str(uuid4()),"amount":2500}
        for _ in range(2):
            receipt = self.call(self.web,"POST",CUSTOMER+f"/loans/{loan}/repay",200,customer,payment)
            self.assertEqual(receipt["item"]["details"]["remaining"],0)
        with store() as db:
            self.assertEqual(db.execute("SELECT sum(cash_delta) FROM pilot_loan_events").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT count(*) FROM pilot_loan_events").fetchone()[0],3)
        dashboard = OPS+"/dashboard/cash?currency=USD&category=loan"
        for viewer in (self.main, delegate):
            chart = self.call(self.ops,"GET",dashboard,200,viewer)
            self.assertEqual(sum(day["inbound"] for day in chart["trend"]),2500)
            self.assertEqual(sum(day["outbound"] for day in chart["trend"]),2500)
            self.assertEqual({row["event"] for row in chart["items"]},{"approved","repay"})
            empty = self.call(self.ops,"GET",dashboard.replace("category=loan","category=funding"),200,viewer)
            self.assertEqual(empty["items"],[])
        self.call(self.ops,"PATCH",url,200,self.main,{"login_blocked":True,"vip_level":0})
        self.call(self.web,"GET",CUSTOMER+"/me",401,customer)
        self.call(self.ops,"GET",MIRROR+"/me",401,mirrored)
        self.call(self.web,"POST",CUSTOMER+"/login",401,body={"login":"customer@example.test","password":PASSWORD})
        self.call(self.ops,"PATCH",url,200,self.main,{"login_blocked":False})
        restored = self.auth(self.call(self.web,"POST",CUSTOMER+"/login",200,body={
            "login":"customer@example.test","password":PASSWORD,
        }))
        self.assertEqual(self.call(self.web,"GET",CUSTOMER+"/me",200,restored)["vip_level"],0)
