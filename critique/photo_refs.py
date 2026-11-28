from dataclasses import dataclass

from press.sheets import IssuedSheet


@dataclass(frozen=True)
class PhotoOrigin:
    session_id: str
    sheet_id: int
    position: int
    group_id: int
    photo_id: int
    reference: str


class InvalidPhotoPosition(ValueError):
    pass


def resolve_photo_origin(sheet: IssuedSheet, position: int) -> PhotoOrigin:
    if type(position) is int and position > 0:
        for group in sheet.groups:
            for photo in group.photos:
                if photo.position == position:
                    return PhotoOrigin(sheet.session_id, sheet.id, position, group.group_id, photo.photo_id, photo.reference)
    raise InvalidPhotoPosition(f'签页 {sheet.id} 没有格位 {position}。')
