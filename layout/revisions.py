from collections.abc import Iterable
from dataclasses import dataclass
from sqlite3 import Connection

from layout.cards import ComparisonCard, read_cards, replace_cards
from layout.checks import validate_cards
from layout.labels import read_labels, replace_labels
from lesson.groups import list_groups
from lesson.session import require_session


@dataclass(frozen=True)
class LayoutRevision:
    session_id: str
    number: int
    cards: tuple[ComparisonCard, ...]
    labels: tuple[str, ...]


def save_layout(
    db: Connection, session_id: str, pairs: Iterable[Iterable[int]], labels: Iterable[str],
) -> LayoutRevision:
    cards = validate_cards(list_groups(db, session_id), pairs)
    replace_labels(db, session_id, labels)
    replace_cards(db, session_id, cards)
    db.execute('UPDATE sessions SET revision = revision + 1 WHERE id = ?', (session_id,))
    return read_layout(db, session_id)


def read_layout(db: Connection, session_id: str) -> LayoutRevision:
    require_session(db, session_id)
    (number,) = db.execute('SELECT revision FROM sessions WHERE id = ?', (session_id,)).fetchone()
    return LayoutRevision(session_id, number, read_cards(db, session_id), read_labels(db, session_id))
