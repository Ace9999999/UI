"""Assign review work without widening access to customer or treasury data."""

import os

from fastapi import HTTPException


REVIEWER = """(SELECT MIN(s.user_id) FROM pilot_suboperator_customers sc
    JOIN pilot_suboperators s ON s.user_id=sc.operator_id AND s.enabled=1
    JOIN pilot_users uo ON uo.id=s.user_id AND uo.role='suboperator'
    WHERE sc.customer_id=r.user_id
      AND NOT EXISTS (SELECT 1 FROM pilot_disabled_accounts d WHERE d.user_id=s.user_id))"""


def configured_login():
    return os.environ.get("PILOT_PRIMARY_ADMIN_LOGIN", "").strip().lower()


def is_primary(db, user):
    if user["role"] != "admin":
        return False
    configured = configured_login()
    rows = db.execute("""SELECT u.id FROM pilot_users u WHERE u.id>0 AND role='admin'
        AND NOT EXISTS (SELECT 1 FROM pilot_disabled_accounts d WHERE d.user_id=u.id)
        AND (?='' OR u.login=?) LIMIT 2""", (configured, configured)).fetchall()
    return len(rows) == 1 and rows[0][0] == user["id"]


def require_primary(db, user, *, seed_login=None):
    if seed_login is None and is_primary(db, user):
        return
    if seed_login and seed_login == configured_login() and user["role"] == "admin" and user["id"] < 0:
        row = db.execute("""SELECT login FROM pilot_users u WHERE u.id=? AND u.role='admin'
            AND NOT EXISTS (SELECT 1 FROM pilot_disabled_accounts d WHERE d.user_id=u.id)""", (user["id"],)).fetchone()
        if row and row["login"].split(":", 2)[-1] == seed_login and row["login"].startswith("seed-admin:"):
            return
    raise HTTPException(403, "primary_admin_required")
