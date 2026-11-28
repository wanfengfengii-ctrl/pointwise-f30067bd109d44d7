from collections.abc import Iterable
from dataclasses import dataclass
from sqlite3 import Connection


@dataclass(frozen=True)
class ComparisonCard:
    position: int
    left_group: int
    right_group: int


def replace_cards(db: Connection, session_id: str, cards: Iterable[ComparisonCard]) -> None:
    db.execute('DELETE FROM cards WHERE session_id = ?', (session_id,))
    db.executemany(
        'INSERT INTO cards (session_id, position, left_group, right_group) VALUES (?, ?, ?, ?)',
        ((session_id, card.position, card.left_group, card.right_group) for card in cards),
    )


def read_cards(db: Connection, session_id: str) -> tuple[ComparisonCard, ...]:
    rows = db.execute(
        'SELECT position, left_group, right_group FROM cards WHERE session_id = ? ORDER BY position',
        (session_id,),
    )
    return tuple(ComparisonCard(*row) for row in rows)
