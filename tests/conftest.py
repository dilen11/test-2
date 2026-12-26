import pytest
from fastapi.testclient import TestClient

from app import security
from app.main import create_app

PASSWORD = "correct horse"


@pytest.fixture(autouse=True)
def fast_password_hashing(monkeypatch):
    monkeypatch.setitem(security._SCRYPT, "n", 2)
    monkeypatch.setattr("app.routers.auth.DUMMY_HASH", security.hash_password("unused"))


@pytest.fixture
def app(tmp_path):
    return create_app(str(tmp_path / "test.db"))


@pytest.fixture
def client(app):
    with TestClient(app) as client:
        yield client


@pytest.fixture
def login(app, client):
    """Register a user by first name and return a client logged in as them."""

    def _login(name: str) -> TestClient:
        email = f"{name}@example.com"
        body = {"email": email, "name": name, "password": PASSWORD}
        user = client.post("/auth/register", json=body).json()
        token = client.post("/auth/login", json=body).json()["token"]
        user_client = TestClient(app, headers={"Authorization": f"Bearer {token}"})
        user_client.user = user
        return user_client

    return _login


@pytest.fixture
def team(login):
    """A team owned by ann with bob as a member, plus an outsider, eve."""

    class Team:
        ann, bob, eve = login("ann"), login("bob"), login("eve")
        id = ann.post("/teams", json={"name": "Platform"}).json()["id"]

    Team.ann.post(f"/teams/{Team.id}/members", json={"email": "bob@example.com"})
    return Team
