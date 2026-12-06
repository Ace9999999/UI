"""Run the existing Windows website origin and named tunnel connectors."""

import argparse
import logging
import os
import socket
import subprocess
import sys
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / ".runtime"


def listening(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--database-path", type=Path, default=RUNTIME / "tunnel-beta.sqlite3")
    parser.add_argument("--primary-admin-login", required=True)
    parser.add_argument("--hold-tunnels-file", type=Path)
    args = parser.parse_args()
    database = args.database_path
    if not database.is_absolute() or not database.is_file():
        parser.error("--database-path must identify an existing SQLite file by absolute path")
    if not args.primary_admin_login.strip():
        parser.error("--primary-admin-login cannot be blank")
    os.environ["PILOT_PRIMARY_ADMIN_LOGIN"] = args.primary_admin_login.strip().lower()
    logging.basicConfig(filename=RUNTIME / "hosted-supervisor.log", encoding="utf-8",
                        level=logging.INFO, format="%(asctime)s %(message)s")
    logging.info("Controller %s started", os.getpid())
    python = ROOT / ".venv" / "Scripts" / "python.exe"
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    cloudflared = RUNTIME / "cloudflared" / "cloudflared.exe"
    auth = Path(os.environ["LOCALAPPDATA"]) / "MercadoPilot/CloudflareAuth/.cloudflared"
    workers = [
        ("seed-origin", 47329, [powershell, "-NoProfile", "-NonInteractive", "-File", ROOT / "start-seed-origin.ps1",
                                "-AppDirectory", ROOT, "-DatabasePath", database, "-ManagedInvites", "-StocksOnly"]),
        ("web-origin", 47334, [python, "-B", "-m", "backend.trade_web"]),
    ]
    for role, port in (("web", 59334), ("api", 59329)):
        workers.append((f"{role}-tunnel", port, [
            cloudflared, "tunnel", "--config", auth / f"trade-{role}.yml",
            "--metrics", f"127.0.0.1:{port}", "--no-autoupdate", "run",
        ]))
    active = {}
    while True:
        for name, port, command in workers:
            if name.endswith("-tunnel") and args.hold_tunnels_file and args.hold_tunnels_file.exists():
                continue
            process = active.get(name)
            if process:
                status = process.poll()
                if status is None:
                    continue
                logging.warning("%s exited with %s", name, status)
                active.pop(name)
            if listening(port):
                continue
            try:
                with (RUNTIME / f"managed-{name}.log").open("wb") as log:
                    child = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log,
                                             stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
                active[name] = child
                logging.info("%s started (PID %s)", name, child.pid)
            except OSError:
                logging.exception("Could not start %s", name)
        time.sleep(10)


if __name__ == "__main__":
    sys.exit(main())
