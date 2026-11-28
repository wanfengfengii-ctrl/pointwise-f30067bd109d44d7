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
