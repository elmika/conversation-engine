"""The app started with LLM_ADAPTER=fake: it runs Setup end to end, and never starts on Fly."""

import json
import logging
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.infra.llm_fake import FakeLLMAdapter
from app.main import app
from app.settings import Settings

ROOT = Path(__file__).resolve().parents[1]
USER = "e2e-learner"
ANSWERS = ["Alex", "Backend engineer at a payments company", "pandas, to spot fraud", "30 minutes"]


@pytest.fixture
def fake_env(monkeypatch, tmp_path):
    """Ask for the fake LLM, with section files in a temp dir. Puts app.state back afterwards."""
    monkeypatch.setenv("LLM_ADAPTER", "fake")
    monkeypatch.setenv("LLM_FAKE_REPLIES_DIR", str(ROOT / "e2e" / "replies"))
    monkeypatch.setenv("SECTIONS_DIR", str(tmp_path))
    monkeypatch.delenv("FLY_APP_NAME", raising=False)
    monkeypatch.setattr("app.infra.llm_fake.sleep", lambda seconds: None)
    before = dict(app.state._state)
    yield tmp_path
    app.state._state.clear()
    app.state._state.update(before)


def stream_reply(client: TestClient, path: str, body: dict) -> dict:
    """POST to a streaming route and return its `done` event."""
    response = client.post(f"/u/{USER}/conversations/{path}", json=body)
    assert response.status_code == 200, response.text
    events = [
        dict(line.split(": ", 1) for line in block.splitlines())
        for block in response.text.strip().split("\n\n")
    ]
    done = json.loads(events[-1]["data"])
    assert events[-1]["event"] == "done"
    assert "error" not in done, done
    return done


def test_setup_runs_end_to_end_on_the_real_reply_files(fake_env, caplog) -> None:
    with TestClient(app) as client:
        logging.getLogger().addHandler(caplog.handler)  # startup cleared the root handlers
        opening = stream_reply(client, "init-stream", {})
        setup_id = opening["conversation_id"]
        replies = [opening["assistant_message"]]
        for answer in ANSWERS:
            body = {"messages": [{"role": "user", "content": answer}]}
            done = stream_reply(client, f"{setup_id}/stream", body)
            replies.append(done["assistant_message"])

        completed = client.post(f"/u/{USER}/conversations/{setup_id}/complete-setup")
        session = stream_reply(client, "init-stream", {})
        history = client.get(f"/u/{USER}/conversations").json()

    assert len(set(replies)) == 5  # the opening, three more questions, then the outline
    assert "your name" in replies[0]
    assert replies[-1].startswith("1. **")
    assert completed.status_code == 200, completed.text
    assert (fake_env / "user" / f"{USER}.md").read_text().startswith("## Name")
    assert (fake_env / "course" / f"{USER}.md").read_text().startswith("# ")
    assert session["conversation_id"] != setup_id
    assert "30-minute sessions" in session["assistant_message"]
    assert history["total"] == 2
    # The checks that run after a turn log their failures instead of raising.
    assert [r.getMessage() for r in caplog.records if r.levelname == "ERROR"] == []


def test_the_llm_is_live_by_default(monkeypatch) -> None:
    monkeypatch.delenv("LLM_ADAPTER", raising=False)

    assert Settings(_env_file=None).llm_adapter == "live"
    with TestClient(app):
        assert not any(isinstance(a, FakeLLMAdapter) for a in app.state.llm._adapters.values())


def test_the_app_will_not_start_with_the_fake_llm_on_fly(fake_env, monkeypatch) -> None:
    init_engine = MagicMock()
    monkeypatch.setattr("app.main.init_engine", init_engine)
    monkeypatch.setenv("FLY_APP_NAME", "learning-platform")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret")

    with pytest.raises(ValidationError, match="never a deployed app") as refusal:
        with TestClient(app):
            pass

    init_engine.assert_not_called()
    assert "sk-secret" not in str(refusal.value)


def test_fly_with_the_live_llm_is_fine(monkeypatch) -> None:
    monkeypatch.setenv("FLY_APP_NAME", "learning-platform")
    monkeypatch.delenv("LLM_ADAPTER", raising=False)

    assert Settings(_env_file=None).llm_adapter == "live"


def test_a_mistyped_adapter_is_refused(monkeypatch) -> None:
    monkeypatch.setenv("LLM_ADAPTER", "fkae")

    with pytest.raises(ValidationError, match="llm_adapter"):
        Settings(_env_file=None)


@pytest.mark.parametrize("config", ["fly.toml", "frontend/fly.toml"])
def test_no_fly_config_sets_the_adapter(config) -> None:
    path = ROOT / config
    if not path.exists():
        pytest.skip(f"{config} not in this checkout")  # the built image leaves both out

    assert "LLM_ADAPTER" not in path.read_text(encoding="utf-8").upper()
