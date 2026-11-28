from collections.abc import Iterable

from layout.cards import ComparisonCard
from lesson.groups import PhotoGroup, UnknownGroup, require_groups


class InvalidComparisonCard(ValueError):
    pass


def validate_cards(
    groups: Iterable[PhotoGroup], pairs: Iterable[Iterable[int]],
) -> tuple[ComparisonCard, ...]:
    groups = tuple(groups)
    cards = []
    for position, pair in enumerate(pairs, 1):
        try:
            endpoints = tuple(pair)
        except TypeError as exc:
            raise InvalidComparisonCard(f'卡 {position} 须填写两个组号。') from exc
        if len(endpoints) != 2 or endpoints[0] == endpoints[1]:
            raise InvalidComparisonCard(f'卡 {position} 须填写两个不同的组号。')
        try:
            left, right = require_groups(groups, endpoints)
        except UnknownGroup as exc:
            raise InvalidComparisonCard(f'卡 {position} 的两个组须属于本场。') from exc
        cards.append(ComparisonCard(position, left.id, right.id))
    return tuple(cards)
