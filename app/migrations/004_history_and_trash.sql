ALTER TABLE notes ADD COLUMN deleted_at TEXT;

-- Every saved state of a note, including the current one. Visibility is kept so
-- that sharing a note later doesn't reveal drafts written while it was private.
CREATE TABLE note_versions (
    note_id    INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
    version    INTEGER NOT NULL,
    title      TEXT NOT NULL,
    body       TEXT NOT NULL,
    tags       TEXT NOT NULL,  -- JSON array
    visibility TEXT NOT NULL,
    edited_by  INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL,
    PRIMARY KEY (note_id, version)
);

-- Notes written before this migration start their history at the current version.
INSERT INTO note_versions
SELECT id, version, title, body,
       (SELECT json_group_array(tag) FROM
           (SELECT tag FROM note_tags WHERE note_id = notes.id ORDER BY tag)),
       visibility, updated_by, updated_at
FROM notes;
