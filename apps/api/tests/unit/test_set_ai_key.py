import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from scripts.set_ai_key import clean, problem_with, write_key


@pytest.fixture
def tmp_path() -> Iterator[Path]:
    """A private temp folder (pytest's shared one is not writable in some locked-down environments)."""
    with tempfile.TemporaryDirectory() as d:
        yield Path(d)


KEY = "sk-ant-api03-TESTONLYnotarealkey0123456789abcdefghij"


def test_replaces_only_the_key_line_and_keeps_everything_else(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text(
        "A=1\nANTHROPIC_API_KEY=\nANTHROPIC_MODEL=claude-opus-5\nB=2\n", encoding="utf-8"
    )
    write_key(env, KEY)
    assert (
        env.read_text(encoding="utf-8")
        == f"A=1\nANTHROPIC_API_KEY={KEY}\nANTHROPIC_MODEL=claude-opus-5\nB=2\n"
    )


def test_adds_the_line_when_missing_and_creates_the_file(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    write_key(env, KEY)
    assert env.read_text(encoding="utf-8") == f"ANTHROPIC_API_KEY={KEY}\n"
    env.write_text("A=1\n", encoding="utf-8")
    write_key(env, KEY)
    assert env.read_text(encoding="utf-8") == f"A=1\nANTHROPIC_API_KEY={KEY}\n"


def test_running_twice_does_not_duplicate_the_line(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("ANTHROPIC_API_KEY=old\n", encoding="utf-8")
    write_key(env, KEY)
    write_key(env, KEY)
    assert env.read_text(encoding="utf-8").count("ANTHROPIC_API_KEY") == 1


@pytest.mark.parametrize("raw", [f'"{KEY}"', f"'{KEY}'", f"  {KEY}  \n", f"{KEY}\r\n"])
def test_paste_artefacts_are_cleaned(raw: str) -> None:
    assert clean(raw) == KEY


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("", "Nothing"),
        ("sk-ant-abc def-0123456789012345678901234", "space"),
        ("hello-world-not-a-key-0123456789012", "start with"),
        ("sk-ant-short", "short"),
    ],
)
def test_bad_input_is_refused_with_a_reason(key: str, expected: str) -> None:
    assert expected in (problem_with(key) or "")


def test_a_good_key_is_accepted() -> None:
    assert problem_with(KEY) is None
