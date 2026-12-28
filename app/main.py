from collections.abc import Iterator
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import uuid
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from app import __version__
from app.services.rag import answer_question, configured_ai_mode, last_gateway_diagnostic
from app.services.rate_limit import SlidingWindowLimiter
from scripts.seed_db import seed as seed_database

BASE_DIR = Path(__file__).resolve().parent.parent
_runtime_data_dir = os.getenv("FSH_DATA_DIR", "").strip()
if _runtime_data_dir:
    DB_PATH = Path(_runtime_data_dir) / "app.db"
elif os.getenv("VERCEL"):
    # Vercel functions have a read-only bundle; /tmp is writable per instance.
    DB_PATH = Path(tempfile.gettempdir()) / "finland-student-hub" / "app.db"
else:
    DB_PATH = BASE_DIR / "data" / "app.db"
CATALOGUE_META_PATH = BASE_DIR / "data" / "catalogue_meta.json"
HAAGA_PILOT_PATH = BASE_DIR / "data" / "haaga_itbba_pilot.json"
_db_init_lock = threading.Lock()
_ready_db_paths: set[str] = set()
chat_limiter = SlidingWindowLimiter(
    limit=int(os.getenv("FSH_CHAT_RATE_LIMIT", "12")),
    window_seconds=int(os.getenv("FSH_CHAT_WINDOW_SECONDS", "60")),
)

app = FastAPI(title="Finland Student Hub", version=__version__)
templates = Jinja2Templates(directory=str(BASE_DIR / "app" / "templates"))
app.add_middleware(GZipMiddleware, minimum_size=800)


def _database_is_ready(path: Path) -> bool:
    """Check for a complete seed, not merely a file that another process just opened."""
    if not path.exists():
        return False
    try:
        conn = sqlite3.connect(path)
        try:
            rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
            names = {row[0] for row in rows}
            if not {"universities", "programmes", "deadlines", "services", "kb_chunks", "chat_cache"} <= names:
                return False
            return conn.execute("SELECT COUNT(*) FROM universities").fetchone()[0] > 0
        finally:
            conn.close()
    except sqlite3.Error:
        return False


def ensure_database() -> None:
    """Create or repair the generated SQLite database on serverless writable storage.

    Several function instances may start together and share /tmp. Each seeds a
    unique temporary file, then atomically renames the finished database into
    place so no request can observe a partially populated file.
    """
    path_key = str(DB_PATH)
    if path_key in _ready_db_paths:
        return
    with _db_init_lock:
        if path_key in _ready_db_paths:
            return
        if not _database_is_ready(DB_PATH):
            DB_PATH.parent.mkdir(parents=True, exist_ok=True)
            temp_path = DB_PATH.with_name(
                f".{DB_PATH.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp"
            )
            try:
                seed_database(db_path=temp_path)
                if not _database_is_ready(temp_path):
                    raise RuntimeError("Seeded runtime database failed validation")
                os.replace(temp_path, DB_PATH)
            finally:
                if temp_path.exists():
                    temp_path.unlink(missing_ok=True)
        _ready_db_paths.add(path_key)


@app.middleware("http")
async def production_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com data:; img-src 'self' data:; "
        "connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    )
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    """Yield a connection that commits on success, rolls back on error and always closes."""
    ensure_database()
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=500)
    residency: str = Field("non_eu", pattern="^(eu|non_eu)$")


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    return templates.TemplateResponse(request, "index.html", {"request": request})


@app.get("/api/meta")
def get_meta():
    """Expose the running app version and the provenance of its catalogue snapshot."""
    try:
        catalogue = json.loads(CATALOGUE_META_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        catalogue = None
    return {"version": __version__, "catalogue": catalogue}


@app.get("/api/health")
def health(request: Request):
    """Lightweight readiness probe for uptime monitors and deployments."""
    try:
        with get_conn() as conn:
            quick_check = conn.execute("PRAGMA quick_check").fetchone()[0]
            programmes = conn.execute("SELECT COUNT(*) FROM programmes").fetchone()[0]
            universities = conn.execute("SELECT COUNT(*) FROM universities").fetchone()[0]
    except Exception:
        raise HTTPException(status_code=503, detail="Service unavailable")
    if quick_check != "ok":
        raise HTTPException(status_code=503, detail="Service unavailable")
    try:
        snapshot = json.loads(CATALOGUE_META_PATH.read_text(encoding="utf-8")).get("snapshot_date")
    except (OSError, json.JSONDecodeError):
        snapshot = None
    oidc_token = request.headers.get("x-vercel-oidc-token")
    return {
        "status": "ok",
        "version": __version__,
        "database": "ok",
        "universities": universities,
        "programmes": programmes,
        "catalogue_snapshot": snapshot,
        "ai_mode": configured_ai_mode(oidc_token),
    }


@app.get("/api/haaga/pilot")
def get_haaga_pilot():
    """Return the verified Haaga-Helia ITBBA individual-course planning snapshot."""
    try:
        return json.loads(HAAGA_PILOT_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        raise HTTPException(status_code=503, detail="Haaga-Helia pilot data is not available")


@app.get("/api/journey")
def get_journey(
    residency: str = Query("non_eu", pattern="^(eu|non_eu)$"),
    city: str = Query("helsinki"),
):
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT * FROM checklist_items
            WHERE residency_scope IN ('all', ?)
              AND city_scope IN ('all', ?)
            ORDER BY CASE stage
                WHEN 'apply' THEN 1
                WHEN 'immigration' THEN 2
                WHEN 'housing' THEN 3
                WHEN 'after_arrival' THEN 4
                ELSE 5
            END, sort_order
            """,
            (residency, city),
        ).fetchall()
    return {"items": [dict(r) for r in rows]}


@app.get("/api/deadlines")
def get_deadlines(residency: str = Query("non_eu", pattern="^(eu|non_eu)$")):
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT * FROM deadlines
            WHERE residency_scope IN ('all', ?)
            ORDER BY start_date
            """,
            (residency,),
        ).fetchall()
    return {"deadlines": [dict(r) for r in rows]}


@app.get("/api/services")
def get_services(
    city: str = Query("helsinki"),
    category: str = Query("all"),
):
    with get_conn() as conn:
        if category == "all":
            rows = conn.execute(
                "SELECT * FROM services WHERE city_scope IN ('all', ?) ORDER BY category, name",
                (city,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM services WHERE city_scope IN ('all', ?) AND category = ? ORDER BY name",
                (city, category),
            ).fetchall()
    return {"services": [dict(r) for r in rows]}


@app.get("/api/universities")
def get_universities(
    institution_type: str = Query("all", pattern="^(all|university|uas)$"),
):
    sql = """
        SELECT
            u.id, u.name, u.short_name, u.institution_type, u.city,
            u.website_url, u.last_verified, COUNT(p.id) AS programme_count
        FROM universities u
        LEFT JOIN programmes p ON p.university_id = u.id
    """
    params: list[object] = []
    if institution_type != "all":
        sql += " WHERE u.institution_type = ?"
        params.append(institution_type)
    sql += """
        GROUP BY u.id
        ORDER BY CASE u.institution_type WHEN 'uas' THEN 1 ELSE 2 END,
                 u.name COLLATE NOCASE
    """
    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()
    return {"universities": [dict(r) for r in rows]}


@app.get("/api/programmes")
def get_programmes(
    institution_type: str = Query("all", pattern="^(all|university|uas)$"),
    degree_level: str = Query("all", pattern="^(all|bachelor|master|bachelor_master)$"),
    university_id: int | None = Query(None, ge=1),
    q: str = Query(""),
):
    sql = """
        SELECT
            p.id, p.oid, p.university_id, p.title, p.degree_level, p.credits, p.duration_months,
            p.description, p.source_url, p.last_verified,
            u.name AS university_name, u.short_name, u.institution_type,
            u.city, u.website_url
        FROM programmes p
        JOIN universities u ON u.id = p.university_id
        WHERE 1=1
    """
    params: list[object] = []
    if institution_type != "all":
        sql += " AND u.institution_type = ?"
        params.append(institution_type)
    if degree_level != "all":
        sql += " AND p.degree_level = ?"
        params.append(degree_level)
    if university_id is not None:
        sql += " AND p.university_id = ?"
        params.append(university_id)
    if q.strip():
        sql += " AND (p.title LIKE ? OR p.description LIKE ? OR u.name LIKE ? OR u.short_name LIKE ? OR u.city LIKE ?)"
        like = f"%{q.strip()}%"
        params.extend([like] * 5)
    sql += " ORDER BY u.name COLLATE NOCASE, p.title COLLATE NOCASE, p.oid"

    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()
    return {"programmes": [dict(r) for r in rows]}


@app.post("/api/chat")
def chat(payload: ChatRequest, request: Request):
    client_ip = (
        request.headers.get("x-real-ip")
        or request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        or (request.client.host if request.client else "unknown")
    )
    retry_after = chat_limiter.retry_after(client_ip)
    if retry_after is not None:
        raise HTTPException(
            status_code=429,
            detail="Too many questions just now. Please wait a moment and try again.",
            headers={"Retry-After": str(retry_after)},
        )
    # Vercel supplies a short-lived OIDC token on each invocation. Read it per
    # request rather than caching it at module startup.
    oidc_token = request.headers.get("x-vercel-oidc-token")
    with get_conn() as conn:
        result = answer_question(conn, payload.question, payload.residency, gateway_token=oidc_token)
    if request.headers.get("x-fsh-debug") == "1":
        result["gateway_diagnostic"] = last_gateway_diagnostic()
    return result


@app.get("/api/programmes/{oid}")
def get_programme(oid: str):
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT
                p.id, p.oid, p.university_id, p.title, p.degree_level, p.credits,
                p.duration_months, p.description, p.details_json, p.source_url,
                p.last_verified, u.name AS university_name, u.short_name,
                u.institution_type, u.city, u.website_url
            FROM programmes p
            JOIN universities u ON u.id = p.university_id
            WHERE p.oid = ?
            """,
            (oid,),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Programme not found")
    programme = dict(row)
    try:
        programme["details"] = json.loads(programme.pop("details_json") or "{}")
    except json.JSONDecodeError:
        programme["details"] = {}
    return {"programme": programme}
