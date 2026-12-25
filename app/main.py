from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
import sqlite3
from fastapi import FastAPI, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from app.services.rag import answer_question

BASE_DIR = Path(__file__).resolve().parent.parent
DB_PATH = BASE_DIR / "data" / "app.db"

app = FastAPI(title="Finland Student Hub MVP")
templates = Jinja2Templates(directory=str(BASE_DIR / "app" / "templates"))


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    """Yield a connection that commits on success, rolls back on error and always closes."""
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


@app.get("/api/programmes")
def get_programmes(
    institution_type: str = Query("all", pattern="^(all|university|uas)$"),
    degree_level: str = Query("all", pattern="^(all|bachelor|master)$"),
    q: str = Query(""),
):
    sql = """
        SELECT
            p.id, p.title, p.degree_level, p.language, p.field,
            p.application_route, p.source_url, p.last_verified,
            u.name AS university_name, u.short_name, u.institution_type,
            u.city, u.website_url
        FROM programmes p
        JOIN universities u ON u.id = p.university_id
        WHERE 1=1
    """
    params: list[str] = []
    if institution_type != "all":
        sql += " AND u.institution_type = ?"
        params.append(institution_type)
    if degree_level != "all":
        sql += " AND p.degree_level = ?"
        params.append(degree_level)
    if q.strip():
        sql += " AND (p.title LIKE ? OR p.field LIKE ? OR u.name LIKE ? OR u.city LIKE ?)"
        like = f"%{q.strip()}%"
        params.extend([like, like, like, like])
    sql += " ORDER BY u.city, u.name, p.title"

    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()
    return {"programmes": [dict(r) for r in rows]}


@app.post("/api/chat")
def chat(payload: ChatRequest):
    with get_conn() as conn:
        return answer_question(conn, payload.question, payload.residency)
