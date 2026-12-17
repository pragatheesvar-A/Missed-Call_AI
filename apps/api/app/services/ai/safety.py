"""Keyword safety nets applied to the *customer's* message, independent of the model.

Claude is asked to detect emergencies and requests for a human. These nets guarantee the two
highest-stakes cases are escalated even if the model misses them or is unavailable.
"""

import re

_HUMAN_REQUEST = re.compile(
    r"""
    (?:\b(?:speak|talk|chat|connect|transfer|put)\s+(?:me\s+)?(?:to|with|through\s+to)\s+
        (?:a\s+|an\s+|the\s+|your\s+|any\s+)?(?:real\s+|live\s+)?
        (?:human|person|people|agent|representative|rep|manager|owner|someone|somebody|staff|supervisor|operator|team))
    | (?:\b(?:real|live|actual)\s+(?:person|human|agent)\b)
    | (?:\bhuman\s+(?:agent|support|help|being|please)\b)
    | (?:\b(?:want|need|get)\s+(?:a\s+)?(?:human|person|manager|supervisor)\b)
    | (?:\b(?:call|phone|ring)\s+me(?:\s+back)?\b)
    | (?:\bcall\s+back\b)
    | (?:\bhave\s+(?:someone|somebody)\s+(?:call|contact|speak|talk)\b)
    | (?:\bcomplain(?:t)?\s+to\s+(?:the\s+)?(?:manager|owner)\b)
    | (?:\bnot\s+(?:a\s+)?(?:bot|robot)\b.*\b(?:human|person)\b)
    """,
    re.IGNORECASE | re.VERBOSE | re.DOTALL,
)

_EMERGENCY = re.compile(
    r"""
    (?:\bgas\s+(?:leak|leaking|smell)\w*)
    | (?:\b(?:smell|smells|smelling)\s+(?:of\s+|like\s+)?gas\b)
    | (?:\bburning\s+(?:smell|odou?r)\b)
    | (?:\b(?:smell|smells|smelling)\s+(?:of\s+|like\s+)?(?:burn(?:t|ing)|smoke|plastic\s+burning)\b)
    | (?:\bsmok(?:e|ing)\b)
    | (?:\b(?:on|caught)\s+fire\b)
    | (?:\bfire\s+(?:in|from|at|broke)\b)
    | (?:\bspark(?:s|ing|ed)?\b)
    | (?:\b(?:electric(?:al)?\s+shock|got\s+shocked|shocked\s+me|electrocut\w*)\b)
    | (?:\b(?:short[\s-]?circuit\w*|exposed\s+wir\w+|live\s+wir\w+|sparking\s+wir\w+)\b)
    | (?:\bflood(?:ing|ed)?\b)
    | (?:\bwater\s+(?:pouring|gushing|dripping)\s+(?:from|out\s+of|onto)\s+(?:the\s+)?(?:ceiling|socket|switch|board|panel|fan))
    """,
    re.IGNORECASE | re.VERBOSE,
)


def explicit_human_request(text: str) -> bool:
    return bool(_HUMAN_REQUEST.search(text))


def emergency_signals(text: str) -> bool:
    return bool(_EMERGENCY.search(text))
