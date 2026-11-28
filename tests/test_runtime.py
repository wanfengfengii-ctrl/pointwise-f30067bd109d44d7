import json
from contextlib import closing
from tempfile import TemporaryDirectory
from pathlib import Path

from critique.notes import read_page_notes
from layout.revisions import read_layout
from lesson.catalog import InvalidPhotoReference, load_catalog
from lesson.groups import list_groups
from lesson.order import ordered_group_photos
from tests import Browser, WorkshopCase
from workbench.runtime import DEFAULT_SAMPLE, connect_database, create_application, initialize_database


class RuntimeTests(WorkshopCase):
    def test_sample_reopen_preserves_live_work(self):
        a, u, v = (self.ids[name] for name in ('A', 'U', 'V'))
        signed = self.browser.request('/sign', self.action_for(self.preview('A'), [('A', '2')]))
        self.assertEqual(signed.status, 303)
        sheet = int(signed.location.rsplit('/', 1)[1])
        self.assertEqual(self.browser.request('/note', {'sheet': sheet, 'position': 1, 'body': '从头讲评'}).status, 303)
        self.assertEqual(self.layout([(v, u)], ('2', '1', '3', '2')).status, 303)
        with closing(self.app.connect()) as db:
            pieces = ordered_group_photos(db, self.session, a)
            layout = read_layout(db, self.session)
        self.assertEqual(self.browser.request('/order', {
            'session': self.session, 'group': a, 'order': ' '.join(str(photo.id) for photo in reversed(pieces)),
        }).status, 303)
        reopened = create_application(self.path)
        self.assertEqual(Browser(reopened).request(signed.location), self.browser.request(signed.location))
        with closing(reopened.connect()) as db:
            self.assertEqual(read_layout(db, self.session), layout)
            self.assertEqual([p.id for p in ordered_group_photos(db, self.session, a)], [p.id for p in reversed(pieces)])
            self.assertEqual(len(list_groups(db, self.session)), 5)
            note, = read_page_notes(db, sheet)
        self.assertEqual((note.reference, note.body), ('P1', '从头讲评'))

    def test_sample_init_rollback_and_retry(self):
        sample = json.loads(DEFAULT_SAMPLE.read_text(encoding='utf-8'))
        bad = json.loads(DEFAULT_SAMPLE.read_text(encoding='utf-8'))
        bad['groups'][2]['photos'].append('not-in-album')
        catalog = load_catalog(DEFAULT_SAMPLE, sample)
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'retry.sqlite3'
            with closing(connect_database(path)) as db:
                with self.assertRaises(InvalidPhotoReference):
                    initialize_database(db, catalog, bad)
                self.assertFalse(db.in_transaction)
                tables = db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
                self.assertEqual(tables, [])
            with closing(connect_database(path)) as db:
                initialize_database(db, catalog, sample)
                self.assertEqual([g.title for g in list_groups(db, self.session)], ['A', 'B', 'X', 'U', 'V'])
                self.assertEqual(db.execute('SELECT id FROM initialization').fetchall(), [(1,)])

    def test_sheet_write_failure_rolls_back_bindings(self):
        old_form = self.action_for(self.preview('A', 'B'), [('A', '1'), ('B', '1')])
        with closing(self.app.connect()) as db, db:
            db.execute("CREATE TRIGGER reject_photo BEFORE INSERT ON sheet_photos WHEN NEW.position = 2 "
                       "BEGIN SELECT RAISE(ABORT, 'refuse second position'); END")
        failure = self.browser.request('/sign', old_form)
        self.assertEqual(failure.status, 500)
        self.assertEqual(self.press_state(), ((), {}))
        with closing(self.app.connect()) as db, db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM sheet_groups').fetchone(), (0,))
            self.assertEqual(db.execute('SELECT COUNT(*) FROM sheet_photos').fetchone(), (0,))
            db.execute('DROP TRIGGER reject_photo')
        self.assertEqual(self.browser.request('/sign', old_form).status, 303)

    def test_explicit_empty_initialization_stays_empty(self):
        path = self.path.with_name('empty.sqlite3')
        app = create_application(path, seed=False)
        self.assertEqual(Browser(app).request('/prepare?session=weekend').status, 404)
        reopen = create_application(path)
        self.assertEqual(Browser(reopen).request('/prepare?session=weekend').status, 404)
