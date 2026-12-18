"""Fake LLM: an LLMPort that answers from files, for the browser tests (`make e2e`).

It never reaches a provider. Settings refuses to select it on Fly.

It finds out which prompt is calling by matching the instructions against prompts/*.md, so
editing a prompt doesn't break it. Replies live in `settings.llm_fake_replies_dir`:

- `<slug>.md`: the reply to every call of that prompt.
- `<slug>/opening.md`, `<slug>/1.md`, `<slug>/2.md`…: one reply per turn. `opening` answers the
  hidden "start" trigger, and a number is how many user messages the call carries.

A reply may start with frontmatter: `delay_ms` waits before the first text arrives.

Anything unexpected raises: an unknown prompt, instructions matching two prompts, or a turn with
no reply. An empty or guessed reply would let a broken flow pass.
"""

import re
from collections.abc import Iterable
from pathlib import Path
from time import perf_counter, sleep
from typing import NamedTuple

from app.application.ports import LLMResult, StreamEvent
from app.domain.prompt_template import TAG_PATTERN
from app.infra.prompt_seeder import parse_frontmatter
from app.settings import Settings

# What ConversationService.create_and_stream_init sends to make the Tutor open.
_OPENING_TRIGGER = "start"
_DELTA_CHARS = 20


class FakeLLMError(RuntimeError):
    """The fake LLM has no single, certain reply for a call."""


class _Reply(NamedTuple):
    text: str
    delay_ms: int


class FakeLLMAdapter:
    """LLMPort that replies from files; see the module docstring for the layout."""

    def __init__(self, settings: Settings) -> None:
        self._default_model = settings.default_model
        self._prompts = _load_prompt_patterns(Path(settings.prompts_dir))
        self._replies = _load_replies(Path(settings.llm_fake_replies_dir))

    def complete(
        self, instructions: str, messages: list[dict[str, str]], model: str | None = None
    ) -> LLMResult:
        start = perf_counter()
        reply = self._reply_for(instructions, messages)
        sleep(reply.delay_ms / 1000)
        elapsed_ms = _ms_since(start)
        return LLMResult(
            text=reply.text,
            model=model or self._default_model,
            ttfb_ms=elapsed_ms,
            total_ms=elapsed_ms,
            input_tokens=_tokens(instructions, *(m["content"] for m in messages)),
            output_tokens=_tokens(reply.text),
        )

    def stream(
        self, instructions: str, messages: list[dict[str, str]], model: str | None = None
    ) -> Iterable[StreamEvent]:
        result = self.complete(instructions, messages, model)
        text = result["text"]
        for i in range(0, len(text), _DELTA_CHARS):
            yield StreamEvent(type="delta", delta=text[i : i + _DELTA_CHARS])
        yield StreamEvent(type="final", **result)

    def _reply_for(self, instructions: str, messages: list[dict[str, str]]) -> _Reply:
        slug = self._slug_for(instructions)
        turn = _turn(messages)
        reply = self._replies.get(slug) or self._replies.get(f"{slug}/{turn}")
        if reply is None:
            raise FakeLLMError(f"Fake LLM has no reply for prompt '{slug}', turn '{turn}'")
        return reply

    def _slug_for(self, instructions: str) -> str:
        slugs = [slug for slug, pattern in self._prompts.items() if pattern.fullmatch(instructions)]
        if not slugs:
            raise FakeLLMError(
                f"Fake LLM: instructions match no prompt file. They start: {instructions[:80]!r}"
            )
        if len(slugs) > 1:
            raise FakeLLMError(f"Fake LLM: instructions match several prompts: {', '.join(slugs)}")
        return slugs[0]


def _load_prompt_patterns(directory: Path) -> dict[str, re.Pattern[str]]:
    """Map each prompt slug to a pattern of its body, where a {{tag}} matches any text."""
    patterns = {}
    for path in sorted(directory.glob("*.md")):
        parsed = parse_frontmatter(path.read_text(encoding="utf-8"))
        if parsed is None:
            continue  # the seeder skips it too, so it's never sent to an LLM
        literals = TAG_PATTERN.split(parsed[1])[::2]  # odd items are the captured tag names
        patterns[path.stem] = re.compile(".*".join(map(re.escape, literals)), re.DOTALL)
    return patterns


def _load_replies(directory: Path) -> dict[str, _Reply]:
    """Map "<slug>" or "<slug>/<turn>" to its reply. Raises if there are none, or one is empty."""
    replies = {}
    for path in sorted(directory.rglob("*.md")):
        content = path.read_text(encoding="utf-8")
        meta, text = parse_frontmatter(content) or ({}, content.strip())
        if not text:
            raise FakeLLMError(f"Fake LLM reply is empty: {path}")
        key = path.relative_to(directory).with_suffix("").as_posix()
        replies[key] = _Reply(text, int(meta.get("delay_ms", 0)))
    if not replies:
        raise FakeLLMError(f"Fake LLM found no replies in {directory}")
    return replies


def _turn(messages: list[dict[str, str]]) -> str:
    """Name the turn. Only user messages count: history trimming can drop the Tutor's opening."""
    user_messages = [m["content"] for m in messages if m["role"] == "user"]
    if user_messages == [_OPENING_TRIGGER]:
        return "opening"
    return str(len(user_messages))


def _tokens(*texts: str) -> int:
    """Roughly 4 characters a token, never zero."""
    return max(1, sum(map(len, texts)) // 4)


def _ms_since(start: float) -> int:
    return round((perf_counter() - start) * 1000)
