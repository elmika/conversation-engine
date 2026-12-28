"""Parse the learner's session length, from their profile or an in-chat request.

Session length is captured by the setup extractor under a `## Session length`
heading as "<number> <unit>" (e.g. "15 minutes", "1 hour") or "Not specified"
(see prompts/user-profile-extraction.md). This module turns that convention into
a number of minutes. Which lengths a learner may ask for, and when time is over, are the
Session's own rules: see app/learning/domain/session.py. This module is pure: no I/O, fully
unit-testable.
"""

from __future__ import annotations

import re

DEFAULT_SESSION_MINUTES = 25  # design default when the learner didn't specify

# Broad, inclusive pre-filter: does the learner's message even mention duration?
# It deliberately over-matches (units, bare numbers, adjustment words) so we
# never miss a real change request — the model does the precise intent check.
# A message with none of these cannot be a duration change, so we skip the call.
_DURATION_HINT_RE = re.compile(
    r"\b(\d{1,3}|min|mins|minute|minutes|hour|hours|hr|hrs|"
    r"longer|shorter|more|less|extend|shorten|quick|quickly|wrap|half)\b",
    re.IGNORECASE,
)

# Capture the body of the "## Session length" section up to the next H2 / EOF.
_SECTION_RE = re.compile(
    r"^##\s+Session length\s*$(.*?)(?=^##\s|\Z)",
    re.MULTILINE | re.DOTALL | re.IGNORECASE,
)
# A number followed by a time unit; hours are normalised to minutes.
_VALUE_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(hours?|hrs?|h|minutes?|mins?|m)\b",
    re.IGNORECASE,
)


def parse_session_length_minutes(
    profile_text: str | None, default: int = DEFAULT_SESSION_MINUTES
) -> int:
    """Return the learner's session length in minutes, or `default` if absent.

    Reads only the `## Session length` section to avoid matching stray numbers
    elsewhere in the profile. "Not specified" (or anything unparseable) → default.
    """
    if not profile_text:
        return default
    section = _SECTION_RE.search(profile_text)
    if not section:
        return default
    match = _VALUE_RE.search(section.group(1))
    if not match:
        return default
    value = float(match.group(1))
    minutes = value * 60 if match.group(2).lower().startswith("h") else value
    minutes = int(round(minutes))
    return minutes if minutes > 0 else default


def mentions_duration(text: str | None) -> bool:
    """Cheap pre-filter: True if the message could plausibly be about duration.

    Over-matches on purpose (see _DURATION_HINT_RE). A False here means the model
    extraction can be safely skipped — there is nothing duration-related to read.
    """
    if not text:
        return False
    return _DURATION_HINT_RE.search(text) is not None


def parse_extracted_minutes(raw: str | None) -> int | None:
    """Read the number of minutes in the extractor's output, or None if it holds none.

    The model returns a bare integer or "NONE". Anything that doesn't start with an
    integer, such as "NONE" or prose, yields None. Whether the Session accepts the
    number is for Session.change_length to decide.
    """
    if not raw:
        return None
    token = raw.strip().split()[0] if raw.strip() else ""
    try:
        return int(token)
    except ValueError:
        return None
