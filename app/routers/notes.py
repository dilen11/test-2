import base64
import json
import sqlite3
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Query, Response

from app.db import timestamp, transaction
from app.deps import MAX_ID, CurrentUser, Db, Id
from app.routers.teams import require_member
from app.schemas import NoteIn, NoteOut, NotePage, NotePatch, Tag

router = APIRouter(tags=["notes"])

# The one place that decides who can see a note: current members of its team,
# and only the author if it is private. Every read and write goes through it.
VISIBLE_NOTES = """
    SELECT n.*,
           (SELECT json_group_array(tag) FROM
               (SELECT tag FROM note_tags WHERE note_id = n.id ORDER BY tag)) AS tags
    FROM notes n
    JOIN memberships m ON m.team_id = n.team_id AND m.user_id = :user_id
    WHERE (n.visibility = 'team' OR n.author_id = :user_id)
"""


def to_note(row: sqlite3.Row) -> dict:
    return {**dict(row), "tags": json.loads(row["tags"])}


def get_visible_note(db: sqlite3.Connection, note_id: int, user_id: int) -> dict:
    row = db.execute(
        f"{VISIBLE_NOTES} AND n.id = :note_id", {"user_id": user_id, "note_id": note_id}
    ).fetchone()
    if row is None:  # Missing and forbidden look the same on purpose.
        raise HTTPException(404, "Note not found")
    return to_note(row)


def add_tags(db: sqlite3.Connection, note_id: int, tags: list[str]) -> None:
    db.executemany(
        "INSERT INTO note_tags (note_id, tag) VALUES (?, ?)", [(note_id, tag) for tag in tags]
    )


def etag(note: dict) -> str:
    return f'"{note["version"]}"'


def encode_cursor(note: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps([note["updated_at"], note["id"]]).encode()).decode()


def decode_cursor(cursor: str) -> tuple[str, int]:
    try:
        updated_at, note_id = json.loads(base64.urlsafe_b64decode(cursor))
        if type(updated_at) is str and type(note_id) is int and 0 < note_id <= MAX_ID:
            return updated_at, note_id
    except (ValueError, TypeError):
        pass
    raise HTTPException(400, "Invalid cursor")


def to_fts_query(text: str) -> str:
    """Match notes containing every word, each as a prefix.

    Quoting each word stops user input being read as FTS5 query syntax.
    """
    words = text.replace("\0", " ").replace('"', " ").split()
    return " ".join(f'"{word}"*' for word in words)


@router.post("/teams/{team_id}/notes", status_code=201, response_model=NoteOut)
def create_note(team_id: Id, body: NoteIn, db: Db, user: CurrentUser, response: Response):
    now = timestamp()
    with transaction(db):
        require_member(db, team_id, user["id"])
        note_id = db.execute(
            """INSERT INTO notes (team_id, author_id, updated_by, title, body, visibility,
                                  created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (team_id, user["id"], user["id"], body.title, body.body, body.visibility, now, now),
        ).lastrowid
        add_tags(db, note_id, body.tags)
        note = get_visible_note(db, note_id, user["id"])
    response.headers["ETag"] = etag(note)
    response.headers["Location"] = f"/notes/{note_id}"
    return note


@router.get("/notes", response_model=NotePage)
def list_notes(
    db: Db,
    user: CurrentUser,
    team_id: Annotated[int | None, Query(ge=1, le=MAX_ID)] = None,
    tag: Annotated[Tag | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=200, description="Full-text search")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: str | None = None,
):
    """Notes from all of the caller's teams, most recently updated first."""
    sql, params = VISIBLE_NOTES, {"user_id": user["id"], "limit": limit + 1}
    if team_id is not None:
        sql += " AND n.team_id = :team_id"
        params["team_id"] = team_id
    if tag is not None:
        sql += " AND n.id IN (SELECT note_id FROM note_tags WHERE tag = :tag)"
        params["tag"] = tag
    if q is not None and (fts_query := to_fts_query(q)):
        sql += " AND n.id IN (SELECT rowid FROM notes_fts WHERE notes_fts MATCH :q)"
        params["q"] = fts_query
    if cursor is not None:
        sql += " AND (n.updated_at, n.id) < (:cursor_time, :cursor_id)"
        params["cursor_time"], params["cursor_id"] = decode_cursor(cursor)
    sql += " ORDER BY n.updated_at DESC, n.id DESC LIMIT :limit"

    # One extra row is fetched to find out whether there is another page.
    notes = [to_note(row) for row in db.execute(sql, params)]
    items = notes[:limit]
    return {
        "items": items,
        "next_cursor": encode_cursor(items[-1]) if len(notes) > limit else None,
    }


@router.get("/notes/{note_id}", response_model=NoteOut)
def get_note(note_id: Id, db: Db, user: CurrentUser, response: Response):
    note = get_visible_note(db, note_id, user["id"])
    response.headers["ETag"] = etag(note)
    return note


@router.patch("/notes/{note_id}", response_model=NoteOut)
def update_note(
    note_id: Id,
    body: NotePatch,
    db: Db,
    user: CurrentUser,
    response: Response,
    if_match: Annotated[str | None, Header(description="ETag of the version edited")] = None,
):
    """Any team member can edit a team note; only its author can change its visibility."""
    if if_match is None:
        raise HTTPException(428, "Send If-Match with the note's ETag")
    changes = body.model_dump(exclude_unset=True)
    with transaction(db):
        note = get_visible_note(db, note_id, user["id"])
        if if_match != etag(note):
            raise HTTPException(412, "The note has changed since you read it; fetch it again")
        if "visibility" in changes and note["author_id"] != user["id"]:
            raise HTTPException(403, "Only the author can change a note's visibility")

        new = {**note, **changes}
        db.execute(
            """UPDATE notes SET title = ?, body = ?, visibility = ?, updated_by = ?,
                                updated_at = ?, version = version + 1
               WHERE id = ?""",
            (new["title"], new["body"], new["visibility"], user["id"], timestamp(), note_id),
        )
        if "tags" in changes:
            db.execute("DELETE FROM note_tags WHERE note_id = ?", (note_id,))
            add_tags(db, note_id, changes["tags"])
        note = get_visible_note(db, note_id, user["id"])
    response.headers["ETag"] = etag(note)
    return note


@router.delete("/notes/{note_id}", status_code=204)
def delete_note(note_id: Id, db: Db, user: CurrentUser):
    """Only the author or a team owner can delete a note."""
    with transaction(db):
        note = get_visible_note(db, note_id, user["id"])
        is_owner = require_member(db, note["team_id"], user["id"]) == "owner"
        if note["author_id"] != user["id"] and not is_owner:
            raise HTTPException(403, "Only the author or a team owner can delete a note")
        db.execute("DELETE FROM notes WHERE id = ?", (note_id,))
