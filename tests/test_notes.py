from concurrent.futures import ThreadPoolExecutor

import pytest


def create(client, team_id, **fields):
    response = client.post(f"/teams/{team_id}/notes", json={"title": "Note", **fields})
    assert response.status_code == 201, response.text
    return response.json()


def edit(client, note, **fields):
    headers = {"If-Match": f'"{note["version"]}"'}
    return client.patch(f"/notes/{note['id']}", json=fields, headers=headers)


def titles(client, **params):
    response = client.get("/notes", params=params)
    assert response.status_code == 200, response.text
    return [note["title"] for note in response.json()["items"]]


# --- Create and read ---


def test_create_and_read(team):
    response = team.ann.post(
        f"/teams/{team.id}/notes",
        json={"title": " Standup ", "body": "Hi", "tags": ["Ops", "ops ", "daily"]},
    )
    assert response.status_code == 201
    note = response.json()
    assert note["title"] == "Standup"
    assert note["tags"] == ["daily", "ops"]
    assert note["visibility"] == "team"

    fetched = team.bob.get(response.headers["Location"])
    assert fetched.json() == note
    assert fetched.headers["ETag"] == '"1"'


@pytest.mark.parametrize(
    "body", [{}, {"title": "  "}, {"title": "x" * 201}, {"title": "x", "visibility": "public"}]
)
def test_invalid_notes_are_rejected(team, body):
    assert team.ann.post(f"/teams/{team.id}/notes", json=body).status_code == 422


# --- Who can see and do what ---


def test_outsiders_cannot_tell_a_note_exists(team):
    note = create(team.ann, team.id)
    url = f"/notes/{note['id']}"
    assert team.eve.get(url).status_code == 404
    assert edit(team.eve, note, title="Mine").status_code == 404
    assert team.eve.delete(url).status_code == 404
    assert titles(team.eve) == titles(team.eve, team_id=team.id) == []
    assert team.eve.post(f"/teams/{team.id}/notes", json={"title": "x"}).status_code == 404


def test_private_notes_are_hidden_even_from_team_owners(team):
    note = create(team.bob, team.id, title="Secret", visibility="private")
    assert team.ann.get(f"/notes/{note['id']}").status_code == 404
    assert team.ann.delete(f"/notes/{note['id']}").status_code == 404
    assert titles(team.ann) == titles(team.ann, q="secret") == []
    assert titles(team.bob) == ["Secret"]


def test_leaving_a_team_ends_access_to_its_notes(team):
    note = create(team.bob, team.id)
    team.ann.delete(f"/teams/{team.id}/members/{team.bob.user['id']}")
    assert team.bob.get(f"/notes/{note['id']}").status_code == 404


def test_only_the_author_can_change_visibility(team):
    note = create(team.ann, team.id)
    assert edit(team.bob, note, visibility="private").status_code == 403
    assert edit(team.ann, note, visibility="private").status_code == 200
    assert team.bob.get(f"/notes/{note['id']}").status_code == 404


def test_only_the_author_or_an_owner_can_delete(team):
    anns, bobs = create(team.ann, team.id), create(team.bob, team.id)
    assert team.bob.delete(f"/notes/{anns['id']}").status_code == 403
    assert team.ann.delete(f"/notes/{bobs['id']}").status_code == 204
    assert team.ann.delete(f"/notes/{anns['id']}").status_code == 204
    assert titles(team.ann) == []


# --- Editing ---


def test_teammates_can_edit_and_unsent_fields_are_kept(team):
    note = create(team.ann, team.id, body="Old", tags=["a"])
    updated = edit(team.bob, note, body="New")
    assert updated.status_code == 200
    assert updated.headers["ETag"] == '"2"'
    after = updated.json()
    assert (after["title"], after["body"], after["tags"]) == ("Note", "New", ["a"])
    assert (after["author_id"], after["updated_by"]) == (team.ann.user["id"], team.bob.user["id"])


def test_stale_edit_is_rejected_and_changes_nothing(team):
    note = create(team.ann, team.id)
    assert edit(team.ann, note, body="First").status_code == 200
    assert edit(team.bob, note, body="Second").status_code == 412
    assert team.bob.get(f"/notes/{note['id']}").json()["body"] == "First"


def test_edit_requires_if_match(team):
    note = create(team.ann, team.id)
    assert team.ann.patch(f"/notes/{note['id']}", json={"body": "x"}).status_code == 428


def test_only_one_of_many_simultaneous_edits_wins(team):
    note = create(team.ann, team.id)
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda i: edit(team.ann, note, body=str(i)).status_code, range(8)))
    assert sorted(codes) == [200] + [412] * 7


@pytest.mark.parametrize("fields", [{}, {"title": None}, {"tags": None}])
def test_empty_or_null_edits_are_rejected(team, fields):
    assert edit(team.ann, create(team.ann, team.id), **fields).status_code == 422


# --- Listing and search ---


def test_filters(team):
    other = team.ann.post("/teams", json={"name": "Other"}).json()["id"]
    create(team.ann, team.id, title="A", tags=["ops"])
    create(team.ann, team.id, title="B")
    create(team.ann, other, title="C", tags=["ops"])
    assert titles(team.ann) == ["C", "B", "A"]
    assert titles(team.ann, tag="OPS") == ["C", "A"]
    assert titles(team.ann, tag="ops", team_id=team.id) == ["A"]


def test_search_covers_title_and_body_and_follows_edits(team):
    note = create(team.ann, team.id, title="Deploy plan", body="Roll out on Friday")
    create(team.ann, team.id, title="Lunch")
    assert titles(team.bob, q="fri deploy") == ["Deploy plan"]
    edit(team.ann, note, body="Roll out on Monday")
    assert titles(team.bob, q="friday") == []
    assert titles(team.bob, q="monday") == ["Deploy plan"]
    team.ann.delete(f"/notes/{note['id']}")
    assert titles(team.bob, q="monday") == []


@pytest.mark.parametrize("q", ['"', "a OR", "title:x", "(", "*", "!!!", "x\0y", "NEAR(", "-"])
def test_search_syntax_in_user_input_is_harmless(team, q):
    create(team.ann, team.id)
    titles(team.ann, q=q)


def test_pagination_visits_every_note_once(team):
    for i in range(5):
        create(team.ann, team.id, title=str(i))
    seen, cursor = [], None
    while True:
        params = {"limit": 2, **({"cursor": cursor} if cursor else {})}
        page = team.ann.get("/notes", params=params).json()
        seen += [note["title"] for note in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert seen == ["4", "3", "2", "1", "0"]


@pytest.mark.parametrize("cursor", ["", "nope", "e30=", "WzEsMl0=", "é"])
def test_invalid_cursor(team, cursor):
    assert team.ann.get("/notes", params={"cursor": cursor}).status_code == 400
