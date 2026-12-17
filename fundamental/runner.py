from __future__ import annotations

import base64
import lzma
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PAYLOAD = ROOT / "payload"


def _decode(stem: str) -> str:
    parts = sorted(PAYLOAD.glob(f"{stem}.xz.b64.part-*"))
    if not parts:
        raise SystemExit(f"Missing uploaded fundamental payload: {stem}")
    encoded = "".join(part.read_text(encoding="ascii").strip() for part in parts)
    try:
        raw = lzma.decompress(base64.b64decode(encoded, validate=True))
        return raw.decode("utf-8")
    except Exception as exc:
        raise SystemExit(f"Could not decode fundamental payload {stem}: {exc}") from exc


def run(kind: str, arguments: list[str]) -> None:
    if kind not in {"screener", "alerts"}:
        raise SystemExit("Choose 'screener' or 'alerts'.")
    stem = "screener.py" if kind == "screener" else "alerts.py"
    source = _decode(stem)
    filename = str(ROOT / f"{kind}_uploaded.py")
    sys.argv = [filename, *arguments]
    namespace = {"__name__": "__main__", "__file__": filename}
    exec(compile(source, filename, "exec"), namespace, namespace)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("Usage: python fundamental/runner.py screener|alerts [arguments]")
    run(sys.argv[1], sys.argv[2:])
