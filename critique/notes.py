from dataclasses import dataclass
from sqlite3 import Connection

from critique.photo_refs import resolve_photo_origin
from lesson.session import require_session
from press.sheets import read_sheet


@dataclass(frozen=True)
class CritiqueNote:
    id: int
    session_id: str
    sheet_id: int
    position: int
    group_id: int
    photo_id: int
    reference: str
    body: str


def record_note(db: Connection, sheet_id: int, position: int, body: str) -> CritiqueNote:
    if not body.strip():
        raise ValueError('请填写评语。')
    origin = resolve_photo_origin(read_sheet(db, sheet_id), position)
    fields = (
        origin.session_id, origin.sheet_id, origin.position, origin.group_id, origin.photo_id,
        origin.reference, body,
    )
    cursor = db.execute(
        'INSERT INTO notes (session_id, sheet_id, position, group_id, photo_id, reference, body) '
        'VALUES (?, ?, ?, ?, ?, ?, ?)',
        fields,
    )
    return CritiqueNote(cursor.lastrowid, *fields)


def _select_notes(db: Connection, *, session_id: str | None = None, sheet_id: int | None = None):
    query = 'SELECT id, session_id, sheet_id, position, group_id, photo_id, reference, body FROM notes'
    if session_id is not None:
        rows = db.execute(query + ' WHERE session_id = ? ORDER BY id', (session_id,))
    else:
        rows = db.execute(query + ' WHERE sheet_id = ? ORDER BY id', (sheet_id,))
    return tuple(CritiqueNote(*row) for row in rows)


def read_page_notes(db: Connection, sheet_id: int) -> tuple[CritiqueNote, ...]:
    read_sheet(db, sheet_id)
    return _select_notes(db, sheet_id=sheet_id)


def read_session_notes(db: Connection, session_id: str) -> tuple[CritiqueNote, ...]:
    require_session(db, session_id)
    return _select_notes(db, session_id=session_id)
