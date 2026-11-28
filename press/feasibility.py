from collections.abc import Mapping

from layout.graph import ComparisonGraph


def find_extension(
    graph: ComparisonGraph, labels: tuple[str, ...], fixed: Mapping[int, str], requested: Mapping[int, str],
) -> dict[int, str] | None:
    assigned = dict(fixed)
    for group, label in requested.items():
        if group in assigned and assigned[group] != label:
            return None
        assigned[group] = label
    domain = set(labels)
    if any(group not in graph.neighbours or label not in domain for group, label in assigned.items()):
        return None
    for group, label in assigned.items():
        if any(assigned.get(neighbour) == label for neighbour in graph.neighbours[group]):
            return None

    pending = [group for group in graph.groups if group not in assigned]
    if not pending:
        return assigned

    # The stack holds each group's remaining labels in their original order.
    stack = [iter(labels)]
    while stack:
        depth = len(stack) - 1
        group = pending[depth]
        for label in stack[-1]:
            if all(assigned.get(neighbour) != label for neighbour in graph.neighbours[group]):
                assigned[group] = label
                if depth + 1 == len(pending):
                    return assigned
                stack.append(iter(labels))
                break
        else:
            stack.pop()
            if stack:
                del assigned[pending[depth - 1]]
    return None


def can_extend(
    graph: ComparisonGraph, labels: tuple[str, ...], fixed: Mapping[int, str], requested: Mapping[int, str],
) -> bool:
    return find_extension(graph, labels, fixed, requested) is not None
