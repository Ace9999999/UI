import argparse
from datetime import datetime
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import zipfile

BACKEND_SHA = '728ff302007d4fa3ee3bee5cd6f1e0d95ba85301'
FRONTEND = Path(__file__).resolve().parents[1] / 'public'


def seed_groups(db, accounts, store, admin_login, password, timestamp):
    admin = db.execute('SELECT id, role FROM pilot_users WHERE login=?', (store.identity(admin_login),)).fetchone()
    password_hash = store.password_hash(password)
    for group in ('scope', 'other-scope'):
        master_id, child_id = [
            db.execute("INSERT INTO pilot_users (login,password,role,created) VALUES (?,?,'tester',?)",
                       (f'{group}-{kind}@example.test', password_hash, timestamp)).lastrowid
            for kind in ('master', 'child')
        ]
        for owner in (master_id, child_id):
            db.executemany("INSERT INTO pilot_wallets VALUES (?,'local',?,?,?,NULL)",
                           [(owner, market, cash, cash) for market, cash in store.MARKET_CASH.items()])
        accounts.create_master(db, admin, accounts.AccountAssignment(user_id=master_id, reason='UI test fixture'))
        accounts.assign_child(db, master_id, admin, accounts.AccountAssignment(user_id=child_id, reason='UI test fixture'))


def main():
    parser = argparse.ArgumentParser(description='Serve the Trading UI with the pinned local simulated API.')
    parser.add_argument('--backend-git', type=Path, required=True,
                        help='Path to a Git repository containing the pinned backend commit')
    parser.add_argument('--artifacts', type=Path, help='Directory for the isolated SQLite fixture')
    args = parser.parse_args()
    backend = subprocess.check_output(['git', 'archive', '--format=zip', BACKEND_SHA, 'backend'], cwd=args.backend_git)
    work = Path(tempfile.mkdtemp(prefix='pilot-local-', dir=args.artifacts))
    with zipfile.ZipFile(BytesIO(backend)) as bundle:
        bundle.extractall(work)

    admin_login = os.environ.get('PILOT_TEST_ADMIN_LOGIN')
    admin_password = os.environ.get('PILOT_TEST_ADMIN_PASSWORD')
    operator_login = os.environ.get('PILOT_TEST_OPERATOR_LOGIN')
    operator_password = os.environ.get('PILOT_TEST_OPERATOR_PASSWORD')
    group_password = os.environ.get('PILOT_TEST_GROUP_PASSWORD')
    if bool(admin_login) != bool(admin_password) or bool(operator_login) != bool(operator_password):
        parser.error('Set the login and password together for each optional test account')
    if group_password and not admin_login:
        parser.error('The group fixture requires a local test administrator')

    for key in tuple(os.environ):
        if key.startswith(('PILOT_', 'TRADING_', 'TWELVE_DATA_', 'APCA_', 'ALPACA_')):
            os.environ.pop(key)
    temporary_db = tempfile.TemporaryDirectory(prefix='pilot-ui-')
    database = Path(temporary_db.name) / 'pilot-auth-fixture.sqlite3'
    os.environ.update(
        PILOT_LOCAL_AUTH_DEMO='1', PILOT_AUTH_DEMO_DB_PATH=str(database),
        PILOT_AUTH_DEMO_INVITE='local-pilot-fixture', PILOT_MARKET_MODE='demo',
        PILOT_ECB_FX='0', PILOT_AUTO_FX='1', PILOT_STOCKS_ONLY='1', PILOT_STOCK_SESSIONS='1',
    )
    if admin_login:
        os.environ.update(PILOT_ADMIN_LOGIN=admin_login, PILOT_ADMIN_PASSWORD=admin_password)
    sys.path.insert(0, str(work))
    import uvicorn
    from backend import pilot, pilot_accounts, pilot_fx, pilot_local, pilot_ops, pilot_server, pilot_store, pilot_trades

    # Keep the three simulated exchanges in regular session with a reproducible quote tick.
    timestamp = int(datetime.fromisoformat('2026-12-02T15:00:00+00:00').timestamp())
    for module in (pilot, pilot_accounts, pilot_fx, pilot_ops, pilot_server, pilot_store, pilot_trades):
        module.now = lambda: timestamp

    pilot_store.initialize()
    with pilot_store.store(write=True) as db:
        if operator_login:
            db.execute("INSERT INTO pilot_users (login,password,role,created) VALUES (?,?,'operator',?)",
                       (pilot_store.identity(operator_login), pilot_store.password_hash(operator_password), timestamp))
        if group_password:
            seed_groups(db, pilot_accounts, pilot_store, admin_login, group_password, timestamp)

    front_handler = partial(SimpleHTTPRequestHandler, directory=str(FRONTEND))
    with ThreadingHTTPServer(('127.0.0.1', 8081), front_handler) as front:
        threading.Thread(target=front.serve_forever, daemon=True).start()
        print(f'frontend=http://127.0.0.1:8081/ backend_commit={BACKEND_SHA}', flush=True)
        print(f'database={database} frozen_clock=2026-12-02T15:00:00Z', flush=True)
        try:
            uvicorn.run(pilot_local.create_app(), host='127.0.0.1', port=47327)
        finally:
            front.shutdown()
            temporary_db.cleanup()


if __name__ == '__main__':
    main()
