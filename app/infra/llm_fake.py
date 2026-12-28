"""Fake LLM: an LLMPort that answers from files, for the browser tests (`make e2e`).

It never reaches a provider. Settings refuses to select it on Fly.

It finds out which prompt is calling by matching the instructions against prompts/*.md, so
editing a prompt doesn't break it. Replies live in `settings.llm_fake_replies_dir`:

- `<slug>.md`: the reply to every call of that prompt.
- `<slug>/opening.md`, `<slug>/1.md`, `<slug>/2.md`…: one reply per turn. `opening` answers the
  hidden "start" trigger, and a number is how many user messages the call carries.

A reply may start with frontmatter: `delay_ms` waits before the first text arrives, and
`delta_delay_ms` waits between the streamed pieces (both default to 0), so a test can press Stop
halfway through a reply.

A `{{tag}}` in a reply is replaced with the text the instructions carry for that tag (its first
occurrence), so a reply can quote the learner's progress file. A reply without tags is sent
exactly as written.

Anything unexpected raises: an unknown prompt, instructions matching two prompts, a turn with
no reply, or a reply quoting a tag its prompt doesn't carry. An empty or guessed reply would let
a broken flow pass.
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
    delta_delay_ms: int


class _Prompt(NamedTuple):
    pattern: re.Pattern[str]
    groups: dict[str, str]  # tag name -> the regex group that captures its first occurrence


class FakeLLMAdapter:
    """LLMPort that replies from files; see the module docstring for the layout."""

    def __init__(self, settings: Settings) -> None:
        self._default_model = settings.default_model
        self._prompts = _load_prompt_patterns(Path(settings.prompts_dir))
        self._replies = _load_replies(Path(settings.llm_fake_replies_dir))

    def complete(
        self, instructions: str, messages: list[dict[str, str]], model: str | None = None
    ) -> LLMResult:
        return self._complete(instructions, messages, model)[0]

    def stream(
        self, instructions: str, messages: list[dict[str, str]], model: str | None = None
    ) -> Iterable[StreamEvent]:
        result, reply = self._complete(instructions, messages, model)
        text = result["text"]
        for i in range(0, len(text), _DELTA_CHARS):
            if i and reply.delta_delay_ms:
                sleep(reply.delta_delay_ms / 1000)
            yield StreamEvent(type="delta", delta=text[i : i + _DELTA_CHARS])
        yield StreamEvent(type="final", **result)

    def _complete(
        self, instructions: str, messages: list[dict[str, str]], model: str | None
    ) -> tuple[LLMResult, _Reply]:
        start = perf_counter()
        reply = self._reply_for(instructions, messages)
        sleep(reply.delay_ms / 1000)
        elapsed_ms = _ms_since(start)
        result = LLMResult(
            text=reply.text,
            model=model or self._default_model,
            ttfb_ms=elapsed_ms,
            total_ms=elapsed_ms,
            input_tokens=_tokens(instructions, *(m["content"] for m in messages)),
            output_tokens=_tokens(reply.text),
        )
        return result, reply

    def _reply_for(self, instructions: str, messages: list[dict[str, str]]) -> _Reply:
        slug, match = self._match(instructions)
        turn = _turn(messages)
        reply = self._replies.get(slug) or self._replies.get(f"{slug}/{turn}")
        if reply is None:
            raise FakeLLMError(f"Fake LLM has no reply for prompt '{slug}', turn '{turn}'")
        return reply._replace(text=_echo_tags(reply.text, slug, self._prompts[slug], match))

    def _match(self, instructions: str) -> tuple[str, re.Match[str]]:
        matches = {
            slug: match
            for slug, prompt in self._prompts.items()
            if (match := prompt.pattern.fullmatch(instructions))
        }
        if not matches:
            raise FakeLLMError(
                f"Fake LLM: instructions match no prompt file. They start: {instructions[:80]!r}"
            )
        if len(matches) > 1:
            raise FakeLLMError(
                f"Fake LLM: instructions match several prompts: {', '.join(matches)}"
            )
        return next(iter(matches.items()))


def _echo_tags(text: str, slug: str, prompt: _Prompt, match: re.Match[str]) -> str:
    """Replace each {{tag}} in a reply with what the instructions carry for that tag."""

    def _replace(tag: re.Match[str]) -> str:
        group = prompt.groups.get(tag.group(1))
        if group is None:
            raise FakeLLMError(
                f"Fake LLM reply quotes {tag.group(0)}, which '{slug}' doesn't carry"
            )
        return match.group(group)

    return TAG_PATTERN.sub(_replace, text)


def _load_prompt_patterns(directory: Path) -> dict[str, _Prompt]:
    """Map each prompt slug to a pattern of its body, where a {{tag}} matches any text."""
    patterns = {}
    for path in sorted(directory.glob("*.md")):
        parsed = parse_frontmatter(path.read_text(encoding="utf-8"))
        if parsed is None:
            continue  # the seeder skips it too, so it's never sent to an LLM
        patterns[path.stem] = _compile(parsed[1])
    return patterns


def _compile(body: str) -> _Prompt:
    """Literal text escaped; a tag's first occurrence is a named group, later ones plain `.*`."""
    parts = TAG_PATTERN.split(body)  # odd items are the captured tag names
    groups: dict[str, str] = {}
    regex = re.escape(parts[0])
    for tag, literal in zip(parts[1::2], parts[2::2], strict=True):
        if tag in groups:
            regex += ".*"
        else:
            groups[tag] = f"tag{len(groups)}"  # tag names like "time:current" aren't group names
            regex += f"(?P<{groups[tag]}>.*)"
        regex += re.escape(literal)
    return _Prompt(re.compile(regex, re.DOTALL), groups)


def _load_replies(directory: Path) -> dict[str, _Reply]:
    """Map "<slug>" or "<slug>/<turn>" to its reply. Raises if there are none, or one is empty."""
    replies = {}
    for path in sorted(directory.rglob("*.md")):
        content = path.read_text(encoding="utf-8")
        meta, text = parse_frontmatter(content) or ({}, content.strip())
        if not text:
            raise FakeLLMError(f"Fake LLM reply is empty: {path}")
        key = path.relative_to(directory).with_suffix("").as_posix()
        replies[key] = _Reply(
            text, int(meta.get("delay_ms", 0)), int(meta.get("delta_delay_ms", 0))
        )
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
