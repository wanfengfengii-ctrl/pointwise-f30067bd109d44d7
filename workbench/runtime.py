import argparse
import json
import sqlite3
from contextlib import closing
from functools import partial
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode
from wsgiref.simple_server import make_server
from wsgiref.util import setup_testing_defaults

from critique.close import read_closeout
from layout.revisions import save_layout
from lesson.catalog import PhotoCatalog, load_catalog
from lesson.groups import register_group
from lesson.session import open_session
from press.context import load_press_context
from press.options import available_options
from press.sheets import read_sheet
from workbench.forms import sign_fields
from workbench.routes import WorkbenchApp

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SAMPLE = ROOT / 'samples' / 'weekend.json'


def connect_database(path: str | Path) -> sqlite3.Connection:
    db = sqlite3.connect(path)
    db.execute('PRAGMA foreign_keys = ON')
    return db


def initialize_database(db: sqlite3.Connection, catalog: PhotoCatalog, sample: dict | None = None) -> None:
    if db.in_transaction:
        raise ValueError('建库需要空闲连接。')
    schema = (ROOT / 'schema.sql').read_text(encoding='utf-8')
    with db:
        db.executescript('BEGIN IMMEDIATE;\n' + schema)
        if db.execute('SELECT id FROM initialization WHERE id = 1').fetchone() is not None:
            return
        if sample is not None:
            session = open_session(db, sample['session']['id'], sample['session']['title'])
            ids = {}
            for item in sample['groups']:
                if item['key'] in ids:
                    raise ValueError(f"样例组键重复 {item['key']}。")
                group = register_group(db, catalog, session.id, item['title'], item['photos'])
                ids[item['key']] = group.id
            pairs = [tuple(ids[key] for key in pair) for pair in sample['cards']]
            save_layout(db, session.id, pairs, sample['labels'])
        db.execute('INSERT INTO initialization (id) VALUES (1)')


def create_application(
    db_path: str | Path, sample_path: str | Path = DEFAULT_SAMPLE, *, seed: bool = True,
    desk: str | None = None,
) -> WorkbenchApp:
    sample_path = Path(sample_path)
    sample = json.loads(sample_path.read_text(encoding='utf-8'))
    catalog = load_catalog(sample_path, sample)
    connect = partial(connect_database, db_path)
    with closing(connect()) as db:
        initialize_database(db, catalog, sample if seed else None)
    return WorkbenchApp(connect, catalog, desk=desk)


def _demo_request(app: WorkbenchApp, method: str, path: str, fields=()):
    encoded = urlencode(fields)
    environ = {}
    setup_testing_defaults(environ)
    environ.update(REQUEST_METHOD=method, PATH_INFO=path)
    if method == 'POST':
        data = encoded.encode('ascii')
        environ.update(CONTENT_TYPE='application/x-www-form-urlencoded', CONTENT_LENGTH=str(len(data)))
        environ['wsgi.input'] = BytesIO(data)
    else:
        environ['QUERY_STRING'] = encoded
    response = {}

    def start_response(status, headers):
        response.update(status=int(status.split()[0]), headers=dict(headers))

    body = b''.join(app(environ, start_response))
    return response['status'], response['headers'], body


def _demo() -> None:
    with TemporaryDirectory(prefix='photo-workshop-') as directory:
        app = create_application(Path(directory) / 'demo.sqlite3')
        session_id = 'weekend'
        with closing(app.connect()) as db, db:
            db.execute('BEGIN')
            context = load_press_context(db, session_id)
            ids = {group.title: group.id for group in context.groups}
            pair = (ids['A'], ids['B'])
            options = available_options(context, pair)
            actual = [list(option.labels) for option in options.choices]
        expected = [['1', '1'], ['2', '2']]
        assert actual == expected, actual
        status, _, page = _demo_request(app, 'GET', '/preview', [('session', session_id), *(
            ('group', group) for group in pair
        )])
        assert status == 200 and '签发 A'.encode() in page

        original = tuple(zip(pair, options.choices[0].labels, strict=True))
        status, headers, _ = _demo_request(app, 'POST', '/sign', sign_fields(session_id, original))
        assert status == 303, status
        sheet_url = headers['Location']
        sheet_id = int(sheet_url.rsplit('/', 1)[1])
        status, _, paper = _demo_request(app, 'GET', sheet_url)
        assert status == 200 and b'data-position="4"' in paper
        status, _, image = _demo_request(app, 'GET', sheet_url + '/photo/2')
        assert status == 200 and image.startswith(b'\x89PNG\r\n\x1a\n')
        with closing(app.connect()) as db, db:
            db.execute('BEGIN')
            context = load_press_context(db, session_id)
            after = [option.labels[0] for option in available_options(context, (ids['X'],)).choices]
            sheet = read_sheet(db, sheet_id)
        actual_downstream = {'issued': [group.label for group in sheet.groups], 'X': after}
        expected_downstream = {'issued': ['1', '1'], 'X': ['2']}
        assert actual_downstream == expected_downstream
        print('POINTWISE_SCENARIO ' + json.dumps({
            'case_id': 'v3', 'input': {'cards': [['A', 'X'], ['X', 'B']], 'labels': ['1', '2'], 'groups': ['A', 'B']},
            'expected': expected, 'actual': actual, 'downstream_expected': expected_downstream,
            'downstream_actual': actual_downstream,
            'code_paths': ['press/feasibility.py', 'press/options.py', 'workbench/proof_page.py', 'press/issue.py'],
            'oracle': '两枚牌下 A 和 B 都必须与 X 异号，故两组选同号，X 取另一号。',
        }, ensure_ascii=False, separators=(',', ':')))

        status, _, _ = _demo_request(app, 'POST', '/note', {'sheet': sheet_id, 'position': 2, 'body': '留意逆光轮廓'})
        assert status == 303, status
        status, headers, _ = _demo_request(app, 'POST', '/closeout', {'session': session_id})
        assert status == 303, status
        book_url = headers['Location']
        status, _, page = _demo_request(app, 'GET', book_url)
        with closing(app.connect()) as db:
            book = read_closeout(db, int(book_url.rsplit('/', 1)[1]))
        actual_notes = [(note.sheet_id, note.position, note.reference, note.body) for note in book.notes]
        assert status == 200 and '原片 P2'.encode() in page
        assert actual_notes == [(sheet_id, 2, 'P2', '留意逆光轮廓')], actual_notes
        print(f'签页 {sheet_id} → 讲评册 {book.id}，第 2 格原片 {actual_notes[0][2]}。')


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description='社区摄影课讲评工作台')
    commands = parser.add_subparsers(dest='command', required=True)
    serve = commands.add_parser('serve', help='启动本地工作台')
    serve.add_argument('--db', type=Path, default=Path('workshop.sqlite3'))
    serve.add_argument('--port', type=int, default=8000)
    serve.add_argument('--empty', action='store_true', help='首次初始化时不导入样例场次')
    serve.add_argument('--desk', choices=('A', 'B'), default=None, help='以讲评桌身份启动（甲 A、乙 B）')
    commands.add_parser('demo', help='演示签页、讲评与收课')
    args = parser.parse_args(argv)
    if args.command == 'demo':
        _demo()
        return
    app = create_application(args.db, seed=not args.empty, desk=args.desk)
    with make_server('127.0.0.1', args.port, app) as server:
        print(f'http://127.0.0.1:{server.server_port}/', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
