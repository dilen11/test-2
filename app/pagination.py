"""Opaque cursors that point just after a note in (updated_at, id) order."""

import base64
import json

from fastapi import HTTPException

from app.deps import MAX_ID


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
