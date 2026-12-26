import json
import logging


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_requests_are_logged_without_their_search_terms(team, caplog):
    with caplog.at_level(logging.INFO, logger="notes"):
        response = team.ann.get("/notes", params={"q": "secret"})
    entry = json.loads(caplog.messages[-1])
    assert (entry["method"], entry["path"], entry["status"]) == ("GET", "/notes", 200)
    assert entry["request_id"] == response.headers["X-Request-ID"]
    assert "secret" not in "".join(m for m in caplog.messages if m.startswith("{"))


def test_unexpected_errors_are_logged_and_hidden_from_the_client(app, client, caplog):
    @app.get("/broken")
    def broken():
        raise RuntimeError("internal detail")

    response = client.get("/broken")
    assert response.status_code == 500
    assert "internal detail" not in response.text
    assert response.json()["request_id"] == response.headers["X-Request-ID"]
    assert "internal detail" in caplog.text
