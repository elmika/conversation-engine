"""Every learner route that starts a conversation has both gates: a Consent and an available Tutor.

It reads the app's routes, so a new route that forgets a gate fails here without its own test.
What each gate answers is tested in test_consent.py and test_onboarding_api.py.
"""

from fastapi.routing import iter_route_contexts

from app.api.dependencies import require_available_tutor, require_consent
from app.main import app

CONVERSATIONS = "/u/{user_id}/conversations"
GATES = {require_consent, require_available_tutor}


def _calls(dependant) -> set:
    """Everything FastAPI runs before the route, at any depth."""
    return {dependant.call}.union(*(_calls(d) for d in dependant.dependencies))


def _missing_gates() -> dict[str, set[str]]:
    """The gates missing from each route that starts a conversation, by path.

    Such a route is a POST without a conversation id in its path: the others continue one.
    The /admin/u/... mirrors start with another prefix, and have their own gate.
    """
    return {
        route.path: {gate.__name__ for gate in GATES - _calls(route.dependant)}
        for route in iter_route_contexts(app.routes)
        if "POST" in (route.methods or ())
        and (route.path == CONVERSATIONS or route.path.startswith(f"{CONVERSATIONS}/"))
        and "{conversation_id}" not in route.path
    }


def test_every_route_that_starts_a_conversation_has_both_gates():
    missing = _missing_gates()

    # The routes of today, so that the check can't pass by finding none.
    assert missing.keys() >= {
        CONVERSATIONS,
        f"{CONVERSATIONS}/stream",
        f"{CONVERSATIONS}/init-stream",
    }
    assert {path: gates for path, gates in missing.items() if gates} == {}
