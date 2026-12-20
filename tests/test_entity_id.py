"""Every new entity's id is a random UUID, version 4 (ADR 0008)."""

import pytest

from app.domain.entity_id import InvalidEntityId, entity_id

V4 = "3f2b8c1e-9d4a-4c6b-8e2f-1a2b3c4d5e6f"


@pytest.mark.parametrize("value", [V4, V4.upper()])
def test_a_uuid4_comes_back_in_lowercase(value):
    assert entity_id(value) == V4


@pytest.mark.parametrize(
    "value",
    [
        "c232ab00-9414-11ec-b3c8-9f6bdeced846",  # v1: time and machine
        "2ed6657d-e927-568b-95e1-2665a8aea6a2",  # v5: derived from a name
        "017f22e2-79b0-7cc3-98c4-dc0c0c07398f",  # v7: time-ordered
        "3f2b8c1e-9d4a-4c6b-0e2f-1a2b3c4d5e6f",  # says 4, but not the RFC variant
        "00000000-0000-0000-0000-000000000000",
        V4.replace("-", ""),
        f"{{{V4}}}",
        f"urn:uuid:{V4}",
        f"{V4}\n",
        f" {V4}",
        "smoke-123",
        "",
    ],
)
def test_only_uuid4_is_accepted(value):
    with pytest.raises(InvalidEntityId):
        entity_id(value)
