import re
import sqlite3
from collections.abc import Callable
from contextlib import closing
from html import escape
from http import HTTPStatus

from contrast.desk import (
    DeskConflict, ensure_desk_identity, finish_grant, finish_packet, grant_packet, import_grant,
    note_packet as desk_note_packet, read_note, record_note as record_desk_note,
)
from contrast.pages import (
    render_closeout_blockers, render_contrast_conflict, render_contrast_page, render_desk_finish,
    render_desk_note, render_desk_page,
)
from contrast.teacher import (
    ContrastConflict, closeout_blockers, enable_contrast, find_contrast_sheet, import_packet,
    list_contrast_sheets, note_would_block_single_entry, parse_amounts, read_contrast_book_notes,
    read_packet, regrant_contrast, save_contrast_book,
)
from critique.book import UnknownBook, find_session_book
from critique.close import close_session, read_closeout
from critique.notes import read_page_notes, record_note
from critique.photo_refs import InvalidPhotoPosition, resolve_photo_origin
from layout.revisions import save_layout
from lesson.catalog import InvalidPhotoReference, PhotoCatalog
from lesson.groups import UnknownGroup, register_group
from lesson.order import confirm_photo_order
from lesson.photos import read_group_photos
from lesson.session import UnknownSession, list_sessions, open_session
from press.context import load_press_context
from press.issue import IssueConflict, issue_selection
from press.options import available_options, layout_is_possible
from press.sheets import UnknownSheet, list_sheet_ids, read_sheet
from workbench.conflict_page import ConflictContext, render_conflict
from workbench.forms import (
    InvalidSelectionForm, field, integer, parse_multipart, parse_preview_form, parse_sign_form,
    read_fields,
)
from workbench.lesson_pages import (
    document, prepare_link, render_book, render_discussion, render_home, render_prepare, render_sheet,
)
from workbench.proof_page import render_preview

Response = tuple[int, list[tuple[str, str]], bytes]


def _html(body: str, status: int = 200) -> Response:
    return status, [('Content-Type', 'text/html; charset=utf-8')], body.encode('utf-8')


def _image(content: bytes) -> Response:
    return 200, [('Content-Type', 'image/png')], content


def _download(content: bytes, filename: str) -> Response:
    return 200, [
        ('Content-Type', 'application/octet-stream'),
        ('Content-Disposition', f'attachment; filename="{filename}"'),
    ], content


def _redirect(location: str) -> Response:
    return 303, [('Content-Type', 'text/plain; charset=utf-8'), ('Location', location)], b''


def _error(status: int, message: str) -> Response:
    from html import escape

    return _html(document('请求未办理', f'<p>{escape(message)}</p>'), status)


def handle_prepare(db: sqlite3.Connection, catalog: PhotoCatalog, method: str, path: str, fields: dict) -> Response:
    if method == 'GET':
        if path == '/':
            return _html(render_home(list_sessions(db)))
        session_id = field(fields, 'session')
        context = load_press_context(db, session_id)
        photos = {group.id: read_group_photos(db, group.id) for group in context.groups}
        return _html(render_prepare(
            context.session, context.groups, photos, context.layout, layout_is_possible(context),
            tuple(catalog.images), list_sheet_ids(db, session_id),
        ))

    session_id = field(fields, 'session')
    with db:
        db.execute('BEGIN IMMEDIATE')
        if path == '/session':
            open_session(db, session_id, field(fields, 'title'))
        elif path == '/groups':
            references = field(fields, 'references').splitlines()
            register_group(db, catalog, session_id, field(fields, 'title'), references)
        elif path == '/order':
            order = [integer(value) for value in field(fields, 'order').split()]
            confirm_photo_order(db, session_id, integer(field(fields, 'group')), order)
        elif path == '/layout':
            cards = [
                tuple(integer(value) for value in line.split())
                for line in field(fields, 'cards', allow_empty=True).splitlines()
            ]
            labels = field(fields, 'labels', allow_empty=True).splitlines()
            save_layout(db, session_id, cards, labels)
    return _redirect(prepare_link(session_id))


def handle_preview(db: sqlite3.Connection, fields: dict) -> Response:
    selected = parse_preview_form(fields)
    context = load_press_context(db, selected.session_id)
    options = available_options(context, selected.group_ids)
    return _html(render_preview(selected.session_id, context.layout.number, options, selected.labels))


def handle_sign(db: sqlite3.Connection, fields: dict) -> Response:
    selected = parse_sign_form(fields)
    result = issue_selection(db, selected.session_id, selected.pairs())
    if isinstance(result, IssueConflict):
        return _html(render_conflict(ConflictContext(selected.session_id, result)), 409)
    return _redirect(f'/sheet/{result.sheet.id}')


def handle_sheet(db: sqlite3.Connection, sheet_id: int, *, discussion: bool = False) -> Response:
    sheet = read_sheet(db, sheet_id)
    if discussion:
        return _html(render_discussion(sheet, read_page_notes(db, sheet_id)))
    return _html(render_sheet(sheet))


def handle_photo(db: sqlite3.Connection, catalog: PhotoCatalog, sheet_id: int, position: int) -> Response:
    try:
        origin = resolve_photo_origin(read_sheet(db, sheet_id), position)
    except InvalidPhotoPosition as exc:
        return _error(404, str(exc))
    return _image(catalog.read_image(origin.reference))


def handle_note(db: sqlite3.Connection, fields: dict) -> Response:
    sheet_id = integer(field(fields, 'sheet'))
    with db:
        db.execute('BEGIN IMMEDIATE')
        if note_would_block_single_entry(db, sheet_id):
            raise ContrastConflict('该签页已启用对照讲评，不能从单格录评入口写入。')
        position = integer(field(fields, 'position'))
        record_note(db, sheet_id, position, field(fields, 'body'))
    return _redirect(f'/discussion/{sheet_id}')


def handle_closeout(db: sqlite3.Connection, fields: dict, *, book_id: int | None = None) -> Response:
    if book_id is not None:
        book = read_closeout(db, book_id)
        return render_contrast_book(db, book)
    session_id = field(fields, 'session')
    with db:
        db.execute('BEGIN IMMEDIATE')
        existing = find_session_book(db, session_id)
        if existing is not None:
            return _redirect(f'/book/{existing.id}')
        blockers = closeout_blockers(db, session_id)
        if blockers is not None and (blockers.unfinished_grants or blockers.deficits):
            db.rollback()
            return _html(render_closeout_blockers(blockers, session_id), 409)
        book = close_session(db, session_id)
        if blockers is not None:
            save_contrast_book(db, session_id, book.id)
    return _redirect(f'/book/{book.id}')


def render_contrast_book(db: sqlite3.Connection, book) -> Response:
    contrast_rows = read_contrast_book_notes(db, book.id)
    page = render_book(book)
    if not contrast_rows:
        return _html(page)
    items = []
    for row in contrast_rows:
        (_, desk, request_no, sheet_id, left, right, _, _, left_ref, _, _, right_ref, body) = row
        items.append(
            f'<li data-contrast-note>{escape(desk)} 桌办理号 {request_no} · 签页 {sheet_id} · '
            f'第 {left} 格（原片 {escape(left_ref)}）与第 {right} 格（原片 {escape(right_ref)}）· '
            f'<blockquote>{escape(body)}</blockquote></li>'
        )
    extra = '<section><h2>对照评语</h2><ol>' + ''.join(items) + '</ol></section>'
    return _html(page.replace('</main>', extra + '</main>'))


def handle_contrast_get(db: sqlite3.Connection, path: str, fields: dict) -> Response:
    if path == '/contrast':
        session_id = field(fields, 'session')
        records = list_contrast_sheets(db, session_id)
        sheets = list_sheet_ids(db, session_id)
        return _html(render_contrast_page(session_id, records, sheets))
    if path == '/contrast/download':
        key = field(fields, 'key')
        body = read_packet(db, key)
        if body is None:
            return _error(404, '找不到该原件。')
        return _download(body, key.replace(':', '_') + '.json')
    return _error(404, '找不到这个页面。')


def handle_contrast_post(db: sqlite3.Connection, path: str, fields: dict, files: dict) -> Response:
    if path == '/contrast/import':
        record = import_packet(db, files['packet'])
        return _redirect(f'/contrast?session={record.session_id}')
    session_id = field(fields, 'session')
    if path == '/contrast/enable':
        sheet_id = integer(field(fields, 'sheet'))
        sheet = read_sheet(db, sheet_id)
        count = sum(len(group.photos) for group in sheet.groups)
        totals = parse_amounts(field(fields, 'total'), expected=count)
        a_amounts = parse_amounts(field(fields, 'a'), expected=count)
        b_amounts = parse_amounts(field(fields, 'b'), expected=count)
        enable_contrast(db, session_id, sheet_id, totals, a_amounts, b_amounts)
        return _redirect(f'/contrast?session={session_id}')
    if path == '/contrast/regrant':
        sheet_id = integer(field(fields, 'sheet'))
        record = find_contrast_sheet(db, session_id, sheet_id)
        if record is None:
            raise ContrastConflict('该签页尚未启用对照讲评。')
        amounts = parse_amounts(field(fields, 'amounts'), expected=record.positions)
        regrant_contrast(db, session_id, sheet_id, amounts)
        return _redirect(f'/contrast?session={session_id}')
    return _error(404, '找不到这个办理入口。')


def handle_desk_get(db: sqlite3.Connection, desk: str, path: str, fields: dict) -> Response:
    if path == '/':
        return _redirect('/desk')
    if path == '/desk':
        return _html(render_desk_page(db, desk))
    if path == '/desk/note':
        request_no = integer(field(fields, 'request'))
        note = read_note(db, request_no)
        return _html(render_desk_note(db, note, desk))
    if path == '/desk/finish':
        grant_no = integer(field(fields, 'grant'))
        finish_packet(db, grant_no)
        return _html(render_desk_finish(db, grant_no, desk))
    if path == '/desk/download':
        kind = field(fields, 'kind')
        if kind == 'grant':
            grant_no = integer(field(fields, 'grant'))
            grant = next(item for item in _all_grants(db) if item.grant_no == grant_no)
            return _download(grant_packet(db, grant.id), f'grant_{grant_no}.json')
        if kind == 'finish':
            grant_no = integer(field(fields, 'grant'))
            return _download(finish_packet(db, grant_no), f'finish_{grant_no}.json')
        if kind == 'note':
            request_no = integer(field(fields, 'request'))
            note = read_note(db, request_no)
            return _download(desk_note_packet(db, note.id), f'note_{request_no}.json')
        return _error(404, '找不到这个原件。')
    return _error(404, '找不到这个页面。')


def _all_grants(db: sqlite3.Connection):
    rows = db.execute(
        'SELECT id, session_id, sheet_id, grant_no, origin, finished FROM desk_grants ORDER BY grant_no',
    )
    from contrast.desk import DeskGrant

    for grant_id, session_id, sheet_id, grant_no, origin, finished in rows:
        amounts = dict(db.execute(
            'SELECT position, amount FROM desk_grant_amounts WHERE grant_id = ?', (grant_id,),
        ))
        yield DeskGrant(grant_id, session_id, sheet_id, grant_no, origin, bool(finished), amounts)


def handle_desk_post(
    db: sqlite3.Connection, desk: str, path: str, fields: dict, files: dict,
) -> Response:
    if path == '/desk/import':
        import_grant(db, files['packet'], desk)
        return _redirect('/desk')
    if path == '/desk/note':
        sheet_id = integer(field(fields, 'sheet'))
        request_no = integer(field(fields, 'request'))
        left = integer(field(fields, 'left'))
        right = integer(field(fields, 'right'))
        body = field(fields, 'body')
        record_desk_note(db, desk, sheet_id, request_no, left, right, body)
        return _redirect(f'/desk/note?request={request_no}')
    if path == '/desk/finish':
        grant_no = integer(field(fields, 'grant'))
        finish_grant(db, desk, grant_no)
        return _redirect(f'/desk/finish?grant={grant_no}')
    return _error(404, '找不到这个办理入口。')


class WorkbenchApp:
    def __init__(
        self, connect: Callable[[], sqlite3.Connection], catalog: PhotoCatalog, *, desk: str | None = None,
    ):
        self.connect = connect
        self.catalog = catalog
        self.desk = desk

    def _get(self, db: sqlite3.Connection, path: str, fields: dict) -> Response:
        if self.desk is not None:
            return handle_desk_get(db, self.desk, path, fields)
        if path in ('/', '/prepare'):
            return handle_prepare(db, self.catalog, 'GET', path, fields)
        if path == '/preview':
            return handle_preview(db, fields)
        if path == '/contrast' or path == '/contrast/download':
            return handle_contrast_get(db, path, fields)
        if path == '/album':
            try:
                return _image(self.catalog.read_image(field(fields, 'ref')))
            except InvalidPhotoReference as exc:
                return _error(404, str(exc))
        photo = re.fullmatch(r'/sheet/([0-9]+)/photo/([0-9]+)', path)
        if photo:
            sheet_id, position = map(integer, photo.groups())
            return handle_photo(db, self.catalog, sheet_id, position)
        original = re.fullmatch(r'/(sheet|discussion|book)/([0-9]+)', path)
        if original:
            kind, number = original.groups()
            if kind == 'book':
                return handle_closeout(db, fields, book_id=integer(number))
            return handle_sheet(db, integer(number), discussion=(kind == 'discussion'))
        return _error(404, '找不到这个页面。')

    def _read_post(self, environ: dict) -> tuple[dict, dict]:
        content_type = environ.get('CONTENT_TYPE', '')
        kind = content_type.partition(';')[0].strip().lower()
        length = integer(environ.get('CONTENT_LENGTH') or '0')
        body = environ['wsgi.input'].read(length)
        if len(body) != length:
            raise InvalidSelectionForm('表单内容不完整。')
        if kind == 'application/x-www-form-urlencoded':
            return read_fields(body.decode('utf-8')), {}
        if kind == 'multipart/form-data':
            parsed = parse_multipart(body, content_type)
            fields = {
                name: values for name, values in parsed.items() if isinstance(values, list)
            }
            files = {
                name: value for name, value in parsed.items() if isinstance(value, bytes)
            }
            if 'packet' not in files:
                raise InvalidSelectionForm('缺少 packet 文件字段。')
            return fields, files
        raise InvalidSelectionForm('请使用网页表单提交。')

    def _post(self, db: sqlite3.Connection, path: str, fields: dict, files: dict) -> Response:
        if self.desk is not None:
            return handle_desk_post(db, self.desk, path, fields, files)
        if path in ('/session', '/groups', '/order', '/layout'):
            return handle_prepare(db, self.catalog, 'POST', path, fields)
        if path == '/sign':
            return handle_sign(db, fields)
        if path == '/note':
            return handle_note(db, fields)
        if path == '/closeout':
            return handle_closeout(db, fields)
        if path in ('/contrast/enable', '/contrast/regrant', '/contrast/import'):
            return handle_contrast_post(db, path, fields, files)
        return _error(404, '找不到这个办理入口。')

    def _dispatch(self, environ: dict) -> Response:
        method = environ['REQUEST_METHOD']
        path = environ['PATH_INFO']
        with closing(self.connect()) as db:
            if self.desk is not None:
                with db:
                    ensure_desk_identity(db, self.desk)
            if method == 'GET':
                with db:
                    db.execute('BEGIN')
                    return self._get(db, path, read_fields(environ.get('QUERY_STRING', '')))
            if method == 'POST':
                fields, files = self._read_post(environ)
                return self._post(db, path, fields, files)
        return _error(405, '请使用 GET 或 POST。')

    def __call__(self, environ, start_response: Callable):
        try:
            status, headers, body = self._dispatch(environ)
        except (UnknownSession, UnknownGroup, UnknownSheet, UnknownBook) as exc:
            status, headers, body = _error(404, str(exc))
        except (ContrastConflict, DeskConflict) as exc:
            with closing(self.connect()) as db:
                if self.desk is not None:
                    page = render_contrast_conflict(str(exc), desk=self.desk, db=db)
                else:
                    page = render_contrast_conflict(str(exc))
            status, headers, body = _html(page, 409)
        except (ValueError, InvalidSelectionForm) as exc:
            status, headers, body = _error(400, str(exc))
        except sqlite3.DatabaseError:
            status, headers, body = _error(500, '数据库未能完成本次请求。')
        headers.append(('Content-Length', str(len(body))))
        start_response(f'{status} {HTTPStatus(status).phrase}', headers)
        return [body]
