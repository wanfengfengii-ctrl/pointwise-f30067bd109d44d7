from collections.abc import Iterable
from dataclasses import dataclass
from itertools import product

from lesson.groups import PhotoGroup, require_groups
from press.context import PressContext
from press.feasibility import can_extend


@dataclass(frozen=True)
class JointOption:
    labels: tuple[str, ...]


@dataclass(frozen=True)
class ProofOptions:
    groups: tuple[PhotoGroup, ...]
    choices: tuple[JointOption, ...]
    layout_possible: bool


def layout_is_possible(context: PressContext) -> bool:
    return can_extend(context.graph, context.labels, context.fixed, {})


def available_options(context: PressContext, group_ids: Iterable[int]) -> ProofOptions:
    ordered_ids = tuple(group_ids)
    if len(set(ordered_ids)) != len(ordered_ids):
        raise ValueError('同一个照片组只能在本次选签中出现一次。')
    groups = require_groups(context.groups, ordered_ids)
    possible = layout_is_possible(context)
    if not possible or not groups:
        return ProofOptions(groups, (), possible)

    domains = [
        (context.fixed[group_id],) if group_id in context.fixed else context.labels
        for group_id in ordered_ids
    ]
    choices = []
    for labels in product(*domains):
        requested = dict(zip(ordered_ids, labels, strict=True))
        if can_extend(context.graph, context.labels, context.fixed, requested):
            choices.append(JointOption(labels))
    return ProofOptions(groups, tuple(choices), possible)
