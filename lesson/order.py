from collections.abc import Iterable
from sqlite3 import Connection

from lesson.groups import list_groups, require_groups
from lesson.photos import PhotoEntry, read_group_photos


class InvalidPhotoOrder(ValueError):
    pass


def ordered_group_photos(db: Connection, session_id: str, group_id: int) -> tuple[PhotoEntry, ...]:
    require_groups(list_groups(db, session_id), (group_id,))
    return read_group_photos(db, group_id)


def confirm_photo_order(
    db: Connection, session_id: str, group_id: int, ordered_ids: Iterable[int],
) -> tuple[PhotoEntry, ...]:
    current = ordered_group_photos(db, session_id, group_id)
    requested = tuple(ordered_ids)
    existing = tuple(photo.id for photo in current)
    if (len(requested) != len(existing) or any(type(item) is not int for item in requested)
            or set(requested) != set(existing)):
        raise InvalidPhotoOrder('请按新顺序填写本组的全部照片登记号，每个只填一次。')
    if requested == existing:
        return current
    # Vacate the live positions before filling them in the new order.
    db.execute('UPDATE photos SET position = position + ? WHERE group_id = ?', (len(existing), group_id))
    db.executemany(
        'UPDATE photos SET position = ? WHERE group_id = ? AND id = ?',
        ((position, group_id, photo_id) for position, photo_id in enumerate(requested, 1)),
    )
    return read_group_photos(db, group_id)
