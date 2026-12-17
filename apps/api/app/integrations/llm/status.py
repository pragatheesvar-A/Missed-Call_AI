"""Is the AI assistant usable? A configuration report that can never contain the key itself.

Used at API start-up (one clear log line) and by ``python -m scripts.check_ai``. It only looks at
the *shape* of the configuration: whether Anthropic accepts the key is what ``--live`` finds out.
"""

import logging
import re
from dataclasses import dataclass

from app.core.config import Settings

_PLACEHOLDER = re.compile(
    r"(your[-_ ]?key|paste|example|changeme|x{4,}|\.\.\.|<.*>)", re.IGNORECASE
)


@dataclass(frozen=True)
class AiStatus:
    configured: bool  # a key is present
    model: str
    problems: tuple[str, ...]  # things that will stop it working
    warnings: tuple[str, ...]  # things worth a look

    @property
    def usable(self) -> bool:
        return self.configured and not self.problems


def ai_status(settings: Settings) -> AiStatus:
    if settings.anthropic_api_key is None:
        return AiStatus(
            configured=False,
            model=settings.anthropic_model,
            problems=(
                "ANTHROPIC_API_KEY is not set, so the assistant cannot reply. "
                "Add it to apps/api/.env (or the process environment) and restart the API.",
            ),
            warnings=(),
        )
    key = settings.anthropic_api_key.get_secret_value()
    problems: list[str] = []
    warnings: list[str] = []
    if re.search(r"\s|['\"]", key):
        problems.append(
            "ANTHROPIC_API_KEY contains a space or a quote character. "
            "Put the bare key after the = sign."
        )
    if _PLACEHOLDER.search(key):
        problems.append("ANTHROPIC_API_KEY still looks like a placeholder, not a real key.")
    if not key.startswith("sk-ant-"):
        warnings.append("ANTHROPIC_API_KEY does not start with 'sk-ant-' (Anthropic keys do).")
    return AiStatus(True, settings.anthropic_model, tuple(problems), tuple(warnings))


def log_ai_status(settings: Settings, logger: logging.Logger) -> AiStatus:
    """One clear line at start-up. Says what is wrong and how to fix it; never prints the key."""
    status = ai_status(settings)
    if not status.configured:
        logger.warning("ai_assistant_disabled: %s", status.problems[0])
    elif status.problems:
        for problem in status.problems:
            logger.error("ai_assistant_misconfigured: %s", problem)
    else:
        logger.info("ai_assistant_ready: model=%s (key present, not verified)", status.model)
    for warning in status.warnings:
        logger.warning("ai_assistant_check: %s", warning)
    return status
