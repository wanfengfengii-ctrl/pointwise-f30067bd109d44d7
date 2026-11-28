from collections.abc import Iterable
from dataclasses import dataclass

from layout.cards import ComparisonCard


@dataclass(frozen=True)
class ComparisonGraph:
    groups: tuple[int, ...]
    neighbours: dict[int, frozenset[int]]


def build_comparison_graph(group_ids: Iterable[int], cards: Iterable[ComparisonCard]) -> ComparisonGraph:
    groups = tuple(group_ids)
    neighbours = {group_id: set() for group_id in groups}
    for card in cards:
        neighbours[card.left_group].add(card.right_group)
        neighbours[card.right_group].add(card.left_group)
    return ComparisonGraph(groups, {group_id: frozenset(links) for group_id, links in neighbours.items()})
