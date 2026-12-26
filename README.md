# Team Notes

A REST backend for notes shared within small teams. Python 3.11+, FastAPI and SQLite; there is nothing else to install or run.

## Run it

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --no-access-log
```

Interactive API docs are at <http://127.0.0.1:8000/docs>. Data is stored in `notes.db`; set `NOTES_DB` to use another path.

Run the tests with `python -m pytest`, and the linter with `ruff check .`.

Or with Docker, keeping the data in a volume:

```bash
docker build -t notes . && docker run -p 8000:8000 -v notes-data:/data notes
```

## Try it

```bash
API=http://127.0.0.1:8000
JSON='Content-Type: application/json'

curl -X POST $API/auth/register -H "$JSON" \
  -d '{"email": "ann@example.com", "name": "Ann", "password": "correct horse"}'
TOKEN=$(curl -s -X POST $API/auth/login -H "$JSON" \
  -d '{"email": "ann@example.com", "password": "correct horse"}' \
  | python3 -c 'import json, sys; print(json.load(sys.stdin)["token"])')
AUTH="Authorization: Bearer $TOKEN"

curl -X POST $API/teams -H "$AUTH" -H "$JSON" -d '{"name": "Platform"}'
curl -X POST $API/teams/1/notes -H "$AUTH" -H "$JSON" \
  -d '{"title": "Deploy plan", "body": "Roll out on Friday", "tags": ["ops"]}'
curl "$API/notes?q=friday&tag=ops" -H "$AUTH"
curl -X PATCH $API/notes/1 -H "$AUTH" -H "$JSON" -H 'If-Match: "1"' \
  -d '{"body": "Roll out on Monday"}'
```

Run the last command twice and the second gets a `412`, because the note is now at version 2.

## API

| Method and path | What it does |
| --- | --- |
| `POST /auth/register`, `/auth/login`, `/auth/logout` | Create an account; get or revoke a token (valid for 7 days) |
| `GET /auth/me` | The current user |
| `POST /teams`, `GET /teams` | Create a team (you become its owner); list your teams |
| `PATCH /teams/{id}` | Rename a team (owners) |
| `GET /teams/{id}/members`, `POST` | List members; add a registered user by email (owners) |
| `PATCH /teams/{id}/members/{user_id}` | Make someone an owner or a member (owners) |
| `DELETE /teams/{id}/members/{user_id}` | Remove a member (owners), or leave |
| `POST /teams/{id}/notes` | Create a note |
| `GET /notes` | List notes across your teams. Filters: `team_id`, `tag`, `q`, `trashed`. Paging: `limit`, `cursor` |
| `GET /notes/{id}`, `PATCH`, `DELETE` | Read, edit or trash a note. `PATCH` needs `If-Match` |
| `POST /notes/{id}/restore` | Bring a note back from the trash |
| `GET /notes/{id}/versions`, `GET .../versions/{n}` | List past versions, or read one |
| `POST /notes/{id}/versions/{n}/restore` | Save an old version as the newest. Needs `If-Match` |
| `GET /health` | Checks that the service can reach its database |

Who can do what with a note:

| | Author | Team owner | Team member | Anyone else |
| --- | --- | --- | --- | --- |
| Read or edit a `team` note | yes | yes | yes | 404 |
| Delete or restore a `team` note | yes | yes | no | 404 |
| Change visibility | yes | no | no | 404 |
| Anything with a `private` note | yes | 404 | 404 | 404 |

The author must still be a member of the team.

## Main design choices

### 1. A note belongs to one team, and one query decides who sees it

Every note lives in a team and is either `team` (the default) or `private` to its author. That covers "shared amongst several small teams" without per-person permissions, which are harder to reason about and which small teams rarely need.

The rule is written once, as the `_VISIBLE_NOTES` query in `app/notes_store.py`. Reading, listing, searching, editing and deleting all start from it, so a new endpoint can't easily forget the check. Notes you can't see return 404 rather than 403, so the API doesn't confirm they exist.

**Tradeoff:** a note can't be shared with two teams or with one person outside the team.

### 2. Conflicting edits are rejected, not silently overwritten

When teammates share notes, two people will eventually edit the same one. With last-write-wins, the first person's work vanishes and nobody is told. Here each note has a version, sent as an `ETag`. `PATCH` must send it back in `If-Match`: a stale version gets `412`, a missing one gets `428`. The check and the write happen in one transaction that already holds the write lock, and a test fires eight simultaneous edits to confirm exactly one wins.

**Tradeoff:** clients have to handle a 412 by fetching the note and trying again. Real-time merging would be friendlier, but it is a much bigger system.

### 3. SQLite, with plain SQL

Several small teams produce little write traffic, and SQLite gives transactions, foreign keys and full-text search (FTS5) with no server to set up. Search stays correct through database triggers, not application code. I used SQL directly instead of an ORM because the queries that matter (visibility, search, paging) are clearer that way.

**Tradeoff:** there is one writer at a time and the service has to run on one machine. Needing a second machine would be the reason to move to Postgres. The SQL is mostly portable, but search and the migration runner would be rewritten.

## Smaller decisions

- **Nothing is lost by accident.** Deleting moves a note to the trash, and every save is kept as a full copy. Copies use more space than diffs but are much simpler to read and restore. Versions saved while a note was private stay hidden from teammates after it is shared.
- **Failed logins are limited** to 10 per 15 minutes for each email and IP address together. Limiting by email alone would let anyone lock a user out. Behind a proxy, uvicorn must be told to trust its forwarded headers, or everyone shares one address.
- **One JSON log line per request,** with an ID that is also returned as `X-Request-ID`. Search terms are never logged.
- **Opaque session tokens, not JWTs.** Logout takes effect at once. The cost is one indexed lookup per request. Only token hashes are stored.
- **Cursor paging, not offsets.** New notes don't shift later pages. A note edited while someone is paging moves to the top, so they may miss it until they refresh.
- **Search matches every word as a prefix,** and results are ordered by last update, not relevance.
- **Adding a member needs no acceptance** and tells the owner whether an email is registered. That is fine for an internal tool, but not for a public one.
- **If someone leaves a team,** their team notes stay. Their private notes there become unreachable until they are added back.

## With more time

**Add**

- Permanent deletion: emptying the trash, removing a version that holds a secret, and deleting teams. Nothing can be erased through the API today, which is the gap I would close first.
- Password reset, email invitations, and a limit on registrations.
- A cap on request size, set at a reverse proxy.

**Change**

- Give people a way to export or move their private notes before they leave a team.
- Rank search results by relevance.

**Stop doing**

- Running migrations when the app starts. It is convenient for one process, but it should be a separate deploy step once there are several.

## Layout

```
app/main.py            App factory
app/db.py              Connections, transactions, migrations
app/deps.py            Per-request database connection and current user
app/security.py        Password and token hashing
app/observability.py   Request logging and unexpected errors
app/schemas.py         Request and response bodies
app/pagination.py      Cursors
app/notes_store.py     All SQL for notes, including the access rule
app/routers/           HTTP endpoints: auth, teams, notes
app/migrations/        Numbered SQL files
tests/                 API tests against a real temporary database
.github/workflows/     Lint, tests and a container check on every push
```

## Use of AI

Built with Claude, as the challenge allows.
