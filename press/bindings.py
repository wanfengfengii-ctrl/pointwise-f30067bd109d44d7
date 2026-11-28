from collections.abc import Mapping
from sqlite3 import Connection


def read_bindings(db: Connection, session_id: str) -> dict[int, str]:
    return dict(db.execute('SELECT group_id, label FROM bindings WHERE session_id = ?', (session_id,)))


def record_bindings(db: Connection, session_id: str, choices: Mapping[int, str]) -> None:
    current = read_bindings(db, session_id)
    if any(group in current and current[group] != label for group, label in choices.items()):
        raise ValueError('照片组已有不同的正式代号。')
    db.executemany(
        'INSERT INTO bindings (session_id, group_id, label) VALUES (?, ?, ?)',
        ((session_id, group, label) for group, label in choices.items() if group not in current),
    )
