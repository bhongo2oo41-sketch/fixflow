"""FixFlow HTTP API and pages.

Run from the project folder:
    python -m uvicorn app.main:app --reload
Then open http://127.0.0.1:8000 (staff dashboard) or /submit (tenant form).
"""

import logging
import os
import secrets
from pathlib import Path
from typing import Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field
from starlette.middleware.sessions import SessionMiddleware

from . import lease, triage
from .auth import authenticate, current_staff, end_sessions, require_staff, start_session
from .db import get_conn, init_db

log = logging.getLogger("fixflow")
PAGES = Path(__file__).resolve().parent.parent / "pages"

Urgency = Literal["emergency", "high", "medium", "low"]
Status = Literal["needs_review", "approved", "dismissed"]

init_db()
app = FastAPI(title="FixFlow")

SECRET_KEY = os.environ.get("FIXFLOW_SECRET_KEY")
if not SECRET_KEY:
    SECRET_KEY = secrets.token_urlsafe(32)
    log.warning("FIXFLOW_SECRET_KEY is not set. Using a temporary key: staff will be logged out on restart.")

app.add_middleware(
    SessionMiddleware,
    secret_key=SECRET_KEY,
    same_site="lax",
    https_only=os.environ.get("FIXFLOW_HTTPS_ONLY") == "1",
    max_age=8 * 60 * 60,  # 8-hour shift
)


class LeaseQuestionIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=200)


class RequestIn(BaseModel):
    message: str = Field(min_length=3, max_length=2000)


class TicketPatch(BaseModel):
    description: Optional[str] = Field(default=None, min_length=1, max_length=500)
    urgency: Optional[Urgency] = None


@app.get("/")
def dashboard(request: Request):
    if current_staff(request) is None:
        return RedirectResponse("/login", status_code=303)
    return FileResponse(PAGES / "dashboard.html")


@app.get("/submit")
def submit_page():
    return FileResponse(PAGES / "submit.html")


@app.get("/lease")
def lease_page(request: Request):
    if current_staff(request) is None:
        return RedirectResponse("/login", status_code=303)
    return FileResponse(PAGES / "lease.html")


@app.get("/login")
def login_page(request: Request):
    if current_staff(request) is not None:
        return RedirectResponse("/", status_code=303)
    return FileResponse(PAGES / "login.html")


@app.post("/api/login")
def login(body: LoginIn, request: Request):
    staff_id = authenticate(body.email, body.password)
    if staff_id is None:
        raise HTTPException(status_code=401, detail="Email or password is incorrect")
    start_session(request, staff_id)
    return {"ok": True}


@app.post("/api/logout")
def logout(request: Request):
    # Logging out also ends any other browser sessions for this account.
    end_sessions(request)
    return {"ok": True}


@app.get("/api/me")
def me(staff: dict = Depends(require_staff)):
    return staff


@app.post("/api/lease/ask")
def ask_lease(body: LeaseQuestionIn, staff: dict = Depends(require_staff)):
    try:
        return lease.ask(body.question.strip())
    except Exception:
        log.exception("Lease question failed")
        raise HTTPException(status_code=502, detail="The lease assistant is unavailable right now.")


@app.post("/api/requests", status_code=201)
def create_request(body: RequestIn):
    # Public on purpose: tenants do not have accounts yet.
    message = body.message.strip()
    try:
        result = triage.run(message)
        issues = result["issues"]
    except Exception:
        # Never lose a tenant's message because triage failed. Create a high-urgency
        # ticket so a person sees it, rather than letting it sit unread.
        log.exception("Triage failed; creating a review ticket instead")
        result = {"unit": None, "building": None, "tenant_availability": None,
                  "source": "triage-error"}
        issues = [{
            "description": "Automatic triage failed. Review the original message.",
            "category": "other",
            "urgency": "high",
            "urgency_reason": "Could not be classified automatically",
        }]

    with get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO requests (raw_message, unit, building, tenant_availability, source)
               VALUES (?, ?, ?, ?, ?)""",
            (message, result["unit"], result["building"],
             result["tenant_availability"], result["source"]),
        )
        request_id = cur.lastrowid
        for issue in issues:
            conn.execute(
                """INSERT INTO tickets (request_id, description, category, urgency, urgency_reason)
                   VALUES (?, ?, ?, ?, ?)""",
                (request_id, issue["description"], issue["category"],
                 issue["urgency"], issue["urgency_reason"]),
            )

    return {
        "request_id": request_id,
        "unit": result["unit"],
        "building": result["building"],
        "tickets_created": len(issues),
        "source": result["source"],
    }


@app.get("/api/tickets")
def list_tickets(
    status: Optional[Status] = None,
    urgency: Optional[Urgency] = None,
    staff: dict = Depends(require_staff),
):
    sql = """
        SELECT t.*, r.unit, r.building, r.raw_message, r.source
        FROM tickets t JOIN requests r ON r.id = t.request_id
        WHERE 1 = 1
    """
    params = []
    if status:
        sql += " AND t.status = ?"
        params.append(status)
    if urgency:
        sql += " AND t.urgency = ?"
        params.append(urgency)
    sql += """
        ORDER BY CASE t.urgency WHEN 'emergency' THEN 0 WHEN 'high' THEN 1
                                WHEN 'medium' THEN 2 ELSE 3 END,
                 t.id DESC
    """
    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(row) for row in rows]


def _set_status(ticket_id: int, status: str):
    with get_conn() as conn:
        cur = conn.execute(
            "UPDATE tickets SET status = ?, reviewed_at = datetime('now') WHERE id = ?",
            (status, ticket_id),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Ticket not found")
    return {"id": ticket_id, "status": status}


@app.post("/api/tickets/{ticket_id}/approve")
def approve(ticket_id: int, staff: dict = Depends(require_staff)):
    return _set_status(ticket_id, "approved")


@app.post("/api/tickets/{ticket_id}/dismiss")
def dismiss(ticket_id: int, staff: dict = Depends(require_staff)):
    return _set_status(ticket_id, "dismissed")


@app.patch("/api/tickets/{ticket_id}")
def edit_ticket(ticket_id: int, body: TicketPatch, staff: dict = Depends(require_staff)):
    # Field names come from the TicketPatch model, not from user input, so building
    # the SET clause from them is safe. Values are always passed as parameters.
    fields = body.model_dump(exclude_none=True)
    if not fields:
        raise HTTPException(status_code=400, detail="Nothing to update")
    assignments = ", ".join(f"{name} = ?" for name in fields)
    with get_conn() as conn:
        cur = conn.execute(
            f"UPDATE tickets SET {assignments} WHERE id = ?",
            (*fields.values(), ticket_id),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Ticket not found")
    return {"id": ticket_id, **fields}
