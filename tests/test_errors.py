def test_validation_errors_do_not_echo_the_input(client):
    body = {"email": "ann@example.com", "name": "Ann", "password": "short"}
    response = client.post("/auth/register", json=body)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "password"]
    assert "input" not in response.json()["detail"][0]


def test_malformed_unicode_is_a_client_error(team):
    response = team.ann.post(
        f"/teams/{team.id}/notes",
        content=rb'{"title": "\ud800"}',
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422
