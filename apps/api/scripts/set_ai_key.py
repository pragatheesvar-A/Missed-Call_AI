"""Put your Anthropic key into apps/api/.env safely.

    python -m scripts.set_ai_key

Asks for the key with hidden input (nothing is echoed, nothing goes in your shell history), checks it
for the usual copy/paste mistakes, and writes it to the ANTHROPIC_API_KEY line of apps/api/.env
(which git ignores). Every other line in the file is left exactly as it is. Then run:

    python -m scripts.check_ai --live
"""

import getpass
import re
import sys
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
_LINE = re.compile(r"^\s*ANTHROPIC_API_KEY\s*=.*$")


def clean(raw: str) -> str:
    """Strip whitespace and a pair of surrounding quotes (a very common paste artefact)."""
    key = raw.strip()
    if len(key) >= 2 and key[0] == key[-1] and key[0] in "\"'":
        key = key[1:-1].strip()
    return key


def problem_with(key: str) -> str | None:
    if not key:
        return "Nothing was entered."
    if re.search(r"\s", key):
        return "The key contains a space or line break. Copy it again."
    if not key.startswith("sk-ant-"):
        return "That does not look like an Anthropic key (they start with sk-ant-)."
    if len(key) < 30:
        return "That is too short to be a complete key."
    return None


def write_key(path: Path, key: str) -> None:
    """Set ANTHROPIC_API_KEY in ``path``, replacing the existing line or adding one. Nothing else changes."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    new_line = f"ANTHROPIC_API_KEY={key}"
    for i, line in enumerate(lines):
        if _LINE.match(line):
            lines[i] = new_line
            break
    else:
        lines.append(new_line)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    print(f"This will set ANTHROPIC_API_KEY in {ENV_FILE}")
    try:
        key = clean(getpass.getpass("Paste your key (typing is hidden), then press Enter: "))
    except (EOFError, KeyboardInterrupt):
        print("\nCancelled. Nothing was changed.")
        return 1
    if (why := problem_with(key)) is not None:
        print(f"Not saved. {why}")
        return 1
    write_key(ENV_FILE, key)
    print(f"Saved ({len(key)} characters). Next:")
    print("  1) python -m scripts.check_ai --live")
    print("  2) restart the API (Ctrl+C, then start uvicorn again): it reads .env only at start-up")
    return 0


if __name__ == "__main__":
    sys.exit(main())
