import sqlite3

from app.db import MIGRATIONS_DIR, migrate
from tests.helpers import create, edit, titles


def versions(client, note, **params):
    response = client.get(f"/notes/{note['id']}/versions", params=params)
    return [v["version"] for v in response.json()]


def restore_version(client, note, version, current):
    return client.post(
        f"/notes/{note['id']}/versions/{version}/restore",
        headers={"If-Match": f'"{current}"'},
    )


# --- Trash ---


def test_deleted_notes_leave_every_view_and_can_be_restored(team):
    note = create(team.bob, team.id, title="Plan", tags=["ops"])
    url = f"/notes/{note['id']}"
    assert team.bob.delete(url).status_code == 204

    assert team.bob.get(url).status_code == 404
    assert team.bob.get(f"{url}/versions").status_code == 404
    assert edit(team.bob, note, title="x").status_code == 404
    assert team.bob.delete(url).status_code == 404
    assert titles(team.bob) == titles(team.bob, q="plan") == titles(team.bob, tag="ops") == []

    assert titles(team.bob, trashed=True) == ["Plan"]
    assert team.bob.post(f"{url}/restore").json() == note
    assert titles(team.bob, q="plan") == ["Plan"]
    assert team.bob.post(f"{url}/restore").status_code == 404


def test_only_those_who_could_delete_a_note_can_restore_it(team):
    anns, bobs = create(team.ann, team.id), create(team.bob, team.id)
    team.ann.delete(f"/notes/{anns['id']}")
    team.ann.delete(f"/notes/{bobs['id']}")
    assert len(titles(team.ann, trashed=True)) == 2
    assert len(titles(team.bob, trashed=True)) == 1
    assert titles(team.eve, trashed=True) == []
    assert team.bob.post(f"/notes/{anns['id']}/restore").status_code == 403
    assert team.eve.post(f"/notes/{anns['id']}/restore").status_code == 404
    assert team.ann.post(f"/notes/{bobs['id']}/restore").status_code == 200


# --- Versions ---


def test_every_save_is_kept_and_can_be_restored(team):
    note = create(team.ann, team.id, body="One", tags=["a"])
    edit(team.bob, note, body="Two", tags=["b"])
    assert versions(team.ann, note) == [2, 1]
    assert versions(team.ann, note, limit=1) == [2]
    assert versions(team.ann, note, before=2) == [1]

    old = team.bob.get(f"/notes/{note['id']}/versions/1").json()
    assert (old["body"], old["tags"], old["edited_by"]) == ("One", ["a"], team.ann.user["id"])

    restored = restore_version(team.bob, note, 1, current=2).json()
    assert (restored["version"], restored["body"], restored["tags"]) == (3, "One", ["a"])
    assert versions(team.ann, note) == [3, 2, 1]


def test_restoring_a_version_follows_the_edit_rules(team):
    note = create(team.ann, team.id)
    edit(team.ann, note, body="Two")
    url = f"/notes/{note['id']}/versions/1/restore"
    assert restore_version(team.ann, note, 1, current=1).status_code == 412
    assert restore_version(team.ann, note, 9, current=2).status_code == 404
    assert restore_version(team.eve, note, 1, current=2).status_code == 404
    assert team.ann.post(url).status_code == 428


def test_sharing_a_note_does_not_reveal_its_private_drafts(team):
    note = create(team.ann, team.id, body="Draft", visibility="private")
    edit(team.ann, note, body="Final", visibility="team")
    assert versions(team.ann, note) == [2, 1]
    assert versions(team.bob, note) == [2]
    assert team.bob.get(f"/notes/{note['id']}/versions/1").status_code == 404
    assert restore_version(team.bob, note, 1, current=2).status_code == 404


def test_upgrading_keeps_existing_notes_and_starts_their_history(tmp_path):
    path = str(tmp_path / "old.db")
    old = sqlite3.connect(path)
    for file in sorted(MIGRATIONS_DIR.glob("*.sql"))[:3]:
        old.executescript(file.read_text())
    old.executescript(
        """INSERT INTO users VALUES (1, 'a@example.com', 'A', '', '');
           INSERT INTO teams VALUES (1, 'T', '');
           INSERT INTO notes VALUES (1, 1, 1, 1, 'Title', 'Body', 'team', 4, 't0', 't1');
           INSERT INTO note_tags VALUES (1, 'x');
           PRAGMA user_version = 3;"""
    )
    migrate(path)
    migrate(path)  # Running again changes nothing.
    assert old.execute("SELECT * FROM note_versions").fetchall() == [
        (1, 4, "Title", "Body", '["x"]', "team", 1, "t1")
    ]
    old.close()
