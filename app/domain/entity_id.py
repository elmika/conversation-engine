"""The id rule every entity shares: the client makes it, as a random UUID version 4 (ADR 0008).

It sits in Chat, the lowest layer, so Identity and Learning can both use it. Only creating an entity
checks its id. Reads don't: older records hold ids from before this rule.
"""

from __future__ import annotations

from uuid import RFC_4122, UUID


class InvalidEntityId(ValueError):
    """The id for a new entity isn't a UUID version 4."""


class IdTaken(Exception):
    """The id for a new entity belongs to someone else. Never says whose, or what it is."""


def entity_id(value: str) -> str:
    """Return a new entity's id in its one stored form, lowercase, or raise InvalidEntityId."""
    try:
        parsed = UUID(value)
    except ValueError as e:
        raise InvalidEntityId("An id must be a UUID version 4") from e
    # UUID() also accepts braces, a urn: prefix and missing dashes: only the plain form is an id.
    is_plain = str(parsed) == value.lower()
    if not is_plain or parsed.variant != RFC_4122 or parsed.version != 4:
        raise InvalidEntityId("An id must be a UUID version 4")
    return str(parsed)


def stored_id(value: str) -> str:
    """The form an existing entity's id is stored in. An id from before the rule stays as it is."""
    try:
        return entity_id(value)
    except InvalidEntityId:
        return value
