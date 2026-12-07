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

BACKEND_SHA = '51aedf27edca478ac30567a1f2cfc97513438746'
FRONTEND = Path(__file__).resolve().parents[1] / 'public'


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
    if bool(admin_login) != bool(admin_password) or bool(operator_login) != bool(operator_password):
        parser.error('Set the login and password together for each optional test account')

    for key in tuple(os.environ):
        if key.startswith(('PILOT_', 'TRADING_', 'TWELVE_DATA_', 'APCA_', 'ALPACA_')):
            os.environ.pop(key)
    os.environ.update(
        TRADING_PILOT_DB_PATH=str(work / 'isolated.sqlite3'),
        PILOT_INVITE_CODE='local-pilot-fixture', PILOT_MARKET_MODE='demo',
        PILOT_ECB_FX='0', PILOT_AUTO_FX='1', PILOT_STOCKS_ONLY='1', PILOT_STOCK_SESSIONS='1',
    )
    if admin_login:
        os.environ.update(PILOT_ADMIN_LOGIN=admin_login, PILOT_ADMIN_PASSWORD=admin_password)
    sys.path.insert(0, str(work))
    import uvicorn
    from backend import pilot, pilot_fx, pilot_ops, pilot_server, pilot_store, pilot_trades

    # Keep the three simulated exchanges in regular session with a reproducible quote tick.
    timestamp = int(datetime.fromisoformat('2026-12-02T15:00:00+00:00').timestamp())
    for module in (pilot, pilot_fx, pilot_server, pilot_store, pilot_trades):
        module.now = lambda: timestamp

    if operator_login:
        pilot_store.initialize()
        with pilot_store.store(write=True) as db:
            db.execute("INSERT INTO pilot_users (login,password,role,created) VALUES (?,?,'operator',?)",
                       (pilot_store.identity(operator_login), pilot_store.password_hash(operator_password), timestamp))

    # Reuse pinned operations routes with the fixture's existing loopback CORS and isolated database.
    pilot_server.app.mount('', pilot_ops.app)
    front_handler = partial(SimpleHTTPRequestHandler, directory=str(FRONTEND))
    with ThreadingHTTPServer(('127.0.0.1', 8081), front_handler) as front:
        threading.Thread(target=front.serve_forever, daemon=True).start()
        print(f'frontend=http://127.0.0.1:8081/ backend_commit={BACKEND_SHA}', flush=True)
        print(f'database={work / "isolated.sqlite3"} frozen_clock=2026-12-02T15:00:00Z', flush=True)
        try:
            uvicorn.run(pilot_server.app, host='127.0.0.1', port=47327)
        finally:
            front.shutdown()


if __name__ == '__main__':
    main()
