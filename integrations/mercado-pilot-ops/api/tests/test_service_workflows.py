import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from backend import pilot_ops, pilot_server
from backend.pilot_store import password_hash, now, store
from tests.totp_fixture import operator_code


class ServiceWorkflows(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory(dir=Path(".runtime").resolve()))
        self.enterContext(patch.dict(os.environ, {
            "TRADING_PILOT_DB_PATH": str(Path(directory) / "isolated.sqlite3"),
            "PILOT_ADMIN_LOGIN": "admin@example.test", "PILOT_ADMIN_PASSWORD": "isolated-example-password",
            "PILOT_MARKET_MODE": "demo", "PILOT_ECB_FX": "0", "PILOT_TUNNEL_MODE": "invite",
            "PILOT_MANAGED_INVITES_ONLY": "1", "PILOT_STOCK_SESSIONS": "0",
            "PILOT_TOTP_KEY": "ad"*32,
        }))
        self.web = self.enterContext(TestClient(pilot_server.app))
        self.ops = self.enterContext(TestClient(pilot_ops.app))
        self.admin = self.login(self.ops, "ops", "admin")
        with store(write=True) as db:
            db.execute("INSERT INTO pilot_users(login,password,role,created) VALUES(?,?,'operator',?)",
                       ("reader@example.test", password_hash("isolated-example-password"), now()))
        self.reader = self.login(self.ops, "ops", "reader")
        self.client = self.customer("first")
        self.other = self.customer("other")

    def call(self, client, verb, path, expected, headers=None, data=None):
        kwargs = {"json": data} if data is not None else {}
        response = client.request(verb, path, headers=headers, **kwargs)
        self.assertEqual(response.status_code, expected, response.json())
        return response.json()

    def login(self, client, prefix, name):
        data = self.call(client, "POST", f"/api/{prefix}/login", 200,
                         data={"login": f"{name}@example.test", "password": "isolated-example-password"})
        return {"Authorization": "Bearer "+data["token"]}

    def customer(self, name):
        key = self.call(self.ops, "POST", "/api/ops/invites", 201, self.admin, {"region":"MX"})["code"]
        data = self.call(self.web, "POST", "/api/pilot/register", 201,
                         data={"login": f"{name}@example.test", "password":"isolated-example-password","invite":key})
        return {"Authorization":"Bearer "+data["token"]}

    def test_support_update_replies_only_to_ticket_owner(self):
        route = "/api/pilot/support/update"
        ticket = str(uuid4())
        self.call(self.web, "GET", route, 401)
        stranger = self.call(self.web, "GET", route, 200, self.other)
        self.call(self.web, "POST", "/api/pilot/support/tickets", 201, self.client,
                  {"id": ticket, "subject": "Live conversation", "message": "Hi"})
        revision = self.call(self.web, "GET", route, 200, self.client)["revision"]
        started = monotonic()
        with ThreadPoolExecutor(max_workers=1) as pool:
            waiting = pool.submit(self.call, self.web, "GET", f"{route}?after={revision}", 200, self.client)
            self.call(self.ops, "POST", f"/api/ops/support/tickets/{ticket}/messages", 200, self.admin,
                      {"id": str(uuid4()), "body": "Reply received"})
            self.assertNotEqual(waiting.result(timeout=4)["revision"], revision)
        self.assertLess(monotonic() - started, 4)
        self.assertEqual(self.call(self.web, "GET", route, 200, self.other), stranger)

    def test_vip_offer_gate_applies_to_catalog_and_order(self):
        path = "/api/ops/product-controls/block"
        offer_id = "vip-review-demo"
        timestamp = now()
        self.call(self.ops, "POST", path, 200, self.admin, {"action":"save", "id":offer_id,
            "title":{"es-MX":"Demo","ro-RO":"Demo"}, "opens":timestamp-60, "closes":timestamp+600,
            "market":"US", "symbol":"AAPL", "price":10000, "capacity":20, "lot":1, "max_quantity":10,
            "min_vip_level":2})
        self.call(self.ops, "POST", path, 200, self.admin, {"action":"publish", "id":offer_id})
        blocks = "/api/pilot/block-trades"
        def visible(headers):
            return {item["id"] for item in self.call(self.web, "GET", blocks, 200, headers)["offers"]}
        order = {"id": str(uuid4()), "quantity":1, "price":10000}
        self.assertNotIn(offer_id, visible(self.client))
        self.call(self.web, "POST", f"{blocks}/{offer_id}/orders", 404, self.client, order)
        with store(write=True) as db:
            owner = db.execute("SELECT id FROM pilot_users WHERE login='first@example.test'").fetchone()[0]
            db.execute("INSERT INTO pilot_customer_controls(user_id,vip_level) VALUES (?,2)", (owner,))
        self.assertIn(offer_id, visible(self.client))
        self.assertNotIn(offer_id, visible(self.other))
        self.call(self.web, "POST", f"{blocks}/{offer_id}/orders", 200, self.client, order)

    def test_funds_flow_deduplicates_and_reconciles(self):
        api = "/api/pilot"
        pin = self.call(self.web,"PUT",api+"/security/funds-pin",200,self.client,{"pin":"123456"})["item"]
        self.call(self.ops,"POST",f"/api/ops/requests/funds_pin/{pin['id']}/approve",200,self.admin,{"reason":"Setup"})
        bank = str(uuid4())
        self.call(self.web,"POST",api+"/bank-accounts",201,self.client,
                  {"id":bank,"label":"Test transfer","last_four":"4242"})
        self.assertEqual(self.call(self.web,"GET",api+"/bank-accounts",200,self.client)["items"], [])
        self.call(self.ops,"POST",f"/api/ops/requests/bank/{bank}/approve",200,self.admin,{"reason":"Review"})
        self.call(self.web,"PUT",api+f"/bank-accounts/{bank}/default",404,self.other)
        withdrawal = str(uuid4())
        payload = {"id":withdrawal,"amount":10_000,"currency":"USD","bank_account_id":bank,"pin":"123456"}
        self.call(self.web,"POST",api+"/funding/withdrawals",201,self.client,payload)
        self.call(self.web,"POST",api+"/funding/withdrawals",201,self.client,payload)
        self.call(self.web,"POST",api+f"/requests/withdrawal/{withdrawal}/cancel",404,self.other,{})
        ledger = self.call(self.web,"GET",api+"/funding/transactions",200,self.client)
        self.assertEqual(ledger["available"]["USD"],990_000)
        self.assertEqual([(row["hold_delta"],row["cash_delta"]) for row in ledger["events"]],[(10_000,0)])
        removed = self.call(self.web,"DELETE",api+f"/bank-accounts/{bank}",200,self.client)["item"]["id"]
        self.call(self.ops,"POST",f"/api/ops/requests/bank/{removed}/approve",200,self.admin,{"reason":"Review"})
        path = f"/api/ops/requests/withdrawal/{withdrawal}/approve"
        self.call(self.ops,"POST",path,403,self.reader,{"reason":"Review"})
        approved = self.call(self.ops,"POST",path,200,self.admin,{"reason":"Review"})
        self.assertEqual(approved["item"]["details"]["bank_account"]["last_four"],"4242")
        self.call(self.ops,"POST",path,200,self.admin,{"reason":"Review"})
        deposited = str(uuid4())
        self.call(self.web,"POST",api+"/funding/deposits",201,self.client,
                  {"id":deposited,"currency":"USD","amount":1_000})
        self.call(self.ops,"POST",f"/api/ops/requests/deposit/{deposited}/approve",200,self.admin,{"reason":"Review"})
        ledger = self.call(self.web,"GET",api+"/funding/transactions",200,self.client)
        self.assertEqual(ledger["available"]["USD"],991_000)
        self.assertEqual(sum(row["cash_delta"] for row in ledger["events"]),-9000)
        self.assertEqual(sum(row["hold_delta"] for row in ledger["events"]),0)
        self.assertEqual(self.call(self.ops,"GET","/api/ops/requests",200,self.reader)["items"],[])

    def test_identity_and_margin_save_results_without_credit(self):
        api="/api/pilot"
        identity,margin=str(uuid4()),str(uuid4())
        self.call(self.web,"POST",api+"/identity/applications",201,self.client,
                  {"id":identity,"region":"MX","scenario":"needs_review"})
        self.call(self.ops,"POST",f"/api/ops/requests/identity/{identity}/request-info",200,self.admin,{"reason":"Test supplement"})
        self.call(self.web,"POST",f"{api}/identity/applications/{identity}/supplement",200,self.client,
                  {"region":"MX","scenario":"verified"})
        self.call(self.web,"GET",f"{api}/requests/identity/{identity}",404,self.other)
        self.call(self.ops,"POST",f"/api/ops/requests/identity/{identity}/reject",200,self.admin,{"reason":"Test recheck"})
        record = self.call(self.web,"POST",api+"/margin/applications",201,self.client,
                           {"id":margin,"currency":"USD","principal":10_000,"days":30,"drop_bps":500})
        self.assertEqual(record["item"]["details"]["estimate"]["collateral"],20_000)
        self.call(self.ops,"POST",f"/api/ops/requests/margin/{margin}/approve",200,self.admin,{"reason":"Test review"})
        self.assertEqual(self.call(self.web,"GET",api+"/funding/transactions",200,self.client)["available"]["USD"],1_000_000)
        self.assertEqual(self.call(self.web,"GET",api+"/identity/applications",200,self.other)["items"],[])

    def test_support_notifications(self):
        api="/api/pilot"
        order=str(uuid4())
        self.call(self.web,"POST",api+"/orders",200,self.client,
                  {"id":order,"route":"local","market":"US","symbol":"AAPL","side":"buy","kind":"market","quantity":1})
        ticket=str(uuid4())
        self.call(self.web,"POST",api+"/support/tickets",201,self.client,
                  {"id":ticket,"subject":"Test account","message":"How does my test order work?"})
        self.call(self.web,"GET",f"{api}/support/tickets/{ticket}",404,self.other)
        reply={"id":str(uuid4()),"body":"This is a test reply."}
        self.call(self.ops,"POST",f"/api/ops/support/tickets/{ticket}/messages",403,self.reader,reply)
        for _ in range(2):
            self.call(self.ops,"POST",f"/api/ops/support/tickets/{ticket}/messages",200,self.admin,reply)
        thread=self.call(self.web,"GET",f"{api}/support/tickets/{ticket}",200,self.client)
        self.assertEqual(len(thread["messages"]),2)
        inbox=self.call(self.web,"GET",api+"/notifications",200,self.client)
        self.assertTrue(any(row["reference"]==order for row in inbox["items"]))
        item=next(row for row in inbox["items"] if row["kind"]=="support")
        self.call(self.web,"PUT",f"{api}/notifications/{item['id']}/read",404,self.other)
        self.call(self.web,"PUT",f"{api}/notifications/{item['id']}/read",200,self.client)
        self.call(self.web,"POST",f"{api}/support/tickets/{ticket}/close",200,self.client,{})

    def test_customer_scope_does_not_grant_review_or_support_privileges(self):
        with store() as db:
            owners = dict(db.execute("SELECT login,id FROM pilot_users WHERE role='tester'"))
        assigned = owners["first@example.test"]
        unassigned = owners["other@example.test"]
        account = self.call(self.ops, "POST", "/api/ops/subaccounts", 201, self.admin, {
            "login": "delegate@example.test", "customer_ids": [assigned], "permissions": ["funding"],
        })
        session = self.call(self.ops, "POST", "/api/ops/login", 200, data={
            "login":"delegate@example.test", "password":account["initial_password"],"totp_code":operator_code(account),
        })
        headers = {"Authorization": "Bearer "+session["token"]}
        visible = self.call(self.ops, "GET", "/api/ops/customers", 200, headers)
        self.assertEqual([row["id"] for row in visible], [assigned])
        for owner, customer in [(assigned, self.client), (unassigned, self.other)]:
            request = str(uuid4())
            ticket = str(uuid4())
            self.call(self.web, "POST", "/api/pilot/funding/deposits", 201, customer,
                      {"id":request, "currency":"USD", "amount":100})
            self.call(self.web, "POST", "/api/pilot/support/tickets", 201, customer,
                      {"id":ticket, "subject":f"Fixture {owner}", "message":"Scope test"})
            self.call(self.ops, "GET", f"/api/ops/support/tickets/{ticket}", 403, headers)
            self.call(self.ops, "POST", f"/api/ops/support/tickets/{ticket}/messages", 403, headers,
                      {"id":str(uuid4()),"body":"Denied"})
            self.call(self.ops, "POST", f"/api/ops/requests/deposit/{request}/approve", 403, headers,
                      {"reason":"Denied"})
        self.call(self.ops, "GET", "/api/ops/support/tickets", 403, headers)
        self.assertEqual(self.call(self.ops, "GET", "/api/ops/requests", 200, headers)["items"], [])

    def test_profile_queue_and_cash_are_scoped_to_primary_and_assigned_delegate(self):
        self.enterContext(patch.dict(os.environ, {"PILOT_PRIMARY_ADMIN_LOGIN":"admin@example.test"}))
        with store(write=True) as db:
            db.execute("INSERT INTO pilot_users(login,password,role,created) VALUES(?,?,'admin',?)",
                       ("secondary@example.test", password_hash("isolated-example-password"), now()))
            owners = dict(db.execute("SELECT login,id FROM pilot_users WHERE role='tester'"))
        secondary = self.login(self.ops, "ops", "secondary")
        holder = owners["first@example.test"]
        account = self.call(self.ops,"POST","/api/ops/subaccounts",201,self.admin,{
            "login":"delegate@example.test","customer_ids":[holder],"permissions":["funding","orders"],
        })
        session = self.call(self.ops,"POST","/api/ops/login",200,data={
            "login":"delegate@example.test","password":account["initial_password"],"totp_code":operator_code(account),
        })
        delegate = {"Authorization":"Bearer "+session["token"]}
        for customer, assigned in ((self.client, True), (self.other, False)):
            identifier = str(uuid4())
            submitted = self.call(self.web,"POST","/api/pilot/profile/name",201,customer,
                                  {"id":identifier,"name":"Candidate Name"})
            self.assertEqual(submitted["item"]["status"],"pending")
            queue = self.call(self.ops,"GET","/api/ops/requests",200,delegate)["items"]
            self.assertEqual(identifier in {item["id"] for item in queue}, assigned)
            path = f"/api/ops/requests/name/{identifier}/approve"
            self.call(self.ops,"POST",path,200 if assigned else 404,delegate,{"reason":"Scoped"})
            self.call(self.web,"GET",f"/api/pilot/requests/name/{identifier}",404,
                      self.other if assigned else self.client)
            amount = 125 if assigned else 725
            deposit = str(uuid4())
            self.call(self.web,"POST","/api/pilot/funding/deposits",201,customer,
                      {"id":deposit,"currency":"USD","amount":amount})
            path = f"/api/ops/requests/deposit/{deposit}/approve"
            for blocked in (delegate, secondary):
                self.call(self.ops,"POST",path,403,blocked,{"reason":"Blocked"})
            self.call(self.ops,"POST",path,200,self.admin,{"reason":"Booked"})
        self.assertEqual(self.call(self.web,"GET","/api/pilot/me",200,self.client)["display_name"],"Candidate Name")
        cash = "/api/ops/dashboard/cash?currency=USD&days=7"
        master = self.call(self.ops,"GET",cash,200,self.admin)
        scoped = self.call(self.ops,"GET",cash,200,delegate)
        self.assertEqual(sum(day["inbound"] for day in master["trend"]),850)
        self.assertEqual(sum(day["inbound"] for day in scoped["trend"]),125)
        self.assertEqual([row["user_id"] for row in scoped["items"]],[holder])
        self.assertEqual(self.call(self.ops,"GET",cash+f"&operator_id={account['id']}",200,self.admin)["items"],
                         scoped["items"])
        self.call(self.ops,"GET",cash,403,secondary)

    def test_funds_pin_change_and_reset_require_independent_proof(self):
        endpoint="/api/pilot/security/funds-pin"
        old_session=self.login(self.web,"pilot","first")
        def approve(item):
            self.assertEqual(item["status"],"pending")
            self.assertNotIn("new_digest",item)
            path = f"/api/ops/requests/funds_pin/{item['id']}/approve"
            self.call(self.ops,"POST",path,403,self.reader,{"reason":"Blocked"})
            self.call(self.ops,"POST",path,200,self.admin,{"reason":"Approved"})
        initial = self.call(self.web,"PUT",endpoint,200,self.client,{"pin":"123456"})["item"]
        self.assertEqual(self.call(self.web,"GET",endpoint,200,self.client),{"configured":False,"pending":True})
        approve(initial)
        self.call(self.web,"PUT",endpoint,403,self.client,{"current_pin":"777777","pin":"234567"})
        change = self.call(self.web,"PUT",endpoint,200,self.client,{"current_pin":"123456","pin":"234567"})["item"]
        self.call(self.web,"PUT",endpoint,403,self.client,{"current_pin":"234567","pin":"111111"})
        approve(change)
        self.call(self.web,"POST",endpoint+"/reset",403,self.client,{"password":"incorrect","pin":"654321"})
        reset = self.call(self.web,"POST",endpoint+"/reset",200,self.client,
                          {"password":"isolated-example-password","pin":"654321"})["item"]
        self.call(self.web,"GET",endpoint,200,old_session)
        approve(reset)
        self.call(self.web,"GET",endpoint,401,old_session)
        active = self.login(self.web,"pilot","first")
        self.assertTrue(self.call(self.web,"GET",endpoint,200,active)["configured"])
        self.call(self.web,"PUT",endpoint,403,active,{"current_pin":"234567","pin":"111111"})
        approve(self.call(self.web,"PUT",endpoint,200,active,{"current_pin":"654321","pin":"111111"})["item"])
