from dataclasses import dataclass
from sqlite3 import Connection


@dataclass(frozen=True)
class LessonSession:
    id: str
    title: str


class UnknownSession(LookupError):
    pass


def open_session(db: Connection, session_id: str, title: str) -> LessonSession:
    if not session_id.strip() or not session_id.isprintable() or not title.strip():
        raise ValueError('请填写有效的场号和场名。')
    created = db.execute(
        'INSERT INTO sessions (id, title) VALUES (?, ?) ON CONFLICT(id) DO NOTHING',
        (session_id, title),
    )
    if created.rowcount != 1:
        raise ValueError('该场号已经存在。')
    return LessonSession(session_id, title)


def require_session(db: Connection, session_id: str) -> LessonSession:
    row = db.execute('SELECT id, title FROM sessions WHERE id = ?', (session_id,)).fetchone()
    if row is None:
        raise UnknownSession(f'找不到场次 {session_id}。')
    return LessonSession(*row)


def list_sessions(db: Connection) -> tuple[LessonSession, ...]:
    return tuple(LessonSession(*row) for row in db.execute('SELECT id, title FROM sessions ORDER BY id'))
