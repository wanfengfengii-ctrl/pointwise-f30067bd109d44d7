CREATE TABLE IF NOT EXISTS initialization (
    id INTEGER PRIMARY KEY CHECK (id = 1)
);
CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY NOT NULL,
    title TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS photo_groups (
    id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id),
    position INTEGER NOT NULL CHECK (position > 0),
    title TEXT NOT NULL,
    UNIQUE (session_id, position),
    UNIQUE (session_id, id)
);
CREATE TABLE IF NOT EXISTS photos (
    id INTEGER PRIMARY KEY,
    group_id INTEGER NOT NULL REFERENCES photo_groups(id),
    position INTEGER NOT NULL CHECK (position > 0),
    reference TEXT NOT NULL,
    UNIQUE (group_id, position)
);
CREATE TABLE IF NOT EXISTS cards (
    session_id TEXT NOT NULL REFERENCES sessions(id),
    position INTEGER NOT NULL CHECK (position > 0),
    left_group INTEGER NOT NULL,
    right_group INTEGER NOT NULL CHECK (right_group <> left_group),
    PRIMARY KEY (session_id, position),
    FOREIGN KEY (session_id, left_group) REFERENCES photo_groups(session_id, id),
    FOREIGN KEY (session_id, right_group) REFERENCES photo_groups(session_id, id)
);
CREATE TABLE IF NOT EXISTS labels (
    session_id TEXT NOT NULL REFERENCES sessions(id),
    position INTEGER NOT NULL CHECK (position > 0),
    label TEXT NOT NULL,
    PRIMARY KEY (session_id, position)
);
CREATE TABLE IF NOT EXISTS bindings (
    session_id TEXT NOT NULL,
    group_id INTEGER NOT NULL,
    label TEXT NOT NULL,
    PRIMARY KEY (session_id, group_id),
    FOREIGN KEY (session_id, group_id) REFERENCES photo_groups(session_id, id)
);
CREATE TABLE IF NOT EXISTS sheets (
    id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id)
);
CREATE TABLE IF NOT EXISTS sheet_groups (
    sheet_id INTEGER NOT NULL REFERENCES sheets(id),
    position INTEGER NOT NULL CHECK (position > 0),
    group_id INTEGER NOT NULL REFERENCES photo_groups(id),
    label TEXT NOT NULL,
    PRIMARY KEY (sheet_id, position),
    UNIQUE (sheet_id, group_id)
);
CREATE TABLE IF NOT EXISTS sheet_photos (
    sheet_id INTEGER NOT NULL,
    position INTEGER NOT NULL CHECK (position > 0),
    group_position INTEGER NOT NULL,
    photo_id INTEGER NOT NULL REFERENCES photos(id),
    reference TEXT NOT NULL,
    PRIMARY KEY (sheet_id, position),
    FOREIGN KEY (sheet_id, group_position) REFERENCES sheet_groups(sheet_id, position)
);
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id),
    sheet_id INTEGER NOT NULL,
    position INTEGER NOT NULL,
    group_id INTEGER NOT NULL REFERENCES photo_groups(id),
    photo_id INTEGER NOT NULL REFERENCES photos(id),
    reference TEXT NOT NULL,
    body TEXT NOT NULL,
    FOREIGN KEY (sheet_id, position) REFERENCES sheet_photos(sheet_id, position)
);
CREATE INDEX IF NOT EXISTS notes_by_sheet ON notes(sheet_id, id);
CREATE INDEX IF NOT EXISTS notes_by_session ON notes(session_id, id);
CREATE TABLE IF NOT EXISTS books (
    id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL UNIQUE REFERENCES sessions(id)
);
CREATE TABLE IF NOT EXISTS book_notes (
    book_id INTEGER NOT NULL REFERENCES books(id),
    ordinal INTEGER NOT NULL CHECK (ordinal > 0),
    note_id INTEGER NOT NULL,
    sheet_id INTEGER NOT NULL,
    position INTEGER NOT NULL,
    group_id INTEGER NOT NULL,
    photo_id INTEGER NOT NULL,
    reference TEXT NOT NULL,
    body TEXT NOT NULL,
    PRIMARY KEY (book_id, ordinal)
);

-- 对照讲评：教师台台账
CREATE TABLE IF NOT EXISTS contrast_sheets (
    id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES sessions(id),
    sheet_id INTEGER NOT NULL REFERENCES sheets(id),
    positions INTEGER NOT NULL CHECK (positions > 0),
    UNIQUE (session_id, sheet_id)
);
CREATE TABLE IF NOT EXISTS contrast_grants (
    id INTEGER PRIMARY KEY,
    contrast_sheet_id INTEGER NOT NULL REFERENCES contrast_sheets(id),
    desk TEXT NOT NULL CHECK (desk IN ('A', 'B')),
    grant_no INTEGER NOT NULL CHECK (grant_no > 0),
    origin TEXT NOT NULL CHECK (origin IN ('initial', 'regrant')),
    finished INTEGER NOT NULL DEFAULT 0 CHECK (finished IN (0, 1)),
    UNIQUE (contrast_sheet_id, desk, grant_no)
);
CREATE TABLE IF NOT EXISTS contrast_grant_amounts (
    grant_id INTEGER NOT NULL REFERENCES contrast_grants(id),
    position INTEGER NOT NULL CHECK (position > 0),
    total INTEGER NOT NULL CHECK (total >= 0),
    amount INTEGER NOT NULL CHECK (amount >= 0),
    remaining INTEGER CHECK (remaining IS NULL OR remaining >= 0),
    PRIMARY KEY (grant_id, position)
);
CREATE TABLE IF NOT EXISTS contrast_packets (
    natural_key TEXT PRIMARY KEY,
    hash TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    body BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS contrast_notes (
    id INTEGER PRIMARY KEY,
    contrast_sheet_id INTEGER NOT NULL REFERENCES contrast_sheets(id),
    desk TEXT NOT NULL CHECK (desk IN ('A', 'B')),
    request_no INTEGER NOT NULL CHECK (request_no > 0),
    left_position INTEGER NOT NULL CHECK (left_position > 0),
    right_position INTEGER NOT NULL CHECK (right_position > 0),
    left_group_id INTEGER NOT NULL,
    left_photo_id INTEGER NOT NULL,
    left_reference TEXT NOT NULL,
    right_group_id INTEGER NOT NULL,
    right_photo_id INTEGER NOT NULL,
    right_reference TEXT NOT NULL,
    body TEXT NOT NULL,
    UNIQUE (contrast_sheet_id, desk, request_no)
);
CREATE TABLE IF NOT EXISTS contrast_note_grants (
    note_id INTEGER NOT NULL REFERENCES contrast_notes(id),
    side TEXT NOT NULL CHECK (side IN ('L', 'R')),
    grant_id INTEGER NOT NULL REFERENCES contrast_grants(id),
    position INTEGER NOT NULL CHECK (position > 0),
    PRIMARY KEY (note_id, side)
);
CREATE TABLE IF NOT EXISTS contrast_book_notes (
    book_id INTEGER NOT NULL REFERENCES books(id),
    ordinal INTEGER NOT NULL CHECK (ordinal > 0),
    desk TEXT NOT NULL,
    request_no INTEGER NOT NULL,
    sheet_id INTEGER NOT NULL,
    left_position INTEGER NOT NULL,
    right_position INTEGER NOT NULL,
    left_group_id INTEGER NOT NULL,
    left_photo_id INTEGER NOT NULL,
    left_reference TEXT NOT NULL,
    right_group_id INTEGER NOT NULL,
    right_photo_id INTEGER NOT NULL,
    right_reference TEXT NOT NULL,
    body TEXT NOT NULL,
    PRIMARY KEY (book_id, ordinal)
);

-- 对照讲评：讲评桌台账
CREATE TABLE IF NOT EXISTS desk_identity (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    desk TEXT NOT NULL CHECK (desk IN ('A', 'B'))
);
CREATE TABLE IF NOT EXISTS desk_grants (
    id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL,
    sheet_id INTEGER NOT NULL,
    grant_no INTEGER NOT NULL CHECK (grant_no > 0),
    origin TEXT NOT NULL CHECK (origin IN ('initial', 'regrant')),
    finished INTEGER NOT NULL DEFAULT 0 CHECK (finished IN (0, 1)),
    UNIQUE (session_id, sheet_id, grant_no)
);
CREATE TABLE IF NOT EXISTS desk_grant_amounts (
    grant_id INTEGER NOT NULL REFERENCES desk_grants(id),
    position INTEGER NOT NULL CHECK (position > 0),
    amount INTEGER NOT NULL CHECK (amount >= 0),
    PRIMARY KEY (grant_id, position)
);
CREATE TABLE IF NOT EXISTS desk_sheet_positions (
    session_id TEXT NOT NULL,
    sheet_id INTEGER NOT NULL,
    position INTEGER NOT NULL CHECK (position > 0),
    group_id INTEGER NOT NULL,
    photo_id INTEGER NOT NULL,
    reference TEXT NOT NULL,
    PRIMARY KEY (session_id, sheet_id, position)
);
CREATE TABLE IF NOT EXISTS desk_notes (
    id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL,
    sheet_id INTEGER NOT NULL,
    request_no INTEGER NOT NULL CHECK (request_no > 0),
    left_position INTEGER NOT NULL CHECK (left_position > 0),
    right_position INTEGER NOT NULL CHECK (right_position > 0),
    body TEXT NOT NULL,
    packet BLOB NOT NULL,
    UNIQUE (session_id, sheet_id, request_no)
);
CREATE TABLE IF NOT EXISTS desk_note_shares (
    note_id INTEGER NOT NULL REFERENCES desk_notes(id),
    grant_id INTEGER NOT NULL REFERENCES desk_grants(id),
    side TEXT NOT NULL CHECK (side IN ('L', 'R')),
    position INTEGER NOT NULL CHECK (position > 0),
    PRIMARY KEY (note_id, side)
);
CREATE TABLE IF NOT EXISTS desk_finishes (
    grant_id INTEGER PRIMARY KEY REFERENCES desk_grants(id),
    packet BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS desk_packets (
    hash TEXT PRIMARY KEY,
    grant_id INTEGER NOT NULL REFERENCES desk_grants(id),
    body BLOB NOT NULL
);
