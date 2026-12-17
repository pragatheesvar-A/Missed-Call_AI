"""A local stand-in for Anthropic's Messages API: test the whole assistant pipeline with no real key.

    python -m scripts.fake_anthropic_api --port 8098

Then start the API pointing at it (environment only; nothing is written to a file):

    ANTHROPIC_API_KEY=fake-local-key  ANTHROPIC_BASE_URL=http://127.0.0.1:8098  uvicorn app.main:app --port 8012

This is NOT Claude. It reads the conversation with simple keyword rules and answers in the JSON shape
the engine expects, so it proves the wiring (key -> client -> engine -> database -> dashboard) but says
nothing about the quality of real replies. It only accepts keys that start with "fake-", so a real key
can never be sent here by mistake, and a wrong key returns the same 401 Anthropic would.
"""

import argparse
import itertools
import json
import re
from datetime import date, timedelta
from typing import Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

app = FastAPI(title="Fake Anthropic API (not Claude)")
_ids = itertools.count(1)


def _user_text(body: dict[str, Any]) -> str:
    parts: list[str] = []
    for m in body.get("messages", []):
        if m.get("role") != "user":
            continue
        content = m.get("content")
        if isinstance(content, str):
            parts.append(content)
        elif isinstance(content, list):
            parts.extend(b.get("text", "") for b in content if isinstance(b, dict))
    return "\n".join(parts)


_PLACE_AFTER = re.compile(r"(?:in|at|near)\s+([A-Z][A-Za-z]{2,25}(?:[ ][A-Z][A-Za-z]{2,25})?)")
_PLACE_ONLY = re.compile(r"[A-Z][A-Za-z]{2,25}(?:,\s*[A-Z][A-Za-z ]{2,25})?\.?")


def _location(text: str) -> str | None:
    """A place named in a message ("...in Ganapathy" or just "Peelamedu, Coimbatore."), per message."""
    found = None
    for raw in text.splitlines():
        line = raw.strip()
        if m := _PLACE_AFTER.search(line):
            found = m.group(1)
        elif _PLACE_ONLY.fullmatch(line):
            found = line.rstrip(".")
    return found


def _decide(text: str) -> dict[str, Any]:
    low = text.lower()
    name = None
    if m := re.search(
        r"(?:my name is|this is)\s+([A-Za-z]{2,20}(?:\s[A-Z][a-z]{1,20})?)", text, re.IGNORECASE
    ):
        name = " ".join(w.capitalize() for w in m.group(1).split())
    service = None
    if re.search(r"\b(ac|a/c|air ?con|cooling)\b", low):
        service = "AC repair"
    elif re.search(r"\b(tap|leak|pipe|plumb|drain)\w*", low):
        service = "Plumbing"
    elif re.search(r"\b(fan|wiring|switch|power|electric)\w*", low):
        service = "Electrical"
    location = _location(text)
    when = None
    if m := re.search(r"(tomorrow[^.!?\n]*|today[^.!?\n]*|\d{1,2}\s?(?:am|pm)[^.!?\n]*)", low):
        when = m.group(1).strip()[:60]

    if not name:
        reply = "Thanks for getting back to us. May I have your name, please?"
    elif not service:
        reply = f"Thanks {name}. What do you need help with?"
    elif not location:
        reply = f"Sorry to hear that, {name}. Which area are you in?"
    elif not when:
        reply = f"Thanks {name}. What day and time would suit you?"
    else:
        reply = f"Thank you {name}. I have noted {service} in {location} for {when}. The team will confirm the details."
    preferred_date = None
    if when and "tomorrow" in when:
        preferred_date = (date.today() + timedelta(days=1)).isoformat()
    return {
        "reply": reply,
        "lead": {
            "customer_name": name,
            "service_requested": service,
            "location": location,
            "preferred_date": preferred_date,
            "preferred_time": when,
            "urgency": "normal",
            "lead_status": "engaged",
            "customer_intent": "book_visit" if (service or when) else "unclear",
            "needs_human": False,
            "handoff_reason": None,
        },
    }


@app.post("/v1/messages")
async def messages(request: Request) -> JSONResponse:
    key = request.headers.get("x-api-key", "")
    if not key.startswith("fake-"):
        return JSONResponse(
            {
                "type": "error",
                "error": {"type": "authentication_error", "message": "invalid x-api-key"},
            },
            status_code=401,
            headers={"request-id": "req_fake_auth"},
        )
    body = await request.json()
    text = _user_text(body)
    data = _decide(text)
    n = next(_ids)
    return JSONResponse(
        {
            "id": f"msg_fake_{n}",
            "type": "message",
            "role": "assistant",
            "model": body.get("model", "fake-model"),
            "content": [{"type": "text", "text": json.dumps(data)}],
            "stop_reason": "end_turn",
            "stop_sequence": None,
            "usage": {"input_tokens": max(1, len(text) // 4), "output_tokens": 60},
        },
        headers={"request-id": f"req_fake_{n}"},
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--port", type=int, default=8098)
    uvicorn.run(app, host="127.0.0.1", port=parser.parse_args().port, log_level="warning")
