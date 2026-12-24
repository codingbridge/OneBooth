"""Shared fixtures for the app tests."""

import pytest
from starlette.testclient import TestClient

from app import auth
from app.main import app
from app.services.hymn_service import hymn_service

# Each new WebSocket first receives full_state, hymn_state and gostream_state.
WS_SNAPSHOT_COUNT = 3


@pytest.fixture
def lyrics_dir(tmp_path, monkeypatch):
    """A lyrics folder with a few hymns: a hymn can only be selected if its file exists."""
    for num in ("902", "905", "12B"):
        (tmp_path / f"hymn{num}.html").write_text("<p>lyrics</p>", encoding="utf-8")
    monkeypatch.setattr(hymn_service, "lyrics_dir", tmp_path)
    return tmp_path


@pytest.fixture
def client(lyrics_dir):
    """A client logged in with the PIN session cookie."""
    with TestClient(app, cookies={auth.COOKIE_NAME: auth.session_token()}) as c:
        yield c


@pytest.fixture
def anon_client():
    """A client with no session that does not follow redirects."""
    auth._failures.clear()
    with TestClient(app, follow_redirects=False) as c:
        yield c
    auth._failures.clear()
