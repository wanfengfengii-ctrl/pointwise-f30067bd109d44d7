from html import escape
from urllib.parse import urlencode

from critique.book import CritiqueBook
from critique.notes import CritiqueNote
from layout.revisions import LayoutRevision
from lesson.groups import PhotoGroup
from lesson.photos import PhotoEntry
from lesson.session import LessonSession
from press.sheets import IssuedSheet


STYLE = '''
body { font-family: system-ui, sans-serif; margin: 2rem auto; max-width: 58rem; padding: 0 1rem; color: #25322b; background: #f5f6ee; }
a { color: #245842; }
section { margin-block: 1rem; padding: 1rem 1.3rem; background: white; border: 1px solid #d2d9cc; border-radius: .4rem; }
label { display: block; margin: .5rem 0; }
input, textarea, button { font: inherit; }
input[type=text], textarea { width: min(100%, 30rem); box-sizing: border-box; }
button { padding: .35rem .65rem; }
li { margin-block: .4rem; }
figure { margin: .5rem 0 1rem; display: inline-block; vertical-align: top; padding-right: 1rem; }
figure img { width: 9rem; max-width: 100%; height: auto; display: block; }
@media print { body { background: white; } nav, .teacher { display: none; } }
'''


def document(title: str, body: str, *, teacher: bool = True) -> str:
    nav = '<nav><a href="/">摄影讲评工作台</a></nav>' if teacher else ''
    return (f'<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{escape(title)}</title><style>{STYLE}</style></head><body>{nav}'
            f'<main><h1>{escape(title)}</h1>{body}</main></body></html>')


def prepare_link(session_id: str) -> str:
    return '/prepare?' + urlencode({'session': session_id})


def render_home(sessions: tuple[LessonSession, ...]) -> str:
    links = ''.join(
        f'<li><a href="{escape(prepare_link(session.id))}">{escape(session.title)}</a> '
        f'（{escape(session.id)}）</li>' for session in sessions
    )
    form = ('<form method="post" action="/session">'
            '<label>场号 <input type="text" name="session" required></label>'
            '<label>场名 <input type="text" name="title" required></label>'
            '<button>开课</button></form>')
    return document('摄影讲评工作台', f'<ul>{links}</ul><section><h2>开立场次</h2>{form}</section>')


def _session_field(session_id: str) -> str:
    return f'<input type="hidden" name="session" value="{escape(session_id)}">'


def _group_rows(
    session_field: str, groups: tuple[PhotoGroup, ...], photos_by_group: dict[int, tuple[PhotoEntry, ...]],
) -> str:
    rows = []
    for group in groups:
        photos = photos_by_group[group.id]
        listing = '，'.join(f'{photo.id} / {escape(photo.reference)}' for photo in photos)
        order = ' '.join(str(photo.id) for photo in photos)
        rows.append(
            f'<li><strong>{escape(group.title)}（#{group.id}）</strong> {listing}'
            f'<form method="post" action="/order">{session_field}'
            f'<input type="hidden" name="group" value="{group.id}">'
            f'<label>照片登记号顺序 <input type="text" name="order" value="{order}" required></label>'
            '<button>确认照片次序</button></form></li>'
        )
    return ''.join(rows)


def render_prepare(
    session: LessonSession, groups: tuple[PhotoGroup, ...], photos: dict[int, tuple[PhotoEntry, ...]],
    layout: LayoutRevision, possible: bool, references: tuple[str, ...], sheets: tuple[int, ...],
) -> str:
    session_field = _session_field(session.id)
    album_links = []
    for reference in references:
        url = '/album?' + urlencode({'ref': reference})
        album_links.append(f'<a href="{escape(url)}">{escape(reference)}</a>')
    cards = '\n'.join(f'{card.left_group} {card.right_group}' for card in layout.cards)
    labels = escape('\n'.join(layout.labels))
    checks = ''.join(
        f'<label><input type="checkbox" name="group" value="{group.id}"> '
        f'{escape(group.title)}（#{group.id}）</label>' for group in groups
    )
    pages = ''.join(
        f'<li><a href="/sheet/{sheet}">签页 {sheet}</a> · <a href="/discussion/{sheet}">录入讲评</a></li>'
        for sheet in sheets
    )
    state = '可编排' if possible else '当前编排无解'
    return document(session.title, f'''
<section><h2>照片组</h2><p>相册 {' · '.join(album_links)}</p>
<ol>{_group_rows(session_field, groups, photos)}</ol>
<form method="post" action="/groups">{session_field}
<label>组名 <input type="text" name="title" required></label>
<label>相册引用，每行一个 <textarea name="references" rows="3" required></textarea></label>
<button>登记照片组</button></form></section>
<section><h2>比较卡与纸面代号</h2><p id="layout-state">第 {layout.number} 版 · {state}</p>
<form method="post" action="/layout">{session_field}
<label>比较卡，每行两个组号 <textarea name="cards" rows="4">\n{cards}</textarea></label>
<label>代号牌，每行一枚 <textarea name="labels" rows="3">\n{labels}</textarea></label>
<button>保存当前编排</button></form></section>
<section><h2>匿名校样</h2><form method="get" action="/preview">{session_field}
{checks}<button>查看校样</button></form></section>
<section><h2>纸页讲评和收课</h2><ul>{pages}</ul>
<p><a class="teacher" href="/contrast?session={escape(session.id)}">打开对照讲评办理入口</a></p>
<form method="post" action="/closeout">{session_field}<button>领取讲评册</button></form></section>''')


def render_sheet(sheet: IssuedSheet) -> str:
    blocks = []
    for group in sheet.groups:
        photographs = ''.join(
            f'<figure data-position="{photo.position}"><img src="/sheet/{sheet.id}/photo/{photo.position}" '
            f'alt="照片 {photo.position}"><figcaption>位置 {photo.position}</figcaption></figure>'
            for photo in group.photos
        )
        blocks.append(f'<section><h2>代号 {escape(group.label)}</h2>{photographs}</section>')
    return document(f'匿名签页 {sheet.id}', ''.join(blocks), teacher=False)


def _note_rows(notes: tuple[CritiqueNote, ...]) -> str:
    rows = []
    for note in notes:
        album = '/album?' + urlencode({'ref': note.reference})
        rows.append(
            f'<li><a href="/sheet/{note.sheet_id}">签页 {note.sheet_id}</a> · 位置 {note.position} · '
            f'<a href="{escape(album)}">原片 {escape(note.reference)}</a> · 登记号 {note.photo_id}'
            f'<blockquote>{escape(note.body)}</blockquote></li>'
        )
    return ''.join(rows)


def render_discussion(sheet: IssuedSheet, notes: tuple[CritiqueNote, ...]) -> str:
    count = sum(len(group.photos) for group in sheet.groups)
    return document(f'签页 {sheet.id} 的讲评', f'''
<p><a href="/sheet/{sheet.id}">查看原纸页</a> · <a href="{escape(prepare_link(sheet.session_id))}">返回备课</a></p>
<section><form method="post" action="/note"><input type="hidden" name="sheet" value="{sheet.id}">
<label>整页位置（1 至 {count}） <input type="number" name="position" min="1" max="{count}" required></label>
<label>评语 <textarea name="body" rows="3" required></textarea></label>
<button>登记评语</button></form></section><ol>{_note_rows(notes)}</ol>''')


def render_book(book: CritiqueBook) -> str:
    contents = f'<ol>{_note_rows(book.notes)}</ol>' if book.notes else '<p>收课时没有评语。</p>'
    backlink = escape(prepare_link(book.session_id))
    return document(f'讲评册 {book.id}', f'{contents}<p><a href="{backlink}">返回本场备课</a></p>')
