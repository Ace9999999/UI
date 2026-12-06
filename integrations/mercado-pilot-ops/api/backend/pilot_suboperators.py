"""Customer-scoped secondary operations accounts."""

from secrets import token_urlsafe

from fastapi import HTTPException

from .pilot_store import identity, password_hash


SCHEMA = (
    """CREATE TABLE IF NOT EXISTS pilot_suboperators (
        user_id INTEGER PRIMARY KEY REFERENCES pilot_users(id),
        enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
        created_by INTEGER NOT NULL REFERENCES pilot_users(id), created INTEGER NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS pilot_suboperator_customers (
        operator_id INTEGER NOT NULL REFERENCES pilot_suboperators(user_id),
        customer_id INTEGER NOT NULL REFERENCES pilot_users(id),
        PRIMARY KEY(operator_id,customer_id)
    )""",
    """CREATE TABLE IF NOT EXISTS pilot_suboperator_audit (
        id INTEGER PRIMARY KEY, operator_id INTEGER NOT NULL REFERENCES pilot_suboperators(user_id),
        actor INTEGER NOT NULL REFERENCES pilot_users(id), action TEXT NOT NULL, created INTEGER NOT NULL
    )""",
)

PERMISSIONS = ("funding", "orders", "trade")
DEFAULT_PERMISSIONS = ("funding", "orders")
PERMISSIONS_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS pilot_suboperator_permissions (
        operator_id INTEGER NOT NULL REFERENCES pilot_suboperators(user_id),
        permission TEXT NOT NULL CHECK(permission IN ('funding','orders','trade')),
        PRIMARY KEY(operator_id,permission)
    )""",
    """INSERT OR IGNORE INTO pilot_suboperator_permissions(operator_id,permission)
        SELECT user_id,'funding' FROM pilot_suboperators
        UNION ALL SELECT user_id,'orders' FROM pilot_suboperators""",
)


def permissions_for(db, identifier):
    return [row[0] for row in db.execute("""SELECT permission FROM pilot_suboperator_permissions
        WHERE operator_id=? ORDER BY permission""", (identifier,))]


def verify_permissions(permissions):
    if any(permission not in PERMISSIONS for permission in permissions) or len(set(permissions)) != len(permissions):
        raise HTTPException(422, "invalid_suboperator_permissions")


def replace_permissions(db, identifier, permissions):
    db.execute("DELETE FROM pilot_suboperator_permissions WHERE operator_id=?", (identifier,))
    db.executemany("INSERT INTO pilot_suboperator_permissions(operator_id,permission) VALUES (?,?)",
                   [(identifier, permission) for permission in permissions])


def verify_customers(db, customers):
    if len(set(customers)) != len(customers):
        raise HTTPException(422, "invalid_suboperator_customers")
    for owner in customers:
        if db.execute("SELECT 1 FROM pilot_users WHERE id=? AND role='tester'", (owner,)).fetchone() is None:
            raise HTTPException(422, "invalid_suboperator_customers")


def lookup(db, identifier):
    row = db.execute("""SELECT s.user_id AS id,u.login,s.enabled,s.created FROM pilot_suboperators s
        JOIN pilot_users u ON u.id=s.user_id WHERE s.user_id=? AND u.role='suboperator'""", (identifier,)).fetchone()
    if row is None:
        raise HTTPException(404, "suboperator_not_found")
    customers = db.execute("""SELECT customer_id FROM pilot_suboperator_customers
        WHERE operator_id=? ORDER BY customer_id""", (identifier,))
    return {**dict(row), "enabled": bool(row["enabled"]), "customer_ids": [row[0] for row in customers],
            "permissions": permissions_for(db, identifier)}


def list_accounts(db):
    return [lookup(db, row[0]) for row in db.execute("SELECT user_id FROM pilot_suboperators ORDER BY user_id DESC")]


def replace_assignments(db, identifier, customers):
    db.execute("DELETE FROM pilot_suboperator_customers WHERE operator_id=?", (identifier,))
    db.executemany("INSERT INTO pilot_suboperator_customers VALUES (?,?)",
                   [(identifier, customer) for customer in customers])


def log(db, identifier, actor, action, stamp):
    db.execute("INSERT INTO pilot_suboperator_audit(operator_id,actor,action,created) VALUES (?,?,?,?)",
               (identifier, actor, action, stamp))


def create(db, login, customers, actor, stamp, *, permissions=None):
    name = identity(login)
    if db.execute("SELECT 1 FROM pilot_users WHERE login=?", (name,)).fetchone():
        raise HTTPException(409, "suboperator_identity_in_use")
    verify_customers(db, customers)
    permissions = DEFAULT_PERMISSIONS if permissions is None else permissions
    verify_permissions(permissions)
    password = token_urlsafe(24)
    account = db.execute("INSERT INTO pilot_users(login,password,role,created) VALUES (?,?,'suboperator',?)",
                         (name, password_hash(password), stamp)).lastrowid
    db.execute("INSERT INTO pilot_suboperators VALUES (?,1,?,?)", (account, actor, stamp))
    replace_assignments(db, account, customers)
    replace_permissions(db, account, permissions)
    log(db, account, actor, "create", stamp)
    return lookup(db, account) | {"initial_password": password}


def update(db, identifier, enabled, customers, actor, stamp, *, permissions=None):
    before = lookup(db, identifier)
    if customers is not None:
        verify_customers(db, customers)
    if permissions is not None:
        verify_permissions(permissions)
    if customers is not None:
        replace_assignments(db, identifier, customers)
    if permissions is not None:
        replace_permissions(db, identifier, permissions)
    if customers is not None or permissions is not None:
        db.execute("DELETE FROM pilot_mirror_grants WHERE operator_id=?", (identifier,))
    if enabled is not None and enabled != before["enabled"]:
        db.execute("UPDATE pilot_suboperators SET enabled=? WHERE user_id=?", (enabled, identifier))
        db.execute("DELETE FROM pilot_sessions WHERE user_id=?", (identifier,))
    log(db, identifier, actor, "update", stamp)
    return lookup(db, identifier)


def reset_password(db, identifier, actor, stamp):
    lookup(db, identifier)
    password = token_urlsafe(24)
    db.execute("UPDATE pilot_users SET password=? WHERE id=?", (password_hash(password), identifier))
    db.execute("DELETE FROM pilot_sessions WHERE user_id=?", (identifier,))
    log(db, identifier, actor, "reset_password", stamp)
    return {"initial_password": password}


def enabled(db, identifier):
    return db.execute("SELECT 1 FROM pilot_suboperators WHERE user_id=? AND enabled=1", (identifier,)).fetchone() is not None


def require_customer(db, user, owner):
    if user["role"] == "suboperator" and not db.execute("""SELECT 1 FROM pilot_suboperator_customers a
        JOIN pilot_suboperators s ON s.user_id=a.operator_id
        JOIN pilot_users operator ON operator.id=a.operator_id AND operator.role='suboperator'
        JOIN pilot_users customer ON customer.id=a.customer_id AND customer.role='tester'
        WHERE a.operator_id=? AND a.customer_id=? AND s.enabled=1""", (user["id"], owner)).fetchone():
        raise HTTPException(404, "invalid_identity")


def require_permission(db, user, owner, permission):
    """Authorize on the connection and transaction used by the customer operation."""
    if user["role"] in ("admin", "operator"):
        return
    if user["role"] != "suboperator":
        raise HTTPException(403, "operator_required")
    require_customer(db, user, owner)
    if permission not in permissions_for(db, user["id"]):
        raise HTTPException(403, "suboperator_permission_required")


def scope_id(user):
    return user["id"] if user["role"] == "suboperator" else None
