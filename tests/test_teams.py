def test_creator_owns_the_team_and_sees_only_their_teams(team):
    assert [(t["name"], t["role"]) for t in team.ann.get("/teams").json()] == [
        ("Platform", "owner")
    ]
    assert team.eve.get("/teams").json() == []


def test_members_can_list_members_but_outsiders_get_404(team):
    url = f"/teams/{team.id}/members"
    assert [m["name"] for m in team.bob.get(url).json()] == ["ann", "bob"]
    assert team.eve.get(url).status_code == 404


def test_only_owners_can_add_members(team):
    url, eve = f"/teams/{team.id}/members", {"email": "eve@example.com"}
    assert team.bob.post(url, json=eve).status_code == 403
    assert team.eve.post(url, json=eve).status_code == 404
    assert team.ann.post(url, json=eve).status_code == 201
    assert team.ann.post(url, json=eve).status_code == 409
    assert team.ann.post(url, json={"email": "nobody@example.com"}).status_code == 404


def test_removing_members(team):
    url = f"/teams/{team.id}/members"
    ann_id, bob_id = team.ann.user["id"], team.bob.user["id"]
    assert team.bob.delete(f"{url}/{ann_id}").status_code == 403
    assert team.bob.delete(f"{url}/{bob_id}").status_code == 204
    assert team.bob.get(url).status_code == 404
    assert team.ann.delete(f"{url}/{bob_id}").status_code == 404


def test_last_owner_cannot_leave(team):
    url = f"/teams/{team.id}/members"
    assert team.ann.delete(f"{url}/{team.ann.user['id']}").status_code == 409
    assert len(team.ann.get(url).json()) == 2


def test_ids_too_large_for_the_database_are_a_client_error(team):
    assert team.ann.get(f"/teams/{2**63}/members").status_code == 422


def test_only_owners_can_rename_a_team(team):
    url, body = f"/teams/{team.id}", {"name": "Infra"}
    assert team.bob.patch(url, json=body).status_code == 403
    assert team.eve.patch(url, json=body).status_code == 404
    assert team.ann.patch(url, json=body).json()["name"] == "Infra"
    assert team.bob.get("/teams").json()[0]["name"] == "Infra"


def test_ownership_can_be_handed_over_but_never_lost(team):
    url = f"/teams/{team.id}/members"
    ann, bob, eve = (f"{url}/{person.user['id']}" for person in (team.ann, team.bob, team.eve))
    assert team.bob.patch(bob, json={"role": "owner"}).status_code == 403
    assert team.ann.patch(eve, json={"role": "owner"}).status_code == 404
    assert team.ann.patch(ann, json={"role": "member"}).status_code == 409
    assert team.ann.get("/teams").json()[0]["role"] == "owner"

    assert team.ann.patch(bob, json={"role": "owner"}).status_code == 200
    assert team.ann.patch(ann, json={"role": "member"}).status_code == 200
    assert team.ann.patch(bob, json={"role": "member"}).status_code == 403
