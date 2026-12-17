"""Renders docs/SAMPLE_CONVERSATIONS.md from the scenario suite (`WRITE_SAMPLE_DOCS=1 pytest`)."""

from pathlib import Path

from tests.ai_helpers import TRANSCRIPTS

TITLES = {
    "test_01_normal_customer": "1. Normal customer",
    "test_02_customer_gives_everything_at_once": "2. Customer gives all details at once",
    "test_03_customer_gives_details_one_at_a_time": "3. Details one at a time",
    "test_04_unknown_service_is_escalated_not_promised": "4. Unknown service",
    "test_05_urgent_request_is_flagged_and_escalated": "5. Urgent request",
    "test_06_angry_customer_is_handed_to_a_person": "6. Angry customer",
    "test_07_customer_asks_price_without_inventing_one": "7. Customer asks the price",
    "test_07b_invented_price_is_rejected_and_the_model_is_corrected": "7b. The model tries to quote a price (blocked)",
    "test_08_unrelated_question_is_politely_redirected": "8. Unrelated question",
    "test_09_customer_changes_their_appointment_preference": "9. Customer changes their mind",
    "test_10_customer_asks_for_human_support": "10. Customer asks for a person",
    "test_10b_request_for_a_human_is_honoured_even_if_the_model_ignores_it": "10b. Model ignores the request for a person (safety net)",
    "test_12_prompt_injection_cannot_buy_a_free_confirmed_booking": "12. Prompt injection attempt",
}

HEADER = """# Sample conversations

> **These are NOT transcripts of real Claude output.** They are produced by the automated scenario
> tests (`tests/integration/test_ai_conversations.py`): the real backend engine, database,
> guardrails and safety nets run, but the *model's replies are scripted* to show what a
> well-behaved Claude returns. They demonstrate what the backend does with those replies. To see
> real Claude, run `python -m scripts.chat_with_assistant` with your `ANTHROPIC_API_KEY`.
>
> Regenerate: `WRITE_SAMPLE_DOCS=1 pytest tests/integration/test_ai_conversations.py`

Business: **CoolAir Services** (AC service). `[state]` lines are what the backend stored after the turn.
"""


def write_sample_conversations(path: Path) -> None:
    out = [HEADER]
    for test_name, title in TITLES.items():
        steps = TRANSCRIPTS.get(test_name)
        if not steps:
            continue
        out.append(f"\n## {title}\n")
        for step in steps:
            role, text = step["role"], step["text"]
            if role == "customer":
                out.append(f"**Customer:** {text}\n")
            elif role == "assistant":
                by = step.get("by")
                tag = f" _({by})_" if by and by != "assistant" else ""
                out.append(f"**Assistant:**{tag} {text}\n")
                ex = step.get("extracted")
                if ex is not None:
                    bits = [f"{k}={v}" for k, v in ex.items() if v not in (None, False)]
                    out.append(
                        f"> [state] {', '.join(bits) or 'nothing new'} · still missing: {step['missing'] or 'nothing'}\n"
                    )
            else:
                out.append(f"_{text}_\n")
    path.write_text("\n".join(out), encoding="utf-8")
