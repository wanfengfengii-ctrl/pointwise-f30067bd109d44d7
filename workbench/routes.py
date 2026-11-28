import re
import sqlite3
from collections.abc import Callable
from contextlib import closing
from http import HTTPStatus

from critique.book import UnknownBook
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
from workbench.forms import InvalidSelectionForm, field, integer, parse_preview_form, parse_sign_form, read_fields
from workbench.lesson_pages import (
    document, prepare_link, render_book, render_discussion, render_home, render_prepare, render_sheet,
)
from workbench.proof_page import render_preview

Response = tuple[int, list[tuple[str, str]], bytes]


def _html(body: str, status: int = 200) -> Response:
    return status, [('Content-Type', 'text/html; charset=utf-8')], body.encode('utf-8')


def _image(content: bytes) -> Response:
    return 200, [('Content-Type', 'image/png')], content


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
    position = integer(field(fields, 'position'))
    with db:
        db.execute('BEGIN IMMEDIATE')
        record_note(db, sheet_id, position, field(fields, 'body'))
    return _redirect(f'/discussion/{sheet_id}')


def handle_closeout(db: sqlite3.Connection, fields: dict, *, book_id: int | None = None) -> Response:
    if book_id is not None:
        return _html(render_book(read_closeout(db, book_id)))
    book = close_session(db, field(fields, 'session'))
    return _redirect(f'/book/{book.id}')


class WorkbenchApp:
    def __init__(self, connect: Callable[[], sqlite3.Connection], catalog: PhotoCatalog):
        self.connect = connect
        self.catalog = catalog

    def _get(self, db: sqlite3.Connection, path: str, fields: dict) -> Response:
        if path in ('/', '/prepare'):
            return handle_prepare(db, self.catalog, 'GET', path, fields)
        if path == '/preview':
            return handle_preview(db, fields)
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

    def _post(self, db: sqlite3.Connection, path: str, fields: dict) -> Response:
        if path in ('/session', '/groups', '/order', '/layout'):
            return handle_prepare(db, self.catalog, 'POST', path, fields)
        if path == '/sign':
            return handle_sign(db, fields)
        if path == '/note':
            return handle_note(db, fields)
        if path == '/closeout':
            return handle_closeout(db, fields)
        return _error(404, '找不到这个办理入口。')

    def _dispatch(self, environ: dict) -> Response:
        method = environ['REQUEST_METHOD']
        path = environ['PATH_INFO']
        with closing(self.connect()) as db:
            if method == 'GET':
                with db:
                    db.execute('BEGIN')
                    return self._get(db, path, read_fields(environ.get('QUERY_STRING', '')))
            if method == 'POST':
                content_type = environ.get('CONTENT_TYPE', '').partition(';')[0].strip().lower()
                if content_type != 'application/x-www-form-urlencoded':
                    return _error(415, '请使用网页表单提交。')
                length = integer(environ.get('CONTENT_LENGTH') or '0')
                body = environ['wsgi.input'].read(length)
                if len(body) != length:
                    raise InvalidSelectionForm('表单内容不完整。')
                return self._post(db, path, read_fields(body.decode('utf-8')))
        return _error(405, '请使用 GET 或 POST。')

    def __call__(self, environ: dict, start_response: Callable):
        try:
            status, headers, body = self._dispatch(environ)
        except (UnknownSession, UnknownGroup, UnknownSheet, UnknownBook) as exc:
            status, headers, body = _error(404, str(exc))
        except ValueError as exc:
            status, headers, body = _error(400, str(exc))
        except sqlite3.DatabaseError:
            status, headers, body = _error(500, '数据库未能完成本次请求。')
        headers.append(('Content-Length', str(len(body))))
        start_response(f'{status} {HTTPStatus(status).phrase}', headers)
        return [body]
