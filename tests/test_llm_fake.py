"""The fake LLM used by `make e2e`: how it picks a reply, and that it refuses to guess."""

from pathlib import Path

import pytest

from app.domain.model_registry import MODELS
from app.domain.pricing import estimate_cost_usd
from app.domain.prompt_template import render_instructions
from app.infra.llm_fake import FakeLLMAdapter, FakeLLMError
from app.infra.prompt_seeder import parse_frontmatter
from app.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
PROMPTS = sorted((ROOT / "prompts").glob("*.md"))
REPLIES = ROOT / "e2e" / "replies"


@pytest.fixture(autouse=True)
def slept(monkeypatch) -> list[float]:
    """Record the fake's delays instead of waiting for them."""
    delays: list[float] = []
    monkeypatch.setattr("app.infra.llm_fake.sleep", delays.append)
    return delays


def user(*texts: str) -> list[dict[str, str]]:
    return [{"role": "user", "content": text} for text in texts]


def write(directory: Path, files: dict[str, str]) -> Path:
    for name, content in files.items():
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return directory


def make_fake(tmp_path: Path, prompts: dict[str, str], replies: dict[str, str]) -> FakeLLMAdapter:
    files = {name: f"---\nname: Test\n---\n{body}" for name, body in prompts.items()}
    return FakeLLMAdapter(
        Settings(
            _env_file=None,
            prompts_dir=str(write(tmp_path / "prompts", files)),
            llm_fake_replies_dir=str(write(tmp_path / "replies", replies)),
        )
    )


@pytest.mark.parametrize("prompt_path", PROMPTS, ids=lambda p: p.stem)
def test_recognises_every_prompt_once_its_tags_are_rendered(tmp_path, prompt_path) -> None:
    fake = FakeLLMAdapter(
        Settings(
            _env_file=None,
            prompts_dir=str(ROOT / "prompts"),
            llm_fake_replies_dir=str(
                write(tmp_path, {f"{p.stem}.md": f"reply of {p.stem}" for p in PROMPTS})
            ),
        )
    )
    parsed = parse_frontmatter(prompt_path.read_text(encoding="utf-8"))
    assert parsed is not None
    rendered = render_instructions(parsed[1], lambda tag: f"# {tag}\n\nSeveral lines\n(of *text*)")

    assert fake.complete(rendered, user("hi"))["text"] == f"reply of {prompt_path.stem}"


def test_opening_and_first_answer_get_different_replies(tmp_path) -> None:
    fake = make_fake(
        tmp_path,
        {"ask.md": "Ask things."},
        {"ask/opening.md": "Your name?", "ask/1.md": "Your job?", "ask/2.md": "Your goal?"},
    )

    assert fake.complete("Ask things.", user("start"))["text"] == "Your name?"
    assert fake.complete("Ask things.", user("Alex"))["text"] == "Your job?"
    assert fake.complete("Ask things.", user("Alex", "Engineer"))["text"] == "Your goal?"


def test_first_answer_is_recognised_with_or_without_the_tutors_opening(tmp_path) -> None:
    # Trimming drops the opening today (#72). The fake must keep working once that's fixed.
    fake = make_fake(tmp_path, {"ask.md": "Ask things."}, {"ask/1.md": "Your job?"})
    with_opening = [{"role": "assistant", "content": "Your name?"}, *user("Alex")]

    assert fake.complete("Ask things.", with_opening)["text"] == "Your job?"


def test_stream_sends_several_deltas_then_a_final_event(tmp_path) -> None:
    reply = "A reply long enough to arrive in more than one piece.\n\n1. **One** — first"
    fake = make_fake(tmp_path, {"ask.md": "Ask things."}, {"ask.md": reply})

    *deltas, final = fake.stream("Ask things.", user("hi"), model="gpt-5.4-nano")

    assert len(deltas) > 1
    assert {event["type"] for event in deltas} == {"delta"}
    assert "".join(event["delta"] for event in deltas) == reply
    assert final["type"] == "final"
    assert final["text"] == reply
    assert final["model"] == "gpt-5.4-nano"


def test_reports_a_registered_priced_model_and_non_zero_tokens(tmp_path) -> None:
    fake = make_fake(tmp_path, {"ask.md": "Ask."}, {"ask.md": "Y"})

    result = fake.complete("Ask.", user("hi"))

    assert result["model"] in MODELS
    cost = estimate_cost_usd(result["model"], result["input_tokens"], result["output_tokens"])
    assert cost is not None and cost > 0
    assert result["input_tokens"] > 0
    assert result["output_tokens"] > 0


def test_delay_ms_waits_before_the_reply_and_stays_out_of_the_text(tmp_path, slept) -> None:
    fake = make_fake(
        tmp_path, {"ask.md": "Ask things."}, {"ask.md": "---\ndelay_ms: 3000\n---\nAt last."}
    )

    first = next(iter(fake.stream("Ask things.", user("hi"))))

    assert slept == [3.0]
    assert first["delta"] == "At last."


def test_unknown_instructions_raise(tmp_path) -> None:
    fake = make_fake(tmp_path, {"ask.md": "Ask things."}, {"ask.md": "ok"})

    with pytest.raises(FakeLLMError, match="match no prompt file.*Ask things. And more"):
        fake.complete("Ask things. And more.", user("hi"))


def test_a_turn_without_a_reply_raises_and_names_the_prompt_and_turn(tmp_path) -> None:
    fake = make_fake(tmp_path, {"ask.md": "Ask things."}, {"ask/1.md": "Your job?"})

    with pytest.raises(FakeLLMError, match="'ask', turn '2'"):
        list(fake.stream("Ask things.", user("Alex", "Engineer")))


def test_instructions_matching_two_prompts_raise_and_name_both(tmp_path) -> None:
    fake = make_fake(
        tmp_path,
        {"first.md": "Teach {{course}}", "second.md": "Teach {{course}} to {{user}}"},
        {"first.md": "one", "second.md": "two"},
    )

    with pytest.raises(FakeLLMError, match="first, second"):
        fake.complete("Teach pandas to Alex", user("hi"))


def test_will_not_start_without_replies(tmp_path) -> None:
    with pytest.raises(FakeLLMError, match="no replies"):
        make_fake(tmp_path, {"ask.md": "Ask things."}, {})


def test_will_not_start_with_an_empty_reply(tmp_path) -> None:
    with pytest.raises(FakeLLMError, match="empty.*ask.md"):
        make_fake(tmp_path, {"ask.md": "Ask things."}, {"ask.md": "\n"})


def test_every_real_reply_belongs_to_a_prompt() -> None:
    slugs = {
        path.relative_to(REPLIES).parts[0].removesuffix(".md") for path in REPLIES.rglob("*.md")
    }

    assert slugs - {path.stem for path in PROMPTS} == set()
