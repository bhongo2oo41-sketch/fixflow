"""API tests. They use the keyword fallback, so no API key or network is needed."""

import os
import tempfile

# Point the app at a throwaway database before it is imported.
os.environ["FIXFLOW_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ.pop("ANTHROPIC_API_KEY", None)
os.environ["FIXFLOW_SECRET_KEY"] = "test-secret-key"

from fastapi.testclient import TestClient  # noqa: E402

from app import triage  # noqa: E402
from app.auth import create_staff  # noqa: E402
from app.main import app  # noqa: E402

STAFF_EMAIL = "manager@example.com"
STAFF_PASSWORD = "correct horse battery"
create_staff(STAFF_EMAIL, STAFF_PASSWORD)

# `client` is logged in as staff. `anon` has no session.
client = TestClient(app)
assert client.post("/api/login", json={"email": STAFF_EMAIL, "password": STAFF_PASSWORD}).status_code == 200
anon = TestClient(app)


def submit(message):
    res = client.post("/api/requests", json={"message": message})
    assert res.status_code == 201, res.text
    return res.json()


def tickets(**params):
    res = client.get("/api/tickets", params=params)
    assert res.status_code == 200
    return res.json()


# --- triage ---------------------------------------------------------------

def test_keyword_triage_finds_unit_building_and_two_issues():
    result = triage.keyword_triage(
        "hey the thing under the sink is dripping again and theres a weird smell, "
        "also my bedroom window wont lock. unit 4B on Elm st. im home after 5"
    )
    assert result["unit"] == "4B"
    assert result["building"] == "Elm Street"
    categories = {i["category"] for i in result["issues"]}
    assert categories == {"plumbing", "locks"}


def test_gas_smell_is_emergency():
    result = triage.keyword_triage("I smell gas in the kitchen, 2A Oak Ave")
    assert result["building"] == "Oak Avenue"
    assert result["issues"][0]["urgency"] == "emergency"


def test_front_door_lock_is_emergency_but_window_lock_is_high():
    front = triage.keyword_triage("my front door wont lock at all. 1A elm")
    window = triage.keyword_triage("bedroom window wont lock. 1A elm")
    assert front["issues"][0]["urgency"] == "emergency"
    assert window["issues"][0]["urgency"] == "high"


def test_missing_unit_is_null_not_guessed():
    result = triage.keyword_triage("my toilet keeps running all night")
    assert result["unit"] is None
    assert result["building"] is None


def test_unrecognised_message_is_flagged_for_review():
    result = triage.keyword_triage("can I get a parking permit? 1C maple court")
    assert result["issues"][0]["category"] == "other"
    assert "review" in result["issues"][0]["urgency_reason"].lower()


def test_run_uses_fallback_without_api_key():
    assert triage.run("no hot water since this morning, 2C maple")["source"] == "keyword-fallback"


# --- API ------------------------------------------------------------------

def test_submit_creates_tickets_and_they_need_review():
    created = submit("I smell gas in the kitchen, 2A Oak Ave")
    assert created["tickets_created"] == 1
    gas = [t for t in tickets(status="needs_review") if t["request_id"] == created["request_id"]]
    assert len(gas) == 1
    assert gas[0]["urgency"] == "emergency"
    assert gas[0]["unit"] == "2A"


def test_emergencies_sort_first():
    submit("no hot water since this morning. 3B elm")
    submit("I smell gas in the kitchen. 3B elm")
    urgencies = [t["urgency"] for t in tickets(status="needs_review")]
    assert urgencies == sorted(urgencies, key=["emergency", "high", "medium", "low"].index)


def test_approve_and_dismiss_change_status():
    created = submit("the closet door is squeaking. 4A maple")
    ticket_id = next(t["id"] for t in tickets() if t["request_id"] == created["request_id"])

    assert client.post(f"/api/tickets/{ticket_id}/approve").json()["status"] == "approved"
    approved = [t for t in tickets(status="approved") if t["id"] == ticket_id]
    assert approved and approved[0]["reviewed_at"] is not None

    assert client.post(f"/api/tickets/{ticket_id}/dismiss").json()["status"] == "dismissed"


def test_staff_can_edit_urgency():
    created = submit("the fridge stopped working. 5D elm")
    ticket_id = next(t["id"] for t in tickets() if t["request_id"] == created["request_id"])
    res = client.patch(f"/api/tickets/{ticket_id}", json={"urgency": "high"})
    assert res.status_code == 200
    assert next(t for t in tickets() if t["id"] == ticket_id)["urgency"] == "high"


def test_patch_rejects_unknown_urgency_and_empty_body():
    assert client.patch("/api/tickets/1", json={"urgency": "extreme"}).status_code == 422
    assert client.patch("/api/tickets/1", json={}).status_code == 400


def test_unknown_ticket_returns_404():
    assert client.post("/api/tickets/999999/approve").status_code == 404


def test_empty_message_is_rejected():
    assert client.post("/api/requests", json={"message": "hi"}).status_code == 422


def test_public_pages_load():
    assert anon.get("/submit").status_code == 200
    assert anon.get("/login").status_code == 200


def test_dashboard_loads_for_staff():
    assert client.get("/", follow_redirects=False).status_code == 200


# --- staff login ----------------------------------------------------------

def test_dashboard_redirects_anonymous_visitors_to_login():
    res = anon.get("/", follow_redirects=False)
    assert res.status_code == 303
    assert res.headers["location"] == "/login"


def test_staff_routes_reject_anonymous_requests():
    assert anon.get("/api/tickets").status_code == 401
    assert anon.post("/api/tickets/1/approve").status_code == 401
    assert anon.post("/api/tickets/1/dismiss").status_code == 401
    assert anon.patch("/api/tickets/1", json={"urgency": "low"}).status_code == 401
    assert anon.get("/api/me").status_code == 401


def test_tenant_can_still_submit_without_login():
    res = anon.post("/api/requests", json={"message": "the light in the hall is flickering. 2B elm"})
    assert res.status_code == 201


def test_wrong_password_and_unknown_email_get_the_same_error():
    wrong_password = anon.post("/api/login", json={"email": STAFF_EMAIL, "password": "nope-nope-nope"})
    unknown_email = anon.post("/api/login", json={"email": "nobody@example.com", "password": STAFF_PASSWORD})
    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()


def test_login_is_case_insensitive_on_email():
    res = TestClient(app).post("/api/login", json={"email": STAFF_EMAIL.upper(), "password": STAFF_PASSWORD})
    assert res.status_code == 200


# Logout tests use their own account, so they don't end the session of `client`.
LOGOUT_EMAIL, LOGOUT_PASSWORD = "logout-test@example.com", "another-long-password"
create_staff(LOGOUT_EMAIL, LOGOUT_PASSWORD)


def test_logout_ends_the_session():
    session = TestClient(app)
    session.post("/api/login", json={"email": LOGOUT_EMAIL, "password": LOGOUT_PASSWORD})
    assert session.get("/api/me").json()["email"] == LOGOUT_EMAIL
    session.post("/api/logout")
    assert session.get("/api/me").status_code == 401


def test_old_cookie_stops_working_after_logout():
    # Copy the cookie before logging out, then replay it afterwards.
    session = TestClient(app)
    session.post("/api/login", json={"email": LOGOUT_EMAIL, "password": LOGOUT_PASSWORD})
    stolen_cookie = session.cookies.get("session")
    assert stolen_cookie
    session.post("/api/logout")

    replay = TestClient(app)
    replay.cookies.set("session", stolen_cookie)
    assert replay.get("/api/me").status_code == 401


def test_short_passwords_are_refused_when_creating_accounts():
    import pytest
    with pytest.raises(ValueError):
        create_staff("short@example.com", "tiny")


def test_password_hash_is_not_the_password():
    from app.auth import hash_password, verify_password
    stored = hash_password("a-long-password")
    assert "a-long-password" not in stored
    assert verify_password("a-long-password", stored)
    assert not verify_password("a-long-passwOrd", stored)


# --- lease Q&A ------------------------------------------------------------

from app import lease  # noqa: E402


def test_lease_loads_all_clauses():
    clauses = lease.load_clauses()
    assert len(clauses) == 11
    assert clauses[0]["clause_id"] == "2.1"


def test_lease_search_finds_drain_clause_and_stems_words():
    # "clogged" should match "clog" in clause 4.2 through the stemmer.
    assert lease.stem("clogged") == lease.stem("clog") == "clog"
    hits = lease.get_index().search("Who pays for a clogged drain?")
    assert hits[0][0]["clause_id"] == "4.2"


def test_lease_refuses_when_not_covered(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    result = lease.ask("Can I get a parking permit for my car?")
    assert result["grounded"] is False
    assert result["citations"] == []


def test_lease_keyword_answer_cites_clause(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    result = lease.ask("When is rent due?")
    assert result["grounded"] is True
    assert result["citations"][0]["clause_id"] == "2.1"
    assert result["source"] == "keyword-extract"


def test_lease_endpoint_requires_staff_login():
    assert anon.post("/api/lease/ask", json={"question": "When is rent due?"}).status_code == 401
    assert anon.get("/lease", follow_redirects=False).status_code == 303


def test_lease_endpoint_answers_for_staff(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    res = client.post("/api/lease/ask", json={"question": "Who changes the locks between tenancies?"})
    assert res.status_code == 200
    assert res.json()["citations"][0]["clause_id"] == "6.1"


def test_claude_path_drops_citations_it_invents(monkeypatch):
    # Stand-in for the Anthropic client: the model "cites" 4.2 (retrieved) and 99.9 (not retrieved).
    from types import SimpleNamespace
    import anthropic

    answer = lease.LeaseAnswer(
        answer="The tenant pays for blockages they caused, up to $150.",
        cited_clause_ids=["4.2", "99.9"],
        grounded=True,
    )

    class FakeMessages:
        def parse(self, **kwargs):
            assert kwargs["model"] == lease.MODEL
            assert kwargs["output_format"] is lease.LeaseAnswer
            return SimpleNamespace(parsed_output=answer)

    class FakeClient:
        messages = FakeMessages()

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(anthropic, "Anthropic", lambda *a, **k: FakeClient())

    result = lease.ask("Who pays for a clogged drain?")
    assert result["grounded"] is True
    assert [c["clause_id"] for c in result["citations"]] == ["4.2"]
    assert result["source"].startswith("claude:")


def test_claude_path_refuses_when_model_says_not_covered(monkeypatch):
    from types import SimpleNamespace
    import anthropic

    answer = lease.LeaseAnswer(answer="unclear", cited_clause_ids=["4.2"], grounded=False)

    class FakeClient:
        class messages:
            @staticmethod
            def parse(**kwargs):
                return SimpleNamespace(parsed_output=answer)

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(anthropic, "Anthropic", lambda *a, **k: FakeClient())

    result = lease.ask("Who pays for a clogged drain?")
    assert result["grounded"] is False
    assert result["citations"] == []
    assert result["answer"] == lease.NOT_COVERED
