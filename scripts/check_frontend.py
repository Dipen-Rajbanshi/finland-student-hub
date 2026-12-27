"""Static checks for the self-contained frontend template.

Run directly or from CI:

    .\\.venv\\Scripts\\python.exe scripts\\check_frontend.py
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "app" / "templates" / "index.html"


def main() -> int:
    raw = TEMPLATE.read_bytes()
    try:
        text = raw.decode("ascii")
    except UnicodeDecodeError as exc:
        print(f"FAIL: template must stay pure ASCII (HTML entities for symbols): {exc}")
        return 1
    if "???" in text:
        print("FAIL: found '???' – likely a lost-encoding glyph in the template")
        return 1
    match = re.search(r"<script>(.*?)</script>", text, flags=re.DOTALL)
    if not match:
        print("FAIL: inline <script> block not found")
        return 1
    node = shutil.which("node")
    if not node:
        print("SKIP JavaScript syntax check: Node.js is not installed or not on PATH.")
        print("PASS frontend static checks (ASCII and glyph integrity)")
        return 0
    with tempfile.TemporaryDirectory(prefix="fsh-frontend-") as temp_dir:
        script_path = Path(temp_dir) / "inline.js"
        script_path.write_text(match.group(1), encoding="utf-8")
        result = subprocess.run([node, "--check", str(script_path)], capture_output=True, text=True)
        if result.returncode != 0:
            print("FAIL: inline JavaScript did not parse")
            print(result.stderr.strip())
            return result.returncode
    print(f"PASS frontend checks: ASCII template, script parsed by Node {subprocess.run([node, '--version'], capture_output=True, text=True).stdout.strip()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
