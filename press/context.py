from dataclasses import dataclass
from sqlite3 import Connection

from layout.graph import ComparisonGraph, build_comparison_graph
from layout.labels import ordered_distinct_labels
from layout.revisions import LayoutRevision, read_layout
from lesson.groups import PhotoGroup, list_groups
from lesson.session import LessonSession, require_session
from press.bindings import read_bindings


@dataclass(frozen=True)
class PressContext:
    session: LessonSession
    groups: tuple[PhotoGroup, ...]
    layout: LayoutRevision
    graph: ComparisonGraph
    labels: tuple[str, ...]
    fixed: dict[int, str]


def load_press_context(db: Connection, session_id: str) -> PressContext:
    session = require_session(db, session_id)
    groups = list_groups(db, session_id)
    layout = read_layout(db, session_id)
    graph = build_comparison_graph((group.id for group in groups), layout.cards)
    return PressContext(
        session, groups, layout, graph, ordered_distinct_labels(layout.labels), read_bindings(db, session_id),
    )
