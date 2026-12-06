from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


WEB_ROOT = Path(__file__).resolve().parents[1] / ".runtime" / "trade-web"


class TradeWebHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=WEB_ROOT, **kwargs)

    def list_directory(self, path):
        self.send_error(404)
        return None

    def end_headers(self):
        phone_design = urlsplit(self.path).path == "/mobile-ui/Actinver-iPhone.html"
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN" if phone_design else "DENY")
        ancestors = "'self'" if phone_design else "'none'"
        self.send_header("Content-Security-Policy", f"frame-ancestors {ancestors}")
        self.send_header("Referrer-Policy", "no-referrer")
        super().end_headers()


if __name__ == "__main__":
    if not (WEB_ROOT / "index.html").is_file():
        raise SystemExit("Export the Expo web bundle before starting its origin.")
    with ThreadingHTTPServer(("127.0.0.1", 47334), TradeWebHandler) as server:
        server.serve_forever()
