import sqlite3

from fastapi import APIRouter, HTTPException

from app.db import timestamp, transaction
from app.deps import CurrentUser, Db, Id
from app.schemas import MemberIn, MemberOut, TeamIn, TeamOut

router = APIRouter(prefix="/teams", tags=["teams"])


def require_member(db: sqlite3.Connection, team_id: int, user_id: int) -> str:
    """Return the user's role. Outsiders get a 404, so they can't probe for teams."""
    row = db.execute(
        "SELECT role FROM memberships WHERE team_id = ? AND user_id = ?", (team_id, user_id)
    ).fetchone()
    if row is None:
        raise HTTPException(404, "Team not found")
    return row["role"]


@router.post("", status_code=201, response_model=TeamOut)
def create_team(body: TeamIn, db: Db, user: CurrentUser):
    with transaction(db):
        team = db.execute(
            "INSERT INTO teams (name, created_at) VALUES (?, ?) RETURNING *",
            (body.name, timestamp()),
        ).fetchone()
        db.execute(
            "INSERT INTO memberships (team_id, user_id, role) VALUES (?, ?, 'owner')",
            (team["id"], user["id"]),
        )
    return {**dict(team), "role": "owner"}


@router.get("", response_model=list[TeamOut])
def list_my_teams(db: Db, user: CurrentUser):
    rows = db.execute(
        """SELECT t.*, m.role FROM teams t JOIN memberships m ON m.team_id = t.id
           WHERE m.user_id = ? ORDER BY t.name, t.id""",
        (user["id"],),
    )
    return [dict(row) for row in rows]


@router.get("/{team_id}/members", response_model=list[MemberOut])
def list_members(team_id: Id, db: Db, user: CurrentUser):
    require_member(db, team_id, user["id"])
    rows = db.execute(
        """SELECT u.id AS user_id, u.email, u.name, m.role
           FROM memberships m JOIN users u ON u.id = m.user_id
           WHERE m.team_id = ? ORDER BY u.name, u.id""",
        (team_id,),
    )
    return [dict(row) for row in rows]


@router.post("/{team_id}/members", status_code=201, response_model=MemberOut)
def add_member(team_id: Id, body: MemberIn, db: Db, user: CurrentUser):
    with transaction(db):
        if require_member(db, team_id, user["id"]) != "owner":
            raise HTTPException(403, "Only team owners can add members")
        new = db.execute(
            "SELECT id AS user_id, email, name FROM users WHERE email = ?", (body.email,)
        ).fetchone()
        if new is None:
            raise HTTPException(404, "No user has that email")
        try:
            db.execute(
                "INSERT INTO memberships (team_id, user_id, role) VALUES (?, ?, ?)",
                (team_id, new["user_id"], body.role),
            )
        except sqlite3.IntegrityError:
            raise HTTPException(409, "Already a member of this team") from None
    return {**dict(new), "role": body.role}


@router.delete("/{team_id}/members/{user_id}", status_code=204)
def remove_member(team_id: Id, user_id: Id, db: Db, user: CurrentUser):
    """Owners can remove anyone; members can remove themselves."""
    with transaction(db):
        role = require_member(db, team_id, user["id"])
        if role != "owner" and user_id != user["id"]:
            raise HTTPException(403, "Only team owners can remove other members")
        removed = db.execute(
            "DELETE FROM memberships WHERE team_id = ? AND user_id = ?", (team_id, user_id)
        )
        if removed.rowcount == 0:
            raise HTTPException(404, "Member not found")
        owner_left = db.execute(
            "SELECT 1 FROM memberships WHERE team_id = ? AND role = 'owner'", (team_id,)
        ).fetchone()
        if owner_left is None:  # Raising rolls the delete back.
            raise HTTPException(409, "A team needs at least one owner")
