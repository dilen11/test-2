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
