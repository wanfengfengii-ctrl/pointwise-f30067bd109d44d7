from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from urllib.parse import parse_qs


@dataclass(frozen=True)
class SelectionRequest:
    session_id: str
    group_ids: tuple[int, ...]
    labels: tuple[str, ...] = ()

    def pairs(self) -> tuple[tuple[int, str], ...]:
        return tuple(zip(self.group_ids, self.labels, strict=True))


class InvalidSelectionForm(ValueError):
    pass


def read_fields(encoded: str) -> dict[str, list[str]]:
    try:
        return parse_qs(encoded, keep_blank_values=True, strict_parsing=True, errors='strict')
    except ValueError as exc:
        raise InvalidSelectionForm('表单编码无效。') from exc


def field(fields: Mapping[str, list[str]], name: str, *, allow_empty: bool = False) -> str:
    values = fields.get(name, [])
    if len(values) != 1 or (not allow_empty and not values[0]):
        raise InvalidSelectionForm(f'请填写一次字段 {name}。')
    return values[0]


def integer(text: str) -> int:
    if not text.isascii() or not text.isdecimal():
        raise InvalidSelectionForm('编号或格位须为整数。')
    try:
        number = int(text)
    except ValueError as exc:
        raise InvalidSelectionForm('编号或格位超出范围。') from exc
    if number > 2**63 - 1:
        raise InvalidSelectionForm('编号或格位超出范围。')
    return number


def parse_preview_form(fields: Mapping[str, list[str]]) -> SelectionRequest:
    session_id = field(fields, 'session')
    group_ids = tuple(integer(value) for value in fields.get('group', ()))
    labels = tuple(fields.get('label', ()))
    if len(set(group_ids)) != len(group_ids):
        raise InvalidSelectionForm('同一个照片组只能选一次。')
    if labels and (len(labels) != len(group_ids) or any(not label.isprintable() for label in labels)):
        raise InvalidSelectionForm('照片组和代号须逐项对应。')
    return SelectionRequest(session_id, group_ids, labels)


def parse_sign_form(fields: Mapping[str, list[str]]) -> SelectionRequest:
    request = parse_preview_form(fields)
    if not request.group_ids or not request.labels:
        raise InvalidSelectionForm('请选择要签发的照片组及完整代号。')
    return request


def sign_fields(session_id: str, selection: Iterable[tuple[int, str]]) -> tuple[tuple[str, str], ...]:
    fields = [('session', session_id)]
    for group_id, label in selection:
        fields.extend((('group', str(group_id)), ('label', label)))
    return tuple(fields)
