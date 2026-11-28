"""教师台与讲评桌的对照讲评网页。"""
from html import escape
from urllib.parse import urlencode

from contrast.desk import DeskGrant, DeskNote
from contrast.teacher import ContrastSheetRecord, GrantRecord, regrantable
from workbench.lesson_pages import document


def _amount_line(amounts) -> str:
    return ' '.join(str(item.amount) for item in sorted(amounts, key=lambda item: item.position))


def _grant_row(record: ContrastSheetRecord, grant: GrantRecord) -> str:
    remaining_text = '—'
    if grant.finished:
        remaining_text = ' '.join(
            str(item.remaining) for item in sorted(grant.amounts, key=lambda item: item.position)
        )
    key = f'grant:{record.session_id}:{record.sheet_id}:{grant.desk}:{grant.grant_no}'
    download = '/contrast/download?' + urlencode({'key': key})
    status = '已结束' if grant.finished else '待结束'
    return (
        f'<li data-grant="{escape(grant.desk)}-{grant.grant_no}">'
        f'{escape(grant.desk)} 桌第 {grant.grant_no} 拨（{escape(grant.origin)}）· {status} · '
        f'额度 <span data-amounts>{escape(_amount_line(grant.amounts))}</span> · '
        f'余量 <span data-remaining>{escape(remaining_text)}</span> · '
        f'<a href="{escape(download)}">下载拨件</a></li>'
    )


def render_contrast_page(
    session_id: str,
    records: tuple[ContrastSheetRecord, ...],
    sheets: tuple[int, ...],
    *,
    message: str | None = None,
) -> str:
    sections = []
    if message:
        sections.append(f'<p class="notice">{escape(message)}</p>')
    options = ''.join(f'<option value="{sheet}">签页 {sheet}</option>' for sheet in sheets)
    enable_form = f'''
<form method="post" action="/contrast/enable">
<input type="hidden" name="session" value="{escape(session_id)}">
<label>办理签页 <select name="sheet">{options}</select></label>
<label>各格总额（空格分隔） <input type="text" name="total" required></label>
<label>甲桌初拨 <input type="text" name="a" required></label>
<label>乙桌初拨 <input type="text" name="b" required></label>
<button>启用并初拨</button>
</form>'''
    sections.append(f'<section><h2>启用对照讲评</h2>{enable_form}</section>')

    for record in records:
        grants = ''.join(_grant_row(record, grant) for grant in record.grants)
        note_rows = ''.join(
            f'<li data-note="{escape(note.desk)}-{note.request_no}">{escape(note.desk)} 桌办理号 '
            f'{note.request_no}：第 {note.left_position}、{note.right_position} 格 · '
            f'原片 {escape(note.left_reference)} / {escape(note.right_reference)} · '
            f'<blockquote>{escape(note.body)}</blockquote></li>'
            for note in record.notes
        )
        available = regrantable(record)
        if available:
            available_text = ' '.join(str(available[pos]) for pos in sorted(available))
        else:
            available_text = '甲桌初拨尚未结束归还'
        regrant_form = f'''
<form method="post" action="/contrast/regrant">
<input type="hidden" name="session" value="{escape(session_id)}">
<input type="hidden" name="sheet" value="{record.sheet_id}">
<label>向乙再拨额度（按原格位） <input type="text" name="amounts" required></label>
<button>办理再拨</button>
</form>
<p>当前可再拨量：<span data-regrantable>{escape(available_text)}</span></p>'''
        import_form = '''
<form method="post" action="/contrast/import" enctype="multipart/form-data">
<input type="hidden" name="session" value="''' + escape(session_id) + '''">
<label>导入评语件或结束归还件 <input type="file" name="packet" required></label>
<button>导入来件</button>
</form>'''
        sections.append(f'''
<section><h2>签页 {record.sheet_id} 的对照办理</h2>
<ul>{grants}</ul>
<h3>已核评语</h3><ul>{note_rows or "<li>暂无</li>"}</ul>
<h3>再拨</h3>{regrant_form}
<h3>来件导入</h3>{import_form}
</section>''')
    return document(f'对照讲评 · {session_id}', ''.join(sections))


def _desk_grant_line(db, grant: DeskGrant) -> str:
    from contrast.desk import grant_remaining

    remaining = grant_remaining(db, grant)
    positions = sorted(grant.amounts)
    amounts = ' '.join(str(grant.amounts[pos]) for pos in positions)
    remaining_text = ' '.join(str(remaining[pos]) for pos in positions)
    status = '已结束' if grant.finished else '未结束'
    download = '/desk/download?' + urlencode({'kind': 'grant', 'grant': grant.grant_no})
    finish_link = ''
    if grant.finished:
        finish_link = ' · <a href="{0}">下载归还件</a>'.format(
            '/desk/download?' + urlencode({'kind': 'finish', 'grant': grant.grant_no}),
        )
    return (
        f'<li data-grant="{grant.grant_no}">第 {grant.grant_no} 拨（{escape(grant.origin)}）· {status} · '
        f'额度 <span data-amounts>{amounts}</span> · 余量 <span data-remaining>{remaining_text}</span> · '
        f'<a href="{escape(download)}">拨件原件</a>{finish_link}</li>'
    )


def render_desk_page(db, desk: str) -> str:
    from contrast.desk import desk_remaining, list_grants, list_notes, list_sheets

    sections = []
    import_form = '''
<form method="post" action="/desk/import" enctype="multipart/form-data">
<label>导入给本桌的拨件 <input type="file" name="packet" required></label>
<button>领取分拨</button>
</form>'''
    sections.append(f'<section><h2>{escape(desk)} 桌办理台</h2>{import_form}</section>')
    for session_id, sheet_id in list_sheets(db):
        grants = list_grants(db, session_id, sheet_id)
        remaining = desk_remaining(db, session_id, sheet_id)
        remaining_text = ' '.join(
            f'{position}:{remaining[position]}' for position in sorted(remaining)
        )
        grant_rows = ''.join(_desk_grant_line(db, grant) for grant in grants)
        notes = list_notes(db, session_id, sheet_id)
        note_rows = ''.join(
            f'<li data-note="{note.request_no}">办理号 {note.request_no}：第 {note.left_position}、'
            f'{note.right_position} 格 · <blockquote>{escape(note.body)}</blockquote> '
            f'<a href="/desk/note?request={note.request_no}">查回/下载评语件</a></li>'
            for note in notes
        )
        note_form = f'''
<form method="post" action="/desk/note">
<input type="hidden" name="sheet" value="{sheet_id}">
<label>本桌办理号 <input type="text" name="request" required></label>
<label>左格位 <input type="text" name="left" required></label>
<label>右格位 <input type="text" name="right" required></label>
<label>评语正文 <textarea name="body" rows="3" required></textarea></label>
<button>提交对照评语</button>
</form>'''
        finish_forms = ''.join(
            f'<form method="post" action="/desk/finish" style="display:inline">'
            f'<input type="hidden" name="grant" value="{grant.grant_no}">'
            f'<button>结束第 {grant.grant_no} 拨</button></form> '
            for grant in grants if not grant.finished
        )
        sections.append(f'''
<section><h2>签页 {sheet_id}（场次 {escape(session_id)}）</h2>
<p>当前各格余量：<span data-desk-remaining>{escape(remaining_text)}</span></p>
<ul>{grant_rows}</ul>
<h3>评语</h3><ul>{note_rows or "<li>暂无</li>"}</ul>
{note_form}
<h3>结束分拨</h3>{finish_forms or "<p>没有待结束的分拨。</p>"}
</section>''')
    return document(f'{escape(desk)} 桌对照讲评', ''.join(sections), teacher=False)


def render_desk_note(db, note: DeskNote, desk: str) -> str:
    download = '/desk/download?' + urlencode({'kind': 'note', 'request': note.request_no})
    shares = '；'.join(
        f'{side} 侧第 {position} 格扣第 {grant_id} 拨' for side, position, grant_id in note.shares
    )
    body = f'''
<p>办理号 {note.request_no}（签页 {note.sheet_id}）：第 {note.left_position}、{note.right_position} 格</p>
<blockquote>{escape(note.body)}</blockquote>
<p>扣拨来源：{escape(shares)}</p>
<p><a href="{escape(download)}">下载评语件原件</a> · <a href="/desk">返回办理页</a></p>'''
    return document(f'评语 {note.request_no}', body, teacher=False)


def render_desk_finish(db, grant_no: int, desk: str) -> str:
    download = '/desk/download?' + urlencode({'kind': 'finish', 'grant': grant_no})
    body = (f'<p>第 {grant_no} 拨已结束，归还件已固定，可重复领取。</p>'
            f'<p><a href="{escape(download)}">下载归还件</a> · <a href="/desk">返回办理页</a></p>')
    return document(f'结束第 {grant_no} 拨', body, teacher=False)


def render_contrast_conflict(message: str, *, desk: str | None = None, db=None) -> str:
    if desk is None or db is None:
        return document('办理冲突（409）', f'<p>{escape(message)}</p>')
    from contrast.desk import desk_remaining, list_sheets

    lines = []
    for session_id, sheet_id in list_sheets(db):
        remaining = desk_remaining(db, session_id, sheet_id)
        text = ' '.join(f'{pos}:{remaining[pos]}' for pos in sorted(remaining))
        lines.append(f'<li>签页 {sheet_id} 当前余量 <span data-desk-remaining>{escape(text)}</span></li>')
    body = (f'<p>{escape(message)}</p><ul>{"".join(lines)}</ul>'
            '<p><a href="/desk">返回办理页</a></p>')
    return document('桌端办理冲突（409）', body, teacher=False)


def render_closeout_blockers(blockers, session_id: str) -> str:
    grants = ''.join(
        f'<li data-unfinished-grant>{escape(grant.desk)} 桌第 {grant.grant_no} 拨尚未结束</li>'
        for grant in blockers.unfinished_grants
    )
    deficits = ''.join(
        f'<li data-deficit>第 {position} 格仍欠 {amount} 份正文</li>'
        for position, amount in blockers.deficits
    )
    body = f'''
<p>本场对照讲评尚未齐件，不能收课。</p>
<h3>待结束的分拨</h3><ul>{grants or "<li>无</li>"}</ul>
<h3>欠件差额</h3><ul>{deficits or "<li>无</li>"}</ul>
<p><a href="/contrast?session={escape(session_id)}">返回对照办理页</a></p>'''
    return document('收课被阻止（409）', body)
