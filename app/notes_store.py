"""All SQL for notes. Functions that write expect to run inside a transaction."""

import json
import sqlite3

from app.db import timestamp

# The one place that decides who can see a note: current members of its team,
# and only the author if it is private. Every read and write goes through it.
_VISIBLE_NOTES = """
    SELECT n.*, m.role AS caller_role,
           (SELECT json_group_array(tag) FROM
               (SELECT tag FROM note_tags WHERE note_id = n.id ORDER BY tag)) AS tags
    FROM notes n
    JOIN memberships m ON m.team_id = n.team_id AND m.user_id = :user_id
    WHERE (n.visibility = 'team' OR n.author_id = :user_id)
"""


def _parse(row: sqlite3.Row) -> dict:
    return {**dict(row), "tags": json.loads(row["tags"])}


def _fts_query(text: str) -> str:
    """Match notes containing every word, each as a prefix.

    Quoting each word stops user input being read as FTS5 query syntax.
    """
    words = text.replace("\0", " ").replace('"', " ").split()
    return " ".join(f'"{word}"*' for word in words)


def _set_tags(db: sqlite3.Connection, note_id: int, tags: list[str]) -> None:
    db.execute("DELETE FROM note_tags WHERE note_id = ?", (note_id,))
    db.executemany(
        "INSERT INTO note_tags (note_id, tag) VALUES (?, ?)", [(note_id, tag) for tag in tags]
    )


def _record_version(db: sqlite3.Connection, note: dict) -> None:
    db.execute(
        """INSERT INTO note_versions
               (note_id, version, title, body, tags, visibility, edited_by, created_at)
           VALUES (:id, :version, :title, :body, :tags, :visibility, :updated_by, :updated_at)""",
        {**note, "tags": json.dumps(note["tags"])},
    )


def can_delete(note: dict, user_id: int) -> bool:
    return note["author_id"] == user_id or note["caller_role"] == "owner"


def get(
    db: sqlite3.Connection, note_id: int, user_id: int, *, trashed: bool = False
) -> dict | None:
    row = db.execute(
        f"{_VISIBLE_NOTES} AND n.id = :note_id AND (n.deleted_at IS NOT NULL) = :trashed",
        {"user_id": user_id, "note_id": note_id, "trashed": trashed},
    ).fetchone()
    return _parse(row) if row else None


def search(
    db: sqlite3.Connection,
    user_id: int,
    *,
    limit: int,
    trashed: bool = False,
    team_id: int | None = None,
    tag: str | None = None,
    text: str | None = None,
    after: tuple[str, int] | None = None,
) -> list[dict]:
    """Most recently updated first. The trash holds only notes the caller could restore."""
    sql = _VISIBLE_NOTES
    params = {"user_id": user_id, "limit": limit}
    if trashed:
        sql += " AND n.deleted_at IS NOT NULL AND (n.author_id = :user_id OR m.role = 'owner')"
    else:
        sql += " AND n.deleted_at IS NULL"
    if team_id is not None:
        sql += " AND n.team_id = :team_id"
        params["team_id"] = team_id
    if tag is not None:
        sql += " AND n.id IN (SELECT note_id FROM note_tags WHERE tag = :tag)"
        params["tag"] = tag
    if text and (fts_query := _fts_query(text)):
        sql += " AND n.id IN (SELECT rowid FROM notes_fts WHERE notes_fts MATCH :fts)"
        params["fts"] = fts_query
    if after is not None:
        sql += " AND (n.updated_at, n.id) < (:after_time, :after_id)"
        params["after_time"], params["after_id"] = after
    sql += " ORDER BY n.updated_at DESC, n.id DESC LIMIT :limit"
    return [_parse(row) for row in db.execute(sql, params)]


def create(db: sqlite3.Connection, team_id: int, author_id: int, fields: dict) -> dict:
    now = timestamp()
    note_id = db.execute(
        """INSERT INTO notes (team_id, author_id, updated_by, title, body, visibility,
                              created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            team_id,
            author_id,
            author_id,
            fields["title"],
            fields["body"],
            fields["visibility"],
            now,
            now,
        ),
    ).lastrowid
    _set_tags(db, note_id, fields["tags"])
    note = get(db, note_id, author_id)
    _record_version(db, note)
    return note


def update(db: sqlite3.Connection, note: dict, user_id: int, changes: dict) -> dict:
    new = {**note, **changes}
    db.execute(
        """UPDATE notes SET title = ?, body = ?, visibility = ?, updated_by = ?,
                            updated_at = ?, version = version + 1
           WHERE id = ?""",
        (new["title"], new["body"], new["visibility"], user_id, timestamp(), note["id"]),
    )
    if "tags" in changes:
        _set_tags(db, note["id"], changes["tags"])
    updated = get(db, note["id"], user_id)
    _record_version(db, updated)
    return updated


def trash(db: sqlite3.Connection, note_id: int) -> None:
    db.execute("UPDATE notes SET deleted_at = ? WHERE id = ?", (timestamp(), note_id))


def untrash(db: sqlite3.Connection, note_id: int) -> None:
    db.execute("UPDATE notes SET deleted_at = NULL WHERE id = ?", (note_id,))


def list_versions(
    db: sqlite3.Connection, note: dict, user_id: int, *, before: int | None, limit: int
) -> list[dict]:
    """Newest first. Versions saved while the note was private are for its author only."""
    rows = db.execute(
        """SELECT version, title, visibility, edited_by, created_at FROM note_versions
           WHERE note_id = :note_id AND (visibility = 'team' OR :is_author)
             AND (:before IS NULL OR version < :before)
           ORDER BY version DESC LIMIT :limit""",
        {
            "note_id": note["id"],
            "is_author": note["author_id"] == user_id,
            "before": before,
            "limit": limit,
        },
    )
    return [dict(row) for row in rows]


def get_version(db: sqlite3.Connection, note: dict, user_id: int, version: int) -> dict | None:
    row = db.execute(
        """SELECT * FROM note_versions
           WHERE note_id = ? AND version = ? AND (visibility = 'team' OR ?)""",
        (note["id"], version, note["author_id"] == user_id),
    ).fetchone()
    return _parse(row) if row else None
