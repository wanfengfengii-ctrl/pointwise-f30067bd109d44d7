from contextlib import closing

from critique.close import read_closeout
from critique.notes import read_page_notes
from lesson.order import ordered_group_photos
from tests import Browser, WorkshopCase
from workbench.runtime import create_application


class ReviewTests(WorkshopCase):
    def sign_pair(self):
        form = self.action_for(self.preview('A', 'B'), [('A', '1'), ('B', '1')])
        signed = self.browser.request('/sign', form)
        self.assertEqual(signed.status, 303)
        return signed.location, int(signed.location.rsplit('/', 1)[1])

    def note(self, sheet, position, body):
        return self.browser.request('/note', {'sheet': sheet, 'position': position, 'body': body})

    def test_frozen_photo_reference(self):
        sheet_url, sheet = self.sign_pair()
        a, b, u, v = (self.ids[name] for name in ('A', 'B', 'U', 'V'))
        paper = self.browser.request(sheet_url)
        original_image = self.browser.request(sheet_url + '/photo/2')
        reference = self.browser.request('/album?ref=P2')
        self.assertEqual(original_image, reference)
        self.assertEqual(original_image.status, 200)
        self.assertEqual(original_image.headers['Content-Type'], 'image/png')
        self.assertTrue(original_image.body.startswith(b'\x89PNG\r\n\x1a\n'))
        self.assertEqual(self.note(sheet, 2, '逆光轮廓').status, 303)
        self.assertEqual(self.note(sheet, 4, '第二组的留白').status, 303)
        with closing(self.app.connect()) as db:
            p1, p2, p3 = ordered_group_photos(db, self.session, a)
            p4, = ordered_group_photos(db, self.session, b)
        self.assertEqual(self.browser.request('/order', {
            'session': self.session, 'group': a, 'order': f'{p2.id} {p1.id} {p3.id}',
        }).status, 303)
        self.assertEqual(self.layout([(u, v)]).status, 303)
        self.assertEqual(self.note(sheet, 2, '保留反光').status, 303)
        self.assertEqual(self.browser.request(sheet_url), paper)
        self.assertEqual(self.browser.request(sheet_url + '/photo/2'), reference)
        self.assertEqual(self.browser.request(sheet_url + '/photo/5').status, 404)

        closed = self.browser.request('/closeout', {'session': self.session})
        self.assertEqual(closed.status, 303)
        book_id = int(closed.location.rsplit('/', 1)[1])
        before = self.browser.request(closed.location)
        self.assertIn(f'href="{sheet_url}"', before.html)
        with closing(self.app.connect()) as db:
            frozen = read_closeout(db, book_id)
            active = read_page_notes(db, sheet)
        expected = [(2, a, p2.id, 'P2', '逆光轮廓'), (4, b, p4.id, 'P4', '第二组的留白'),
                    (2, a, p2.id, 'P2', '保留反光')]
        self.assertEqual([(n.position, n.group_id, n.photo_id, n.reference, n.body) for n in frozen.notes], expected)
        self.assertEqual(frozen.notes, active)
        self.assertEqual(self.note(sheet, 1, '课后补记').status, 303)
        reopened = create_application(self.path)
        browser = Browser(reopened)
        self.assertEqual(browser.request('/closeout', {'session': self.session}).location, closed.location)
        self.assertEqual(browser.request(closed.location), before)
        with closing(reopened.connect()) as db:
            self.assertEqual(read_closeout(db, book_id), frozen)
            self.assertEqual(len(read_page_notes(db, sheet)), 4)

    def test_bad_position(self):
        _, sheet = self.sign_pair()
        self.assertEqual(self.note(sheet, 2, '保留').status, 303)
        for position in (0, 5, '-1', '2.0'):
            with self.subTest(position=position):
                self.assertEqual(self.note(sheet, position, '不能写入').status, 400)
        self.assertEqual(self.note(999, 1, '不存在的页').status, 404)
        closed = self.browser.request('/closeout', {'session': self.session})
        self.assertEqual(closed.status, 303)
        with closing(self.app.connect()) as db:
            only, = read_page_notes(db, sheet)
            frozen = read_closeout(db, int(closed.location.rsplit('/', 1)[1]))
        self.assertEqual((only.position, only.reference, only.body), (2, 'P2', '保留'))
        self.assertEqual(frozen.notes, (only,))

    def test_empty_book_and_unknown_resources(self):
        self.assertEqual(self.browser.request('/closeout', {'session': 'none'}).status, 404)
        closed = self.browser.request('/closeout', {'session': self.session})
        self.assertEqual(closed.status, 303)
        self.assertEqual(self.browser.request('/closeout', {'session': self.session}).location, closed.location)
        self.assertIn('收课时没有评语', self.browser.request(closed.location).html)
        with closing(self.app.connect()) as db:
            self.assertEqual(read_closeout(db, int(closed.location.rsplit('/', 1)[1])).notes, ())
        self.assertEqual(self.browser.request('/book/999').status, 404)
        self.assertEqual(self.browser.request('/sheet/999').status, 404)
        self.assertEqual(self.browser.request('/discussion/999').status, 404)
