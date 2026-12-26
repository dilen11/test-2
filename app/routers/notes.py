import sqlite3
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Query, Response

from app import notes_store as store
from app.db import transaction
from app.deps import MAX_ID, CurrentUser, Db, Id
from app.pagination import decode_cursor, encode_cursor
from app.routers.teams import require_member
from app.schemas import NoteIn, NoteOut, NotePage, NotePatch, Tag, VersionOut, VersionSummary

router = APIRouter(tags=["notes"])

IfMatch = Annotated[str | None, Header(description="ETag of the version being changed")]


def etag(note: dict) -> str:
    return f'"{note["version"]}"'


def find_note(db: sqlite3.Connection, note_id: int, user_id: int, *, trashed: bool = False) -> dict:
    note = store.get(db, note_id, user_id, trashed=trashed)
    if note is None:  # Missing and forbidden look the same on purpose.
        raise HTTPException(404, "Note not found")
    return note


def find_version(db: sqlite3.Connection, note: dict, user_id: int, version: int) -> dict:
    found = store.get_version(db, note, user_id, version)
    if found is None:
        raise HTTPException(404, "Version not found")
    return found


def check_if_match(if_match: str | None, note: dict) -> None:
    """Refuse a change that was based on an older version. Call inside a transaction."""
    if if_match is None:
        raise HTTPException(428, "Send If-Match with the note's ETag")
    if if_match != etag(note):
        raise HTTPException(412, "The note has changed since you read it; fetch it again")


@router.post("/teams/{team_id}/notes", status_code=201, response_model=NoteOut)
def create_note(team_id: Id, body: NoteIn, db: Db, user: CurrentUser, response: Response):
    with transaction(db):
        require_member(db, team_id, user["id"])
        note = store.create(db, team_id, user["id"], body.model_dump())
    response.headers["ETag"] = etag(note)
    response.headers["Location"] = f"/notes/{note['id']}"
    return note


@router.get("/notes", response_model=NotePage)
def list_notes(
    db: Db,
    user: CurrentUser,
    team_id: Annotated[int | None, Query(ge=1, le=MAX_ID)] = None,
    tag: Annotated[Tag | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=200, description="Full-text search")] = None,
    trashed: Annotated[bool, Query(description="List deleted notes you can restore")] = False,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: str | None = None,
):
    """Notes from all of the caller's teams, most recently updated first."""
    # One extra row is fetched to find out whether there is another page.
    notes = store.search(
        db,
        user["id"],
        limit=limit + 1,
        trashed=trashed,
        team_id=team_id,
        tag=tag,
        text=q,
        after=decode_cursor(cursor) if cursor is not None else None,
    )
    items = notes[:limit]
    return {
        "items": items,
        "next_cursor": encode_cursor(items[-1]) if len(notes) > limit else None,
    }


@router.get("/notes/{note_id}", response_model=NoteOut)
def get_note(note_id: Id, db: Db, user: CurrentUser, response: Response):
    note = find_note(db, note_id, user["id"])
    response.headers["ETag"] = etag(note)
    return note


@router.patch("/notes/{note_id}", response_model=NoteOut)
def update_note(
    note_id: Id,
    body: NotePatch,
    db: Db,
    user: CurrentUser,
    response: Response,
    if_match: IfMatch = None,
):
    """Any team member can edit a team note; only its author can change its visibility."""
    changes = body.model_dump(exclude_unset=True)
    with transaction(db):
        note = find_note(db, note_id, user["id"])
        check_if_match(if_match, note)
        if "visibility" in changes and note["author_id"] != user["id"]:
            raise HTTPException(403, "Only the author can change a note's visibility")
        note = store.update(db, note, user["id"], changes)
    response.headers["ETag"] = etag(note)
    return note


@router.delete("/notes/{note_id}", status_code=204)
def delete_note(note_id: Id, db: Db, user: CurrentUser):
    """Move a note to the trash. Only the author or a team owner can."""
    with transaction(db):
        note = find_note(db, note_id, user["id"])
        if not store.can_delete(note, user["id"]):
            raise HTTPException(403, "Only the author or a team owner can delete a note")
        store.trash(db, note_id)


@router.post("/notes/{note_id}/restore", response_model=NoteOut)
def restore_note(note_id: Id, db: Db, user: CurrentUser, response: Response):
    """Bring a note back from the trash. Whoever could delete it can restore it."""
    with transaction(db):
        note = find_note(db, note_id, user["id"], trashed=True)
        if not store.can_delete(note, user["id"]):
            raise HTTPException(403, "Only the author or a team owner can restore a note")
        store.untrash(db, note_id)
        note = find_note(db, note_id, user["id"])
    response.headers["ETag"] = etag(note)
    return note


@router.get("/notes/{note_id}/versions", response_model=list[VersionSummary])
def list_versions(
    note_id: Id,
    db: Db,
    user: CurrentUser,
    before: Annotated[int | None, Query(ge=1, le=MAX_ID)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    """Newest first. Pass the last version you received as `before` to get older ones."""
    note = find_note(db, note_id, user["id"])
    return store.list_versions(db, note, user["id"], before=before, limit=limit)


@router.get("/notes/{note_id}/versions/{version}", response_model=VersionOut)
def get_version(note_id: Id, version: Id, db: Db, user: CurrentUser):
    return find_version(db, find_note(db, note_id, user["id"]), user["id"], version)


@router.post("/notes/{note_id}/versions/{version}/restore", response_model=NoteOut)
def restore_version(
    note_id: Id,
    version: Id,
    db: Db,
    user: CurrentUser,
    response: Response,
    if_match: IfMatch = None,
):
    """Save an old title, body and tags as a new version. Visibility stays as it is."""
    with transaction(db):
        note = find_note(db, note_id, user["id"])
        check_if_match(if_match, note)
        old = find_version(db, note, user["id"], version)
        changes = {field: old[field] for field in ("title", "body", "tags")}
        note = store.update(db, note, user["id"], changes)
    response.headers["ETag"] = etag(note)
    return note
