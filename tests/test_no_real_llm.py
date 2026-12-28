"""Guard: under test, every model the app can route to is served by FakeLLM.

The suite must never reach a real LLM (no credentials, no network, no cost),
including under mutation testing, where a mutant can send a call down any
provider's route. If a provider is added to the lifespan without a fake in
tests/conftest.py, this test names the models that would go out for real.

It inspects the router rather than calling it: a call would itself go to the
network if the guard ever failed.
"""

from fastapi.testclient import TestClient

from app.domain.model_registry import MODELS
from app.main import app


def test_every_model_routes_to_a_fake_llm(_no_real_llm_in_tests: type) -> None:
    # The fixture yields the FakeLLM class it patched in: importing it from
    # tests.conftest would give a second class object, since pytest loads
    # conftest under its own module name.
    fake_llm = _no_real_llm_in_tests
    with TestClient(app):
        llm = app.state.llm
        real = {
            slug: type(adapter).__name__
            for slug in MODELS
            for adapter, _ in [llm._resolve(slug)]
            if not isinstance(adapter, fake_llm)
        }

    assert real == {}, f"These models would reach a real LLM in tests: {real}"
