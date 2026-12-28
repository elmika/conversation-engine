"""The fake LLM's two browser-test knobs: `{{tag}}` echo and `delta_delay_ms` (#129).

Both must leave a reply that uses neither exactly as it was, so the older specs see no change.
"""

from pathlib import Path

import pytest

from app.domain.prompt_template import render_instructions
from app.infra.llm_fake import FakeLLMAdapter, FakeLLMError
from app.infra.prompt_seeder import parse_frontmatter
from app.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
USER = [{"role": "user", "content": "hi"}]


@pytest.fixture(autouse=True)
def slept(monkeypatch) -> list[float]:
    """Record the fake's delays instead of waiting for them."""
    delays: list[float] = []
    monkeypatch.setattr("app.infra.llm_fake.sleep", delays.append)
    return delays


def write(directory: Path, files: dict[str, str]) -> Path:
    for name, content in files.items():
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return directory


def make_fake(
    tmp_path: Path, replies: dict[str, str], prompts: dict[str, str] | None = None
) -> FakeLLMAdapter:
    prompts_dir = (
        write(tmp_path / "prompts", {n: f"---\nname: Test\n---\n{b}" for n, b in prompts.items()})
        if prompts is not None
        else ROOT / "prompts"
    )
    return FakeLLMAdapter(
        Settings(
            _env_file=None,
            prompts_dir=str(prompts_dir),
            llm_fake_replies_dir=str(write(tmp_path / "replies", replies)),
        )
    )


def test_a_tag_in_a_reply_quotes_what_the_instructions_carry(tmp_path) -> None:
    fake = make_fake(
        tmp_path,
        {"teach.md": "You said: {{progress}}"},
        {"teach.md": "Teach {{course}}.\n\nProgress:\n{{progress}}\n\nBe kind."},
    )

    reply = fake.complete("Teach pandas.\n\nProgress:\nModule 2 next\n\nBe kind.", USER)

    assert reply["text"] == "You said: Module 2 next"


def test_a_repeated_tag_quotes_its_first_occurrence(tmp_path) -> None:
    fake = make_fake(
        tmp_path, {"t.md": "[{{user}}]"}, {"t.md": "Hi {{user}}. Again: {{user}}. End."}
    )

    assert fake.complete("Hi Alex. Again: Alex. End.", USER)["text"] == "[Alex]"


def test_the_real_session_opening_quotes_the_whole_progress_file(tmp_path) -> None:
    # The full-Session browser test relies on this: the opening quotes "Next, we'll move on to…".
    fake = make_fake(tmp_path, {"course-session-init.md": "Echo:\n{{progress}}"})
    body = parse_frontmatter((ROOT / "prompts" / "course-session-init.md").read_text())
    assert body is not None
    progress = "## Progress - Current state\nNext, we'll move on to Module 2.\n\n(more lines)"
    rendered = render_instructions(body[1], lambda tag: progress if tag == "progress" else tag)

    assert fake.complete(rendered, USER)["text"] == f"Echo:\n{progress}"


def test_a_tag_the_prompt_does_not_carry_raises_and_names_it(tmp_path) -> None:
    fake = make_fake(tmp_path, {"t.md": "{{progress}}"}, {"t.md": "Teach {{course}}."})

    with pytest.raises(FakeLLMError, match=r"\{\{progress\}\}.*'t'"):
        fake.complete("Teach pandas.", USER)


def test_a_reply_without_tags_is_sent_byte_for_byte(tmp_path) -> None:
    reply = "Line one — with *markdown*, {braces} and $pecial chars.\n\n  indented\ttab"
    fake = make_fake(tmp_path, {"t.md": reply}, {"t.md": "Teach {{course}}."})

    *deltas, final = fake.stream("Teach pandas.", USER)

    assert final["text"] == reply
    assert "".join(event["delta"] for event in deltas) == reply


def test_delta_delay_ms_waits_between_pieces_only(tmp_path, slept) -> None:
    text = "x" * 50  # three pieces of 20, 20 and 10 characters
    fake = make_fake(
        tmp_path, {"t.md": f"---\ndelta_delay_ms: 250\n---\n{text}"}, {"t.md": "Teach."}
    )

    events = list(fake.stream("Teach.", USER))

    assert [e["type"] for e in events] == ["delta", "delta", "delta", "final"]
    assert slept == [0.0, 0.25, 0.25]  # delay_ms (0) first, then one wait between each piece
    assert "".join(e["delta"] for e in events[:-1]) == text


def test_delta_delay_ms_defaults_to_no_wait(tmp_path, slept) -> None:
    fake = make_fake(tmp_path, {"t.md": "y" * 50}, {"t.md": "Teach."})

    list(fake.stream("Teach.", USER))

    assert slept == [0.0]  # only the delay_ms sleep, as before
