"""API tests. They use the keyword fallback, so no API key or network is needed."""

import os
import tempfile

# Point the app at a throwaway database before it is imported.
os.environ["FIXFLOW_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ.pop("ANTHROPIC_API_KEY", None)

from fastapi.testclient import TestClient  # noqa: E402

from app import triage  # noqa: E402
from app.main import app  # noqa: E402

client = TestClient(app)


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


def test_pages_load():
    assert client.get("/").status_code == 200
    assert client.get("/submit").status_code == 200
