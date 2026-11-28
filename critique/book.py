from collections.abc import Iterable
from dataclasses import dataclass
from sqlite3 import Connection

from critique.notes import CritiqueNote


@dataclass(frozen=True)
class CritiqueBook:
    id: int
    session_id: str
    notes: tuple[CritiqueNote, ...]


class UnknownBook(LookupError):
    pass


def save_book(db: Connection, session_id: str, notes: Iterable[CritiqueNote]) -> CritiqueBook:
    cursor = db.execute('INSERT INTO books (session_id) VALUES (?)', (session_id,))
    book_id = cursor.lastrowid
    db.executemany(
        'INSERT INTO book_notes '
        '(book_id, ordinal, note_id, sheet_id, position, group_id, photo_id, reference, body) '
        'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
        (
            (book_id, ordinal, note.id, note.sheet_id, note.position, note.group_id, note.photo_id,
             note.reference, note.body)
            for ordinal, note in enumerate(notes, 1)
        ),
    )
    return read_book(db, book_id)


def read_book(db: Connection, book_id: int) -> CritiqueBook:
    row = db.execute('SELECT session_id FROM books WHERE id = ?', (book_id,)).fetchone()
    if row is None:
        raise UnknownBook(f'找不到讲评册 {book_id}。')
    session_id = row[0]
    rows = db.execute(
        'SELECT note_id, sheet_id, position, group_id, photo_id, reference, body '
        'FROM book_notes WHERE book_id = ? ORDER BY ordinal',
        (book_id,),
    )
    notes = tuple(CritiqueNote(note_id, session_id, *fields) for note_id, *fields in rows)
    return CritiqueBook(book_id, session_id, notes)


def find_session_book(db: Connection, session_id: str) -> CritiqueBook | None:
    row = db.execute('SELECT id FROM books WHERE session_id = ?', (session_id,)).fetchone()
    return read_book(db, row[0]) if row is not None else None
