from __future__ import annotations

import base64
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HTML = ROOT / "client/index.html"


def inject(
    document: str,
    route: str,
    marker: str,
    source_files: tuple[tuple[str, str], ...],
) -> str:
    scripts = "".join(
        f'<script id="{script_id}">'
        f'{(ROOT / source_file).read_text(encoding="utf-8")}</script>'
        for script_id, source_file in source_files
    )
    payload = base64.b64encode(scripts.encode("utf-8")).decode("ascii")
    prefix = (
        f"if(p==='{route}'&&!d[0].includes('{marker}'))"
        "{d[0]=d[0].replace('</body>',"
    )
    suffix = "+'</body>')}"
    start = document.find(prefix)
    if start < 0:
        raise RuntimeError(f"Cannot find {route!r} preview injection point")
    end = document.find(suffix, start)
    if end < 0:
        raise RuntimeError(f"Cannot find end of {route!r} preview injection")
    end += len(suffix)
    decoder = (
        "new TextDecoder().decode(Uint8Array.from(atob('"
        + payload
        + "'),c=>c.charCodeAt(0)))"
    )
    return document[:start] + prefix + decoder + suffix + document[end:]


def inject_outer_script(document: str, script_file: str, script_id: str) -> str:
    marker = f'<script id="{script_id}">'
    start = document.find(marker)
    if start >= 0:
        end = document.find("</script>", start)
        if end < 0:
            raise RuntimeError(f"Cannot find end of outer script {script_id!r}")
        document = document[:start] + document[end + len("</script>"):]
    closing_body = document.rfind("</body>")
    if closing_body < 0:
        raise RuntimeError("Cannot find outer document closing body tag")
    source = (ROOT / script_file).read_text(encoding="utf-8")
    tag = f'{marker}{source}</script>'
    return document[:closing_body] + tag + document[closing_body:]


def main() -> None:
    document = HTML.read_text(encoding="utf-8")
    document = inject(
        document,
        "markets",
        "web-account-ui-v1",
        (("web-account-ui-v1", "web-account-ui.js"),
         ("web-investment-ui-v1", "web-investment-ui.js")),
    )
    document = inject(
        document,
        "app",
        "account-ui-v1",
        (("account-ui-v1", "account-ui-modules.js"),
         ("trading-ui-modules-v1", "trading-ui-modules.js")),
    )
    document = inject_outer_script(
        document, "trade-demo-interactions.js", "trade-demo-interactions-v1"
    )
    HTML.write_text(document, encoding="utf-8")
    print(f"Updated embedded Web and App account UIs in {HTML.name}")


if __name__ == "__main__":
    main()
