from collections.abc import Iterable
from dataclasses import dataclass
from sqlite3 import Connection

from lesson.catalog import PhotoCatalog


@dataclass(frozen=True)
class PhotoEntry:
    id: int
    group_id: int
    position: int
    reference: str


def prepare_photos(catalog: PhotoCatalog, references: Iterable[str]) -> tuple[str, ...]:
    resolved = tuple(catalog.resolve(reference) for reference in references)
    if not resolved:
        raise ValueError('每组至少登记一张照片。')
    return resolved


def insert_group_photos(db: Connection, group_id: int, references: Iterable[str]) -> None:
    db.executemany(
        'INSERT INTO photos (group_id, position, reference) VALUES (?, ?, ?)',
        ((group_id, position, reference) for position, reference in enumerate(references, 1)),
    )


def read_group_photos(db: Connection, group_id: int) -> tuple[PhotoEntry, ...]:
    rows = db.execute(
        'SELECT id, group_id, position, reference FROM photos WHERE group_id = ? ORDER BY position',
        (group_id,),
    )
    return tuple(PhotoEntry(*row) for row in rows)
