"""FixFlow: turn a messy tenant maintenance message into a structured ticket."""

import sys
from typing import List, Literal, Optional

import anthropic
from pydantic import BaseModel, Field

DEFAULT_MODEL = "claude-opus-5-5"

Category = Literal[
    "plumbing", "electrical", "gas", "heating", "locks",
    "appliance", "pest", "safety", "other",
]
Urgency = Literal["emergency", "high", "medium", "low"]


class Issue(BaseModel):
    description: str = Field(description="Short, plain-English summary of the problem")
    category: Category
    urgency: Urgency
    urgency_reason: str = Field(description="One sentence explaining the urgency rating")


class Ticket(BaseModel):
    unit: Optional[str] = Field(description="Unit number such as '4B', or null if not stated")
    building: Optional[str] = Field(description="One of the known building names, or null")
    issues: List[Issue]
    tenant_availability: Optional[str] = Field(description="When the tenant is home, or null")
    other_questions: List[str] = Field(
        description="Non-maintenance questions in the message (rent, parking, etc.)"
    )


SYSTEM_PROMPT = """You triage maintenance requests for a small property management company.

Known buildings (always use these exact names; tenants often abbreviate or misspell them):
- Elm Street
- Oak Avenue
- Maple Court
- Riverside Apartments

Your job:
1. Find the unit number and building. If either is not stated, return null. Never guess.
2. Split the message into separate maintenance issues. One message can have several.
   Questions that are not about repairs (rent, parking, permits) are NOT issues:
   put them in other_questions instead.
3. Give each issue a category and an urgency.

Categories:
- plumbing: leaks, clogs, toilets, drains, hot water / water heater
- electrical: outlets, lights, fans, wiring, breakers
- gas: gas smell or gas appliances leaking
- heating: furnace, radiators, boilers, heaters
- locks: door and window locks, keys
- appliance: fridge, stove, dishwasher, washer, dryer
- pest: insects, rodents
- safety: smoke alarms, carbon monoxide alarms, fire hazards not covered above
- other: anything else (doors, cabinets, paint, walls)

Urgency policy:
- emergency: risk to life or major property damage. Gas smell, flooding or water coming
  through a ceiling, no heat in cold weather, sparking or burning electrical, carbon monoxide
  alarm going off, a front/exterior door that will not lock.
- high: needs a fix within 24 hours. Active leaks, no hot water, broken fridge, the only
  toilet not working, a window lock that does not work, a missing smoke detector.
- medium: needs a fix within a week. Slow drips, noisy but working equipment, pests,
  appliances that partly work, flickering lights.
- low: cosmetic or minor. Peeling paint, squeaky doors, loose cabinet doors.

Judge urgency by the facts, not the tenant's tone. An angry message about a squeaky door is
still low. A casual message that mentions a carbon monoxide alarm is still an emergency."""

client = anthropic.Anthropic()


def extract(message: str, model: str = DEFAULT_MODEL) -> Ticket:
    """Send one tenant message to Claude and get back a validated Ticket."""
    response = client.messages.parse(
        model=model,
        max_tokens=4000,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": message}],
        output_format=Ticket,
    )
    if response.stop_reason == "refusal" or response.parsed_output is None:
        raise RuntimeError(f"No ticket returned (stop_reason={response.stop_reason})")
    return response.parsed_output


if __name__ == "__main__":
    text = " ".join(sys.argv[1:]) or (
        "hey the thing under the sink is dripping again and theres a weird smell, "
        "also my bedroom window wont lock. unit 4B on Elm st. im home after 5"
    )
    print(f"Message: {text}\n")
    print(extract(text).model_dump_json(indent=2))
