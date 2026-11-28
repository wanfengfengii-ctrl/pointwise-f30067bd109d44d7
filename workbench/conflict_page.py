from dataclasses import dataclass
from html import escape
from urllib.parse import urlencode

from press.issue import IssueConflict
from workbench.lesson_pages import document
from workbench.proof_page import render_selection_actions


@dataclass(frozen=True)
class ConflictContext:
    session_id: str
    result: IssueConflict


def render_conflict(context: ConflictContext) -> str:
    result = context.result
    names = {group.id: group.title for group in result.current.groups}
    originals = ''.join(
        f'<li data-group="{group_id}" data-label="{escape(label)}">'
        f'{escape(names[group_id])}（#{group_id}）＝{escape(label)}</li>'
        for group_id, label in result.original
    )
    prepare = '/prepare?' + urlencode({'session': context.session_id})
    return document(
        '原选无法签发',
        '<p>原选无法在当前编排中兑现。没有生成签页。</p>'
        f'<h2>你提交的原选</h2><ul id="original-choice">{originals}</ul>'
        f'<h2>第 {result.revision} 版的选法</h2>'
        f'{render_selection_actions(context.session_id, result.current)}'
        f'<p><a href="{escape(prepare)}">返回本场备课</a></p>',
    )
