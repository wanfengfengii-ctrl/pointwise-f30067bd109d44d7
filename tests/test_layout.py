from contextlib import closing

from layout.revisions import read_layout
from lesson.groups import list_groups
from lesson.order import ordered_group_photos
from lesson.session import require_session
from tests import WorkshopCase


class LayoutTests(WorkshopCase):
    def test_ordered_cards(self):
        a, b, x, u, v = (self.ids[name] for name in ('A', 'B', 'X', 'U', 'V'))
        requested = [(v, u), (x, a), (b, x), (a, x)]
        self.assertEqual(self.layout(requested, ('2', '1', '2')).status, 303)
        with closing(self.app.connect()) as db:
            layout = read_layout(db, self.session)
            before = ordered_group_photos(db, self.session, a)
        self.assertEqual([(card.left_group, card.right_group) for card in layout.cards], requested)
        self.assertEqual([card.position for card in layout.cards], [1, 2, 3, 4])
        self.assertEqual(layout.labels, ('2', '1', '2'))
        self.assertEqual([photo.reference for photo in before], ['P1', 'P2', 'P3'])
        self.assertEqual(self.browser.request('/order', {
            'session': self.session, 'group': a, 'order': f'{before[2].id} {before[0].id} {before[1].id}',
        }).status, 303)
        page = self.browser.request('/prepare?session=weekend')
        self.assertEqual(page.status, 200)
        self.assertIn('\n'.join(f'{left} {right}' for left, right in requested), page.html)
        self.assertIn('可编排', page.html)
        with closing(self.app.connect()) as db:
            after = ordered_group_photos(db, self.session, a)
        self.assertEqual([photo.reference for photo in after], ['P3', 'P1', 'P2'])

    def test_reject_cross_session(self):
        self.assertEqual(self.browser.request('/session', {'session': 'other', 'title': '另场'}).status, 303)
        self.assertEqual(self.browser.request('/groups', {
            'session': 'other', 'title': '外场组', 'references': 'P3',
        }).status, 303)
        a, b, x = (self.ids[name] for name in ('A', 'B', 'X'))
        with closing(self.app.connect()) as db:
            outside, = list_groups(db, 'other')
            before = read_layout(db, self.session)
        for bad_card in ((b, outside.id), (b, b), (b, 9000), (b,), (b, a, x)):
            with self.subTest(card=bad_card):
                self.assertEqual(self.layout([(a, b), bad_card], ('Z',)).status, 400)
                with closing(self.app.connect()) as db:
                    self.assertEqual(read_layout(db, self.session), before)
                self.assertIn('可编排', self.browser.request('/prepare?session=weekend').html)

    def test_same_name_groups_and_atomic_registration(self):
        course = {'session': self.session, 'title': '街角'}
        for photo in ('P1', 'P5'):
            response = self.browser.request('/groups', {**course, 'references': photo})
            self.assertEqual(response.status, 303)
        with closing(self.app.connect()) as db:
            before = list_groups(db, self.session)
            one, two = [group for group in before if group.title == '街角']
            self.assertNotEqual(one.id, two.id)
            self.assertEqual((one.position, two.position), (6, 7))
            self.assertEqual(ordered_group_photos(db, self.session, one.id)[0].reference, 'P1')
            self.assertEqual(ordered_group_photos(db, self.session, two.id)[0].reference, 'P5')
        self.assertEqual(self.layout([(one.id, two.id)]).status, 303)
        with closing(self.app.connect()) as db:
            card, = read_layout(db, self.session).cards
            self.assertEqual((card.left_group, card.right_group), (one.id, two.id))
        response = self.browser.request('/groups', {**course, 'references': 'P1\nunknown'})
        self.assertEqual(response.status, 400)
        response = self.browser.request('/groups', {**course, 'session': 'absent', 'references': 'P1'})
        self.assertEqual(response.status, 404)
        self.assertEqual(self.browser.request('/session', {'session': self.session, 'title': '覆盖'}).status, 400)
        with closing(self.app.connect()) as db:
            self.assertEqual(list_groups(db, self.session), before)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM photos').fetchone(), (9,))
            self.assertEqual(require_session(db, self.session).title, '周末摄影讲评课')

    def test_invalid_photo_order(self):
        a, b = self.ids['A'], self.ids['B']
        with closing(self.app.connect()) as db:
            before = ordered_group_photos(db, self.session, a)
            foreign, = ordered_group_photos(db, self.session, b)
        p1, p2, p3 = (photo.id for photo in before)
        for wrong in ((p3, p1), (p1, p2, p2), (p1, p2, foreign.id), (p1, p2, 9000)):
            with self.subTest(order=wrong):
                reply = self.browser.request('/order', {
                    'session': self.session, 'group': a, 'order': ' '.join(map(str, wrong)),
                })
                self.assertEqual(reply.status, 400)
                with closing(self.app.connect()) as db:
                    self.assertEqual(ordered_group_photos(db, self.session, a), before)
