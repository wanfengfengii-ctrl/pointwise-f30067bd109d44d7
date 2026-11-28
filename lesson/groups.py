from collections.abc import Iterable
from dataclasses import dataclass
from sqlite3 import Connection

from lesson.catalog import PhotoCatalog
from lesson.photos import insert_group_photos, prepare_photos
from lesson.session import require_session


@dataclass(frozen=True)
class PhotoGroup:
    id: int
    session_id: str
    position: int
    title: str


class UnknownGroup(LookupError):
    pass


def register_group(
    db: Connection, catalog: PhotoCatalog, session_id: str, title: str, references: Iterable[str],
) -> PhotoGroup:
    require_session(db, session_id)
    if not title.strip():
        raise ValueError('请填写照片组名。')
    resolved = prepare_photos(catalog, references)
    (position,) = db.execute(
        'SELECT COALESCE(MAX(position), 0) + 1 FROM photo_groups WHERE session_id = ?',
        (session_id,),
    ).fetchone()
    cursor = db.execute(
        'INSERT INTO photo_groups (session_id, position, title) VALUES (?, ?, ?)',
        (session_id, position, title),
    )
    group = PhotoGroup(cursor.lastrowid, session_id, position, title)
    insert_group_photos(db, group.id, resolved)
    return group


def list_groups(db: Connection, session_id: str) -> tuple[PhotoGroup, ...]:
    require_session(db, session_id)
    rows = db.execute(
        'SELECT id, session_id, position, title FROM photo_groups WHERE session_id = ? ORDER BY position',
        (session_id,),
    )
    return tuple(PhotoGroup(*row) for row in rows)


def require_groups(groups: Iterable[PhotoGroup], group_ids: Iterable[int]) -> tuple[PhotoGroup, ...]:
    by_id = {group.id: group for group in groups}
    result = []
    for group_id in group_ids:
        if type(group_id) is not int or group_id not in by_id:
            raise UnknownGroup(f'本场找不到照片组 {group_id}。')
        result.append(by_id[group_id])
    return tuple(result)
