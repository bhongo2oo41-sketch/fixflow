"""Turn a tenant message into ticket data.

Two implementations share one output shape:

- claude_triage(): calls Claude via extract.py. Used when ANTHROPIC_API_KEY is set.
- keyword_triage(): a rule-based fallback that needs no API key. It is much less
  accurate, and every ticket it creates is labelled source="keyword-fallback" so
  staff and the UI can tell it apart from AI output.

run() picks one automatically. evaluate.py can score keyword_triage() as a baseline.
"""

import os
import re

BUILDINGS = {
    "Elm Street": ["elm"],
    "Oak Avenue": ["oak"],
    "Maple Court": ["maple"],
    "Riverside Apartments": ["riverside"],
}

UNIT_RE = re.compile(r"\b(\d{1,2}[A-Za-z])\b")

# Ordered so the most serious rule for each category wins.
# (regex, category, urgency, description)
RULES = [
    (r"\bsmell\w*\b.*\bgas\b|\bgas\s+(smell|leak)", "gas", "emergency", "Possible gas leak"),
    (r"carbon monoxide", "safety", "emergency", "Carbon monoxide alarm sounding"),
    (r"pouring|flood", "plumbing", "emergency", "Flooding or water pouring in"),
    (r"\bno heat\b", "heating", "emergency", "No heat"),
    (r"spark|burning smell", "electrical", "emergency", "Electrical sparking or burning smell"),
    (r"\b(front|exterior)\b.*\block", "locks", "emergency", "Exterior door will not lock"),
    (r"\bleak", "plumbing", "high", "Active leak"),
    (r"hot water", "plumbing", "high", "No hot water"),
    (r"clog|won'?t flush|wont flush", "plumbing", "high", "Toilet clogged or not flushing"),
    (r"\block", "locks", "high", "Lock not working"),
    (r"smoke (detector|alarm)", "safety", "high", "Smoke alarm missing or faulty"),
    (r"drip", "plumbing", "medium", "Dripping plumbing"),
    (r"fridge|refrigerator|dishwasher|stove|oven|washer|dryer", "appliance", "medium", "Appliance problem"),
    (r"cockroach|roach|\bmice\b|\bmouse\b|\brats?\b|pest|droppings", "pest", "medium", "Pest problem"),
    (r"outlet|flicker|light", "electrical", "medium", "Electrical problem"),
    (r"paint|peeling|squeak|cabinet|closet door", "other", "low", "Cosmetic or minor repair"),
]

UNCLASSIFIED = (
    "other",
    "medium",
    "Keyword fallback could not classify this message. Review the original text.",
)


def keyword_triage(message: str) -> dict:
    text = message.lower()

    unit = None
    match = UNIT_RE.search(message)
    if match:
        unit = match.group(1).upper()

    building = None
    for name, aliases in BUILDINGS.items():
        if any(re.search(rf"\b{alias}\b", text) for alias in aliases):
            building = name
            break

    issues, seen_categories = [], set()
    for pattern, category, urgency, description in RULES:
        if category in seen_categories:
            continue
        if re.search(pattern, text):
            seen_categories.add(category)
            issues.append({
                "description": description,
                "category": category,
                "urgency": urgency,
                "urgency_reason": "Matched keyword rule",
            })

    if not issues:
        category, urgency, reason = UNCLASSIFIED
        issues.append({
            "description": "Unclassified message",
            "category": category,
            "urgency": urgency,
            "urgency_reason": reason,
        })

    return {
        "unit": unit,
        "building": building,
        "tenant_availability": None,
        "issues": issues,
        "source": "keyword-fallback",
    }


def claude_triage(message: str) -> dict:
    import extract  # imported lazily so the app runs without the SDK key

    ticket = extract.extract(message)
    data = ticket.model_dump()
    data["source"] = f"claude:{extract.DEFAULT_MODEL}"
    return data


def run(message: str) -> dict:
    if os.environ.get("ANTHROPIC_API_KEY"):
        return claude_triage(message)
    return keyword_triage(message)
