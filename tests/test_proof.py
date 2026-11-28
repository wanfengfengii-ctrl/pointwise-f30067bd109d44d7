from contextlib import closing
from urllib.parse import urlencode

from press.sheets import read_sheet
from tests import PaperForms, WorkshopCase, choices


class ProofTests(WorkshopCase):
    def test_joint_options(self):
        a, b, x = (self.ids[name] for name in ('A', 'B', 'X'))
        page = self.preview('A', 'B')
        self.assertEqual(page.status, 200)
        before = self.press_state()
        mixed = [('session', self.session), ('group', a), ('label', '1'), ('group', b), ('label', '2')]
        rejected = self.browser.request('/sign', mixed)
        actual_actions = [choices(action) for action in PaperForms(page.html).actions]
        with self.subTest(surface='校样和事务裁决'):
            self.assertEqual(
                (actual_actions, rejected.status, self.press_state()),
                ([((a, '1'), (b, '1')), ((a, '2'), (b, '2'))], 409, before),
                'ANON_PAIR_NOT_EXTENDABLE',
            )
        if rejected.status != 409:
            return
        signed = self.browser.request('/sign', self.action_for(page, [('A', '1'), ('B', '1')]))
        self.assertEqual(signed.status, 303)
        self.assertEqual([choices(action) for action in PaperForms(self.preview('X').html).actions], [((x, '2'),)])
        paper = self.browser.request(signed.location)
        self.assertEqual(paper.status, 200)
        self.assertEqual(paper.html.count('代号 1'), 2)
        self.assertIn('data-position="4"', paper.html)
        self.assertNotIn('P4', paper.html)
        self.assertNotIn(f'#{a}', paper.html)

    def test_plate_order_and_second_complete_action(self):
        a, b, x = (self.ids[name] for name in ('A', 'B', 'X'))
        self.assertEqual(self.layout([(a, x), (x, b)], ('2', '1', '2')).status, 303)
        page = self.preview('B', 'A', labels=('2', '2'))
        self.assertEqual(page.status, 200)
        self.assertIn('当前选择', page.html)
        actions = PaperForms(page.html).actions
        self.assertEqual([choices(action) for action in actions], [((b, '2'), (a, '2')), ((b, '1'), (a, '1'))])
        signed = self.browser.request('/sign', actions[0])
        self.assertEqual(signed.status, 303)
        with closing(self.app.connect()) as db:
            sheet = read_sheet(db, int(signed.location.rsplit('/', 1)[1]))
        self.assertEqual([(group.group_id, group.label) for group in sheet.groups], [(b, '2'), (a, '2')])
        self.assertEqual([choices(action) for action in PaperForms(self.preview('X').html).actions], [((x, '1'),)])

    def test_stale_choice_invalid(self):
        a, b, x, u, v = (self.ids[name] for name in ('A', 'B', 'X', 'U', 'V'))
        starting = [(a, u), (b, v)]
        self.assertEqual(self.layout(starting).status, 303)
        old = self.action_for(self.preview('A', 'B'), [('A', '1'), ('B', '2')])
        self.assertEqual(self.layout(starting + [(a, x), (x, b)]).status, 303)
        before = self.press_state()
        conflict = self.browser.request('/sign', old)
        self.assertEqual((conflict.status, self.press_state()), (409, before), 'ANON_PAIR_NOT_EXTENDABLE')
        forms = PaperForms(conflict.html)
        self.assertEqual(tuple(forms.original), ((a, '1'), (b, '2')))
        self.assertEqual([choices(action) for action in forms.actions], [((a, '1'), (b, '1')), ((a, '2'), (b, '2'))])
        signed = self.browser.request('/sign', self.action_for(conflict, [('A', '2'), ('B', '2')]))
        self.assertEqual(signed.status, 303)
        self.assertEqual(self.press_state()[1], {a: '2', b: '2'})
        self.assertEqual([choices(action) for action in PaperForms(self.preview('X').html).actions], [((x, '1'),)])
        self.assertEqual(self.browser.request(signed.location).html.count('代号 2'), 2)

    def test_stale_choice_valid(self):
        a, b, x, u, v = (self.ids[name] for name in ('A', 'B', 'X', 'U', 'V'))
        self.assertEqual(self.layout([(a, u)]).status, 303)
        old = self.action_for(self.preview('A', 'B'), [('A', '1'), ('B', '2')])
        self.assertEqual(self.layout([(a, u), (x, v)]).status, 303)
        response = self.browser.request('/sign', old)
        self.assertEqual(response.status, 303)
        sheet_id = int(response.location.rsplit('/', 1)[1])
        self.assertEqual(self.press_state(), ((sheet_id,), {a: '1', b: '2'}))
        with closing(self.app.connect()) as db:
            frozen = read_sheet(db, sheet_id)
        self.assertEqual([(group.group_id, group.label) for group in frozen.groups], [(a, '1'), (b, '2')])
        self.assertEqual([photo.reference for group in frozen.groups for photo in group.photos], ['P1', 'P2', 'P3', 'P4'])
        self.assertIn('代号 2', self.browser.request(response.location).html)

    def test_no_layout(self):
        a, b, x = (self.ids[name] for name in ('A', 'B', 'X'))
        self.assertEqual(self.layout([]).status, 303)
        signed = self.browser.request('/sign', self.action_for(self.preview('A'), [('A', '1')]))
        self.assertEqual(signed.status, 303)
        paper = self.browser.request(signed.location)
        old = self.action_for(self.preview('B'), [('B', '2')])
        self.assertEqual(self.layout([(a, x), (x, b)]).status, 303)
        self.assertEqual([choices(action) for action in PaperForms(self.preview('B').html).actions], [((b, '1'),)])
        self.assertEqual(self.layout([(a, x), (x, b), (a, b)]).status, 303)
        snapshot = self.press_state()
        page = self.preview('B')
        self.assertEqual(page.status, 200)
        self.assertIn('当前编排无解', page.html)
        self.assertEqual(PaperForms(page.html).actions, [])
        conflict = self.browser.request('/sign', old)
        self.assertEqual(conflict.status, 409)
        self.assertIn('当前编排无解', conflict.html)
        forms = PaperForms(conflict.html)
        self.assertEqual(forms.original, [(b, '2')])
        self.assertEqual(forms.actions, [])
        self.assertEqual(self.press_state(), snapshot)
        self.assertEqual(self.browser.request(signed.location), paper)
        self.assertEqual(self.layout([], ('2', '3')).status, 303)
        self.assertIn('当前编排无解', self.preview('B').html)
        self.assertEqual(self.browser.request(signed.location), paper)

    def test_empty_and_malformed_selections(self):
        a = self.ids['A']
        empty = self.preview()
        self.assertEqual(empty.status, 200)
        self.assertEqual(PaperForms(empty.html).actions, [])
        unknown = self.browser.request('/preview?' + urlencode({'session': self.session, 'group': 9000}))
        self.assertEqual(unknown.status, 404)
        self.assertEqual(PaperForms(unknown.html).actions, [])
        for fields in (
            [('session', self.session)],
            [('session', self.session), ('group', a)],
            [('session', self.session), ('group', a), ('group', a), ('label', '1'), ('label', '2')],
        ):
            self.assertEqual(self.browser.request('/sign', fields).status, 400)
        self.assertEqual(self.press_state(), ((), {}))
        self.assertEqual(self.layout([], ()).status, 303)
        self.assertIn('当前编排无解', self.preview('A').html)
        self.assertEqual(self.browser.request('/session', {'session': 'empty', 'title': '空场'}).status, 303)
        self.assertIn('可编排', self.browser.request('/prepare?session=empty').html)
        empty_scene = self.browser.request('/preview?session=empty')
        self.assertEqual(PaperForms(empty_scene.html).actions, [])
        self.assertNotIn('当前编排无解', empty_scene.html)

    def test_exact_labels_round_trip(self):
        a = self.ids['A']
        first, second = ' 甲&"+ ', '甲&"+'
        self.assertEqual(self.layout([], (first, second, first)).status, 303)
        page = self.preview('A')
        self.assertEqual([choices(action) for action in PaperForms(page.html).actions], [((a, first),), ((a, second),)])
        signed = self.browser.request('/sign', self.action_for(page, [('A', first)]))
        self.assertEqual(signed.status, 303)
        self.assertEqual(self.press_state()[1], {a: first})
