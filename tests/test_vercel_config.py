import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def test_vercel_uses_fastapi_preset_without_rewriting_request_paths():
    config = json.loads((ROOT / "vercel.json").read_text(encoding="utf-8"))
    # Vercel chooses the FastAPI instance named app in app/main.py automatically.
    # A catch-all rewrite to another file makes the ASGI app receive the target path.
    assert "rewrites" not in config
    assert "builds" not in config
    assert config["functions"]["app/main.py"]["includeFiles"] == "data/*.json"
    main_source = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
    assert "app = FastAPI(" in main_source
    assert (ROOT / ".python-version").read_text(encoding="utf-8").strip() == "3.12"
    assert not (ROOT / "api" / "index.py").exists()
