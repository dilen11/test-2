from datetime import timedelta

import pytest

from app.routers import auth
from tests.conftest import PASSWORD


def test_register_login_and_me(login):
    ann = login("ann")
    me = ann.get("/auth/me")
    assert me.status_code == 200
    assert me.json()["email"] == "ann@example.com"
    assert "password" not in me.text


def test_duplicate_email_is_rejected_whatever_its_case(client, login):
    login("ann")
    body = {"email": "ANN@example.com", "name": "Other", "password": PASSWORD}
    assert client.post("/auth/register", json=body).status_code == 409


@pytest.mark.parametrize("email", ["ann@example.com", "nobody@example.com"])
def test_bad_login_does_not_reveal_whether_the_email_exists(client, login, email):
    login("ann")
    response = client.post("/auth/login", json={"email": email, "password": "wrong"})
    assert response.status_code == 401
    assert response.json() == {"detail": "Incorrect email or password"}


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer nope"}])
def test_missing_or_invalid_token(client, headers):
    assert client.get("/auth/me", headers=headers).status_code == 401


def test_logout_revokes_the_token(login):
    ann = login("ann")
    assert ann.post("/auth/logout").status_code == 204
    assert ann.get("/auth/me").status_code == 401


def test_expired_token_is_rejected(login, monkeypatch):
    monkeypatch.setattr(auth, "SESSION_LIFETIME", timedelta(seconds=-1))
    assert login("ann").get("/auth/me").status_code == 401


def test_repeated_failed_logins_are_blocked_for_a_while(client, login, monkeypatch):
    login("ann")
    login("bob")

    def attempt(name, password):
        body = {"email": f"{name}@example.com", "password": password}
        return client.post("/auth/login", json=body).status_code

    # A success clears the count, so occasional typos never add up.
    for _ in range(auth.MAX_FAILED_LOGINS - 1):
        assert attempt("ann", "wrong") == 401
    assert attempt("ann", PASSWORD) == 200

    for _ in range(auth.MAX_FAILED_LOGINS):
        assert attempt("ann", "wrong") == 401
    assert attempt("ann", PASSWORD) == 429
    assert attempt("ANN", PASSWORD) == 429
    assert attempt("bob", PASSWORD) == 200

    monkeypatch.setattr(auth, "FAILED_LOGIN_WINDOW", timedelta(0))
    assert attempt("ann", PASSWORD) == 200
