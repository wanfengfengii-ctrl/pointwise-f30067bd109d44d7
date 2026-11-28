from collections.abc import Iterable
from sqlite3 import Connection


def ordered_distinct_labels(labels: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(labels))


def replace_labels(db: Connection, session_id: str, labels: Iterable[str]) -> None:
    labels = tuple(labels)
    if any(not isinstance(label, str) or not label.isprintable() for label in labels):
        raise ValueError('代号须为非空可打印文本。')
    db.execute('DELETE FROM labels WHERE session_id = ?', (session_id,))
    db.executemany(
        'INSERT INTO labels (session_id, position, label) VALUES (?, ?, ?)',
        ((session_id, position, label) for position, label in enumerate(labels, 1)),
    )


def read_labels(db: Connection, session_id: str) -> tuple[str, ...]:
    rows = db.execute('SELECT label FROM labels WHERE session_id = ? ORDER BY position', (session_id,))
    return tuple(label for (label,) in rows)
