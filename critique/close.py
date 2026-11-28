from sqlite3 import Connection

from critique.book import CritiqueBook, find_session_book, read_book, save_book
from critique.notes import read_session_notes
from lesson.session import require_session


def close_session(db: Connection, session_id: str) -> CritiqueBook:
    owns_transaction = not db.in_transaction
    if owns_transaction:
        db.execute('BEGIN IMMEDIATE')
    require_session(db, session_id)
    existing = find_session_book(db, session_id)
    if existing is not None:
        result = existing
    else:
        result = save_book(db, session_id, read_session_notes(db, session_id))
    if owns_transaction:
        db.commit()
    return result


def read_closeout(db: Connection, book_id: int) -> CritiqueBook:
    return read_book(db, book_id)
