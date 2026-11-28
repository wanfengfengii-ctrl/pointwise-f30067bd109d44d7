from collections.abc import Iterable
from dataclasses import dataclass
from sqlite3 import Connection

from lesson.photos import PhotoEntry


@dataclass(frozen=True)
class SheetPhoto:
    position: int
    photo_id: int
    reference: str


@dataclass(frozen=True)
class SheetGroup:
    position: int
    group_id: int
    label: str
    photos: tuple[SheetPhoto, ...]


@dataclass(frozen=True)
class IssuedSheet:
    id: int
    session_id: str
    groups: tuple[SheetGroup, ...]


class UnknownSheet(LookupError):
    pass


def create_sheet(
    db: Connection, session_id: str, groups: Iterable[tuple[int, str, tuple[PhotoEntry, ...]]],
) -> IssuedSheet:
    cursor = db.execute('INSERT INTO sheets (session_id) VALUES (?)', (session_id,))
    sheet_id = cursor.lastrowid
    position = 0
    for group_position, (group_id, label, photos) in enumerate(groups, 1):
        db.execute(
            'INSERT INTO sheet_groups (sheet_id, position, group_id, label) VALUES (?, ?, ?, ?)',
            (sheet_id, group_position, group_id, label),
        )
        for photo in photos:
            position += 1
            db.execute(
                'INSERT INTO sheet_photos (sheet_id, position, group_position, photo_id, reference) '
                'VALUES (?, ?, ?, ?, ?)',
                (sheet_id, position, group_position, photo.id, photo.reference),
            )
    return read_sheet(db, sheet_id)


def read_sheet(db: Connection, sheet_id: int) -> IssuedSheet:
    row = db.execute('SELECT session_id FROM sheets WHERE id = ?', (sheet_id,)).fetchone()
    if row is None:
        raise UnknownSheet(f'找不到签页 {sheet_id}。')
    photos_by_group: dict[int, list[SheetPhoto]] = {}
    photo_rows = db.execute(
        'SELECT group_position, position, photo_id, reference FROM sheet_photos '
        'WHERE sheet_id = ? ORDER BY position',
        (sheet_id,),
    )
    for group_position, position, photo_id, reference in photo_rows:
        photos_by_group.setdefault(group_position, []).append(SheetPhoto(position, photo_id, reference))
    group_rows = db.execute(
        'SELECT position, group_id, label FROM sheet_groups WHERE sheet_id = ? ORDER BY position',
        (sheet_id,),
    )
    groups = tuple(
        SheetGroup(position, group_id, label, tuple(photos_by_group.get(position, ())))
        for position, group_id, label in group_rows
    )
    return IssuedSheet(sheet_id, row[0], groups)


def list_sheet_ids(db: Connection, session_id: str) -> tuple[int, ...]:
    rows = db.execute('SELECT id FROM sheets WHERE session_id = ? ORDER BY id', (session_id,))
    return tuple(sheet_id for (sheet_id,) in rows)
