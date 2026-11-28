from html import escape
from urllib.parse import urlencode

from press.options import ProofOptions
from workbench.forms import sign_fields
from workbench.lesson_pages import document


def render_selection_actions(session_id: str, options: ProofOptions, selected: tuple[str, ...] = ()) -> str:
    if not options.layout_possible:
        return '<p id="availability">当前编排无解。</p>'
    if not options.groups:
        return '<p id="availability">请先在备课页选择要领号的照片组。</p>'

    actions = []
    for option in options.choices:
        group_ids = tuple(group.id for group in options.groups)
        fields = sign_fields(session_id, zip(group_ids, option.labels, strict=True))
        inputs = ''.join(
            f'<input type="hidden" name="{name}" value="{escape(value)}">' for name, value in fields
        )
        display = '，'.join(
            f'{escape(group.title)}（#{group.id}）＝{escape(label)}'
            for group, label in zip(options.groups, option.labels, strict=True)
        )
        current = ' <strong>当前选择</strong>' if option.labels == selected else ''
        actions.append(
            f'<li><form action="/sign" method="post">{inputs}'
            f'<button type="submit">签发 {display}</button>{current}</form></li>'
        )
    return '<ul id="sign-actions">' + ''.join(actions) + '</ul>'


def render_preview(
    session_id: str, revision: int, options: ProofOptions, selected: tuple[str, ...] = (),
) -> str:
    prepare = '/prepare?' + urlencode({'session': session_id})
    return document(
        '匿名校样',
        f'<p>编排第 {revision} 版</p>{render_selection_actions(session_id, options, selected)}'
        f'<p><a href="{escape(prepare)}">返回本场备课</a></p>',
    )
