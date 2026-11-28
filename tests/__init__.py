import unittest
from contextlib import closing
from dataclasses import dataclass
from html.parser import HTMLParser
from io import BytesIO
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlencode, urlsplit
from wsgiref.util import setup_testing_defaults

from lesson.groups import list_groups
from press.bindings import read_bindings
from press.sheets import list_sheet_ids
from workbench.runtime import create_application


@dataclass(frozen=True)
class Reply:
    status: int
    headers: dict[str, str]
    body: bytes

    @property
    def html(self) -> str:
        return self.body.decode('utf-8')

    @property
    def location(self) -> str:
        return self.headers['Location']


class Browser:
    def __init__(self, app):
        self.app = app

    def request(self, path, fields=None):
        url = urlsplit(path)
        environ = {}
        setup_testing_defaults(environ)
        environ.update(PATH_INFO=url.path, QUERY_STRING=url.query)
        if fields is not None:
            data = urlencode(fields).encode('ascii')
            environ.update(REQUEST_METHOD='POST', CONTENT_TYPE='application/x-www-form-urlencoded', CONTENT_LENGTH=str(len(data)))
            environ['wsgi.input'] = BytesIO(data)
        response = {}

        def start_response(status, headers):
            response.update(status=int(status.split()[0]), headers=dict(headers))

        body = b''.join(self.app(environ, start_response))
        return Reply(**response, body=body)


class PaperForms(HTMLParser):
    def __init__(self, html: str):
        super().__init__()
        self.actions = []
        self.original = []
        self._fields = None
        self._select = None
        self._reading_original = False
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == 'ul' and fields.get('id') == 'original-choice':
            self._reading_original = True
        if tag == 'li' and self._reading_original:
            self.original.append((int(fields['data-group']), fields['data-label']))
        if tag == 'form' and fields.get('action') == '/sign' and fields.get('method', '').lower() == 'post':
            self._fields = []
        if self._fields is None or 'disabled' in fields:
            return
        if tag == 'input' and fields.get('type') == 'hidden':
            self._fields.append(((fields['name'], fields['value']),))
        if tag == 'select' and 'name' in fields:
            self._select = (fields['name'], [])
        if tag == 'option' and self._select is not None and 'value' in fields:
            name, values = self._select
            values.append((name, fields['value']))

    def handle_endtag(self, tag):
        if tag == 'ul':
            self._reading_original = False
        if tag == 'select' and self._select is not None:
            self._fields.append(tuple(self._select[1]))
            self._select = None
        if tag == 'form' and self._fields is not None:
            self.actions.extend(product(*self._fields))
            self._fields = None


def choices(action):
    groups = tuple(int(value) for name, value in action if name == 'group')
    labels = tuple(value for name, value in action if name == 'label')
    return tuple(zip(groups, labels, strict=True))


class WorkshopCase(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'workshop.sqlite3'
        self.app = create_application(self.path)
        self.browser = Browser(self.app)
        self.session = 'weekend'
        with closing(self.app.connect()) as db:
            self.ids = {group.title: group.id for group in list_groups(db, self.session)}

    def layout(self, pairs, labels=('1', '2')):
        return self.browser.request('/layout', {
            'session': self.session,
            'cards': '\n'.join(' '.join(map(str, pair)) for pair in pairs),
            'labels': '\n'.join(labels),
        })

    def preview(self, *names, labels=()):
        fields = [('session', self.session)]
        fields.extend(('group', self.ids[name]) for name in names)
        fields.extend(('label', label) for label in labels)
        return self.browser.request('/preview?' + urlencode(fields))

    def action_for(self, reply, named_selection):
        self.assertEqual(reply.status, 200 if not reply.html.startswith('') else reply.status)
        expected = tuple((self.ids[name], label) for name, label in named_selection)
        for action in PaperForms(reply.html).actions:
            if choices(action) == expected:
                return action
        self.fail(f'没有签发动作 {expected}')

    def press_state(self):
        with closing(self.app.connect()) as db:
            return list_sheet_ids(db, self.session), read_bindings(db, self.session)
