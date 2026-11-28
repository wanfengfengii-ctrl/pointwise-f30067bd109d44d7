from collections.abc import Iterable
from dataclasses import dataclass
from sqlite3 import Connection

from lesson.groups import require_groups
from lesson.order import ordered_group_photos
from press.bindings import record_bindings
from press.context import load_press_context
from press.feasibility import can_extend
from press.options import ProofOptions, available_options
from press.sheets import IssuedSheet, create_sheet


@dataclass(frozen=True)
class IssueSuccess:
    sheet: IssuedSheet


@dataclass(frozen=True)
class IssueConflict:
    original: tuple[tuple[int, str], ...]
    current: ProofOptions
    revision: int


def issue_selection(
    db: Connection, session_id: str, selection: Iterable[tuple[int, str]],
) -> IssueSuccess | IssueConflict:
    original = tuple(selection)
    requested = dict(original)
    if not original or len(requested) != len(original):
        raise ValueError('请为每个待签组提交一个代号。')
    if any(not isinstance(label, str) or not label.isprintable() for label in requested.values()):
        raise ValueError('代号须为非空可打印文本。')

    with db:
        db.execute('BEGIN IMMEDIATE')
        context = load_press_context(db, session_id)
        groups = require_groups(context.groups, requested)
        if not can_extend(context.graph, context.labels, context.fixed, requested):
            return IssueConflict(original, available_options(context, requested), context.layout.number)

        display = [
            (group.id, requested[group.id], ordered_group_photos(db, session_id, group.id))
            for group in groups
        ]
        record_bindings(db, session_id, requested)
        return IssueSuccess(create_sheet(db, session_id, display))
