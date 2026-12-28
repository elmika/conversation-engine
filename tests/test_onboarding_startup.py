"""What the app sets up for onboarding when it starts: the tables and the platform default."""

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import inspect

import app.infra.persistence.db as db
from app.main import app
from app.settings import Settings


def test_startup_creates_the_onboarding_tables():
    with TestClient(app):
        tables = set(inspect(db.get_engine()).get_table_names())
    assert {"users", "consents", "learners", "courses", "learner_courses"} <= tables


def test_the_platform_default_engine_is_scripted(monkeypatch):
    monkeypatch.delenv("DEFAULT_TUTOR_ENGINE", raising=False)
    assert Settings(_env_file=None).default_tutor_engine == "scripted"


def test_the_platform_default_engine_comes_from_the_environment(monkeypatch):
    monkeypatch.setenv("DEFAULT_TUTOR_ENGINE", "agent")
    assert Settings(_env_file=None).default_tutor_engine == "agent"


def test_an_unknown_platform_default_stops_the_app(monkeypatch):
    monkeypatch.setenv("DEFAULT_TUTOR_ENGINE", "classic")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)
