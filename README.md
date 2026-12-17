# FixFlow: AI Maintenance Triage for Property Managers

FixFlow reads messy maintenance messages from tenants and turns them into structured tickets.
Each ticket has the unit, the building, every separate issue, a category, and an urgency
rating with a reason. Emergencies like gas leaks get flagged right away.

## The problem

A small property manager (140 units, 12 buildings, 3 staff) gets about 60 maintenance messages
a day by email, text and web form. Staff spend about 4 minutes reading and sorting each one, and
urgent problems sometimes sit unread overnight. One slow leak that nobody noticed caused a
$6,000 ceiling repair.

Example input:

> hey the thing under the sink is dripping again and theres a weird smell, also my bedroom
> window wont lock. unit 4B on Elm st. im home after 5

Example output:

```json
{
  "unit": "4B",
  "building": "Elm Street",
  "issues": [
    {"description": "Dripping pipe under the sink with an odd smell", "category": "plumbing",
     "urgency": "medium", "urgency_reason": "Slow drip, not an active flood"},
    {"description": "Bedroom window will not lock", "category": "locks",
     "urgency": "high", "urgency_reason": "Security issue that should be fixed within 24 hours"}
  ],
  "tenant_availability": "after 5pm",
  "other_questions": []
}
```

## How it works

- **`extract.py`** sends a message to Claude with a triage policy (categories, urgency rules,
  known building names). It uses structured outputs with a Pydantic schema, so every response
  is valid JSON in the exact shape the app expects.
- **`test_messages.json`** holds 20 hand-labeled test messages written to be tricky: typos,
  several issues in one message, missing unit numbers, angry tenants with minor problems, and
  an emergency hidden inside a casual question.
- **`evaluate.py`** runs every test message, compares the result with the labels, and reports
  accuracy. Every run is saved to `results/` so improvements can be tracked over time.

## Evaluation

The most important number is **emergency recall**: missing a gas leak costs far more than a
false alarm, so the system is tuned to catch every emergency, even if that means a few extra
alerts.

| Version | Model | Fully correct | Emergencies caught | False alarms |
|---------|-------|---------------|--------------------|--------------|
| v1      | _fill in after your first run_ | | | |

## Setup

```bash
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
export ANTHROPIC_API_KEY=your-key  # Windows: set ANTHROPIC_API_KEY=your-key
```

Try one message:

```bash
python extract.py "no hot water since this morning, unit 2C maple court"
```

Run the full evaluation:

```bash
python evaluate.py
python evaluate.py --model claude-haiku-5-5   # compare a cheaper, faster model
```

## Roadmap

- [x] Structured extraction and urgency classification
- [x] Labeled test set and evaluation script
- [ ] FastAPI backend and database
- [ ] Staff dashboard with approve/edit flow
- [ ] Lease Q&A with citations (RAG)
- [ ] Drafted replies to tenants
- [ ] Deployment
