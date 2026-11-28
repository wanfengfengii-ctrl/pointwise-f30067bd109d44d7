import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from contrast import packets
from contrast.desk import (
    DeskConflict, desk_remaining, finish_grant, import_grant, record_note,
)
from contrast.pages import render_contrast_page, render_desk_page
from contrast.teacher import (
    ContrastConflict, closeout_blockers, enable_contrast, find_contrast_sheet, import_packet,
    regrant_contrast, regrantable,
)
from tests import Browser, WorkshopCase
from workbench.runtime import create_application


class ContrastFixture(WorkshopCase):
    def enable(self, *, total=(1, 1, 1, 1), a=(1, 1, 0, 1), b=(0, 0, 1, 0)):
        signed = self.browser.request('/sign', self.action_for(
            self.preview('A', 'B'), [('A', '1'), ('B', '1')],
        ))
        self.assertEqual(signed.status, 303)
        sheet = int(signed.location.rsplit('/', 1)[-1])
        with closing(self.app.connect()) as db:
            enable_contrast(db, self.session, sheet, total, a, b)
        return sheet


class TeacherContrastTests(ContrastFixture):
    def test_enable_creates_two_initial_grants_and_packets(self):
        sheet = self.enable()
        with closing(self.app.connect()) as db:
            record = find_contrast_sheet(db, self.session, sheet)
            self.assertEqual(len(record.grants), 2)
            desks = {grant.desk: grant for grant in record.grants}
            self.assertEqual([g.amount for g in desks['A'].amounts], [1, 1, 0, 1])
            self.assertEqual([g.amount for g in desks['B'].amounts], [0, 0, 1, 0])
            for grant in record.grants:
                key = f'grant:{self.session}:{sheet}:{grant.desk}:{grant.grant_no}'
                packet = packets.decode_packet(
                    db.execute(
                        'SELECT body FROM contrast_packets WHERE natural_key = ?', (key,),
                    ).fetchone()[0],
                )
                self.assertEqual(packet['amounts'], [g.amount for g in grant.amounts])
                self.assertEqual(len(packet['snapshot']), 4)

    def test_initial_grant_sum_over_total_conflicts(self):
        signed = self.browser.request('/sign', self.action_for(
            self.preview('A', 'B'), [('A', '1'), ('B', '1')],
        ))
        sheet = int(signed.location.rsplit('/', 1)[-1])
        with closing(self.app.connect()) as db:
            with self.assertRaises(ContrastConflict):
                enable_contrast(db, self.session, sheet, (1, 1, 1, 1), (1, 1, 1, 1), (1, 0, 0, 0))
            self.assertIsNone(find_contrast_sheet(db, self.session, sheet))

    def test_regrant_requires_finished_a_and_respects_remaining(self):
        sheet = self.enable()
        with closing(self.app.connect()) as db:
            with self.assertRaises(ContrastConflict):
                regrant_contrast(db, self.session, sheet, (1, 0, 0, 0))

    def _finish_a_with_note(self, sheet):
        with closing(self.app.connect()) as db:
            grant_a = db.execute(
                "SELECT body FROM contrast_packets WHERE natural_key = ?",
                (f'grant:{self.session}:{sheet}:A:1',),
            ).fetchone()[0]
        desk_db_path = self.path.with_name('desk-a.sqlite3')
        desk_app = create_application(desk_db_path, seed=False, desk='A')
        with closing(desk_app.connect()) as db:
            import_grant(db, grant_a, 'A')
            record_note(db, 'A', sheet, 1, 2, 4, '甲桌对照评语')
            finish = finish_grant(db, 'A', 1)
        with closing(self.app.connect()) as db:
            import_packet(db, finish)
        return desk_app

    def test_regrant_amounts_and_single_opportunity(self):
        sheet = self.enable()
        self._finish_a_with_note(sheet)
        with closing(self.app.connect()) as db:
            record = find_contrast_sheet(db, self.session, sheet)
            self.assertEqual(regrantable(record), {1: 1, 2: 0, 3: 0, 4: 0})
            with self.assertRaises(ContrastConflict):
                regrant_contrast(db, self.session, sheet, (0, 0, 0, 1))
            regrant_contrast(db, self.session, sheet, (1, 0, 0, 0))
            with self.assertRaises(ContrastConflict):
                regrant_contrast(db, self.session, sheet, (1, 0, 0, 0))

    def test_note_import_checks_quota_and_origin_facts(self):
        sheet = self.enable()
        desk_app = self._finish_a_with_note(sheet)
        with closing(desk_app.connect()) as db:
            note_body = db.execute(
                'SELECT packet FROM desk_notes WHERE request_no = 1',
            ).fetchone()[0]
        with closing(self.app.connect()) as db:
            import_packet(db, note_body)
            record = find_contrast_sheet(db, self.session, sheet)
            self.assertEqual(len(record.notes), 1)
            # 原件重投幂等，不重复录评。
            import_packet(db, note_body)
            self.assertEqual(len(find_contrast_sheet(db, self.session, sheet).notes), 1)
            # 同号改参冲突。
            tampered = note_body.replace('甲桌对照评语'.encode(), '篡改'.encode())
            with self.assertRaises((ContrastConflict, packets.PacketError)):
                import_packet(db, tampered)

    def test_closeout_blockers_report_deficits_and_unfinished(self):
        sheet = self.enable()
        self._finish_a_with_note(sheet)
        with closing(self.app.connect()) as db:
            # 只有结束件、没有评语件：第 2、4 格各欠一份。
            blockers = closeout_blockers(db, self.session)
            self.assertEqual(blockers.deficits, ((2, 1), (4, 1)))
            self.assertTrue(any(g.desk == 'B' for g in blockers.unfinished_grants))


class DeskContrastTests(ContrastFixture):
    def setUp(self):
        super().setUp()
        self.desk_path = self.path.with_name('desk-a.sqlite3')
        self.desk_app = create_application(self.desk_path, seed=False, desk='A')

    def _grant_bytes(self, sheet, desk, grant_no):
        with closing(self.app.connect()) as db:
            return db.execute(
                'SELECT body FROM contrast_packets WHERE natural_key = ?',
                (f'grant:{self.session}:{sheet}:{desk}:{grant_no}',),
            ).fetchone()[0]

    def test_desk_rejects_wrong_desk_packet(self):
        sheet = self.enable()
        grant_b = self._grant_bytes(sheet, 'B', 1)
        with closing(self.desk_app.connect()) as db:
            with self.assertRaises(DeskConflict):
                import_grant(db, grant_b, 'A')

    def test_desk_rejects_non_grant_packet_and_teacher_rejects_grant_import(self):
        sheet = self.enable()
        # 讲评桌只接收拨件，评语件/结束件导入被拒。
        finish_body = packets.build_finish_packet(
            session_id=self.session, sheet_id=sheet, desk='A', grant_no=1,
            positions=(1, 2, 3, 4), remaining=(0, 0, 0, 0),
        )
        with closing(self.desk_app.connect()) as db:
            with self.assertRaises(packets.PacketError):
                import_grant(db, finish_body, 'A')
        # 教师台不接收拨件导入。
        grant_a = self._grant_bytes(sheet, 'A', 1)
        with closing(self.app.connect()) as db:
            with self.assertRaises(ContrastConflict):
                import_packet(db, grant_a)

    def test_note_deducts_and_rejects_insufficient(self):
        sheet = self.enable()
        with closing(self.desk_app.connect()) as db:
            import_grant(db, self._grant_bytes(sheet, 'A', 1), 'A')
            record_note(db, 'A', sheet, 7, 2, 4, '首条')
            self.assertEqual(desk_remaining(db, self.session, sheet), {1: 1, 2: 0, 3: 0, 4: 0})
            # 第 2、4 格已无余额，整条退回。
            with self.assertRaises(DeskConflict):
                record_note(db, 'A', sheet, 8, 1, 2, '不应办成')
            # 同号同参复领，返回原记录，不二次扣额。
            again = record_note(db, 'A', sheet, 7, 2, 4, '首条')
            self.assertEqual(again.request_no, 7)
            self.assertEqual(desk_remaining(db, self.session, sheet), {1: 1, 2: 0, 3: 0, 4: 0})
            # 同号改参 409。
            with self.assertRaises(DeskConflict):
                record_note(db, 'A', sheet, 7, 2, 4, '改了正文')

    def test_finished_grant_cannot_fund_new_note(self):
        sheet = self.enable()
        with closing(self.desk_app.connect()) as db:
            import_grant(db, self._grant_bytes(sheet, 'A', 1), 'A')
            record_note(db, 'A', sheet, 1, 2, 4, '首条')
            first_finish = finish_grant(db, 'A', 1)
            # 结束件按拨号复领，字节固定。
            self.assertEqual(finish_grant(db, 'A', 1), first_finish)
            # 结束后未用的第 1 格不能再首次扣用。
            with self.assertRaises(DeskConflict):
                record_note(db, 'A', sheet, 2, 1, 2, '结束后')

    def test_desk_identity_persists_and_mismatch_rejected(self):
        sheet = self.enable()
        with closing(self.desk_app.connect()) as db:
            import_grant(db, self._grant_bytes(sheet, 'A', 1), 'A')
        # 先经一次请求确保桌号身份落库。
        self.assertEqual(Browser(self.desk_app).request('/desk').status, 200)
        reopened = create_application(self.desk_path, seed=False, desk='A')
        with closing(reopened.connect()) as db:
            self.assertEqual(desk_remaining(db, self.session, sheet), {1: 1, 2: 1, 3: 0, 4: 1})
        wrong = create_application(self.desk_path, seed=False, desk='B')
        self.assertEqual(Browser(wrong).request('/desk').status, 409)


class DeskHttpTests(ContrastFixture):
    def test_desk_routes_and_conflict_echo_remaining(self):
        sheet = self.enable()
        desk_path = self.path.with_name('desk-b.sqlite3')
        desk_app = create_application(desk_path, seed=False, desk='B')
        browser = Browser(desk_app)
        root = browser.request('/')
        self.assertEqual(root.status, 303)
        self.assertEqual(browser.request('/desk').status, 200)
        with closing(self.app.connect()) as db:
            grant = db.execute(
                'SELECT body FROM contrast_packets WHERE natural_key = ?',
                (f'grant:{self.session}:{sheet}:B:1',),
            ).fetchone()[0]
        # 乙初拨只在第 3 格有一份，尝试 3、4 格应 409 并回显余量。
        boundary = '----testboundary'
        body = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="packet"; '
            f'filename="p.bin"\r\nContent-Type: application/octet-stream\r\n\r\n'
        ).encode() + grant + f'\r\n--{boundary}--\r\n'.encode()
        from io import BytesIO
        from wsgiref.util import setup_testing_defaults
        environ = {}
        setup_testing_defaults(environ)
        environ.update(
            REQUEST_METHOD='POST', PATH_INFO='/desk/import',
            CONTENT_TYPE=f'multipart/form-data; boundary={boundary}',
            CONTENT_LENGTH=str(len(body)),
        )
        environ['wsgi.input'] = BytesIO(body)
        response = {}
        list(desk_app(environ, lambda s, h: response.update(status=int(s.split()[0]), headers=dict(h))))
        self.assertEqual(response['status'], 303)
        conflict = browser.request('/desk/note', {
            'sheet': sheet, 'request': '1', 'left': '3', 'right': '4', 'body': '不够',
        })
        self.assertEqual(conflict.status, 409)
        self.assertIn('data-desk-remaining', conflict.html)


class EnabledSheetGuardTests(ContrastFixture):
    def test_single_position_entry_blocked_for_enabled_sheet(self):
        sheet = self.enable()
        reply = self.browser.request('/note', {
            'sheet': sheet, 'position': 1, 'body': '单格写入应被拒',
        })
        self.assertEqual(reply.status, 409)

    def test_ordinary_session_without_enabled_sheet_keeps_old_rules(self):
        # 未启用对照的场次仍可单格录评与空册收课。
        reply = self.browser.request('/closeout', {'session': self.session})
        self.assertEqual(reply.status, 303)


class CrossGrantTests(ContrastFixture):
    def test_combines_two_b_grants_and_reconciles_per_grant(self):
        # 甲初拨只在第 4 格且不用，结束后整额再拨给乙；
        # 乙合用再拨（第 4 格）与初拨（第 3 格），两格跨组。
        signed = self.browser.request('/sign', self.action_for(
            self.preview('A', 'B'), [('A', '1'), ('B', '1')],
        ))
        sheet = int(signed.location.rsplit('/', 1)[-1])
        with closing(self.app.connect()) as db:
            enable_contrast(
                db, self.session, sheet,
                (1, 1, 1, 1), (0, 0, 0, 1), (0, 0, 1, 0),
            )

        def grant_bytes(desk, grant_no):
            with closing(self.app.connect()) as db:
                return db.execute(
                    'SELECT body FROM contrast_packets WHERE natural_key = ?',
                    (f'grant:{self.session}:{sheet}:{desk}:{grant_no}',),
                ).fetchone()[0]

        desk_a = create_application(self.path.with_name('a.sqlite3'), seed=False, desk='A')
        with closing(desk_a.connect()) as db:
            import_grant(db, grant_bytes('A', 1), 'A')
            finish_a = finish_grant(db, 'A', 1)
        with closing(self.app.connect()) as db:
            import_packet(db, finish_a)
            self.assertEqual(regrantable(find_contrast_sheet(db, self.session, sheet)),
                             {1: 0, 2: 0, 3: 0, 4: 1})
            regrant_contrast(db, self.session, sheet, (0, 0, 0, 1))

        desk_b = create_application(self.path.with_name('b.sqlite3'), seed=False, desk='B')
        with closing(desk_b.connect()) as db:
            import_grant(db, grant_bytes('B', 2), 'B')
            import_grant(db, grant_bytes('B', 1), 'B')
            note = record_note(db, 'B', sheet, 1, 3, 4, '乙桌合用两拨')
            grant_numbers = dict(db.execute('SELECT id, grant_no FROM desk_grants'))
            sides = {side: grant_numbers[gid] for side, _pos, gid in note.shares}
            self.assertEqual(sides, {'L': 1, 'R': 2})
            self.assertEqual(desk_remaining(db, self.session, sheet), {1: 0, 2: 0, 3: 0, 4: 0})
            note_packet = db.execute(
                'SELECT packet FROM desk_notes WHERE id = ?', (note.id,),
            ).fetchone()[0]
            finish_b1 = finish_grant(db, 'B', 1)
            finish_b2 = finish_grant(db, 'B', 2)

        with closing(self.app.connect()) as db:
            # 结束件与评语乱序到达，仍能按分拨精确对账。
            import_packet(db, finish_b1)
            import_packet(db, note_packet)
            import_packet(db, finish_b2)
            blockers = closeout_blockers(db, self.session)
            self.assertEqual(blockers.deficits, ())
            self.assertEqual(blockers.unfinished_grants, ())
            import_packet(db, note_packet)
            self.assertEqual(len(find_contrast_sheet(db, self.session, sheet).notes), 1)


class PacketEncodingTests(unittest.TestCase):
    def test_grant_packet_round_trip_and_hash_stable(self):
        snapshot = (
            {'position': 1, 'group_id': 1, 'photo_id': 1, 'reference': 'P1'},
            {'position': 2, 'group_id': 1, 'photo_id': 2, 'reference': 'P2'},
        )
        body = packets.build_grant_packet(
            session_id='s', sheet_id=1, desk='A', grant_no=1, origin='initial',
            positions=(1, 2), totals=(1, 1), amounts=(1, 0), snapshot=snapshot,
        )
        payload = packets.decode_packet(body)
        self.assertEqual(payload['type'], packets.GRANT)
        self.assertEqual(packets.packet_hash(body), packets.packet_hash(body))
        with self.assertRaises(packets.PacketError):
            packets.decode_packet(b'{"magic": "wrong"}')

    def test_pages_render_without_enabled_sheets(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'empty.sqlite3'
            app = create_application(path, seed=False)
            with closing(app.connect()) as db:
                html = render_contrast_page('weekend', (), ())
                self.assertIn('启用对照讲评', html)
            desk = create_application(path.with_name('desk.sqlite3'), seed=False, desk='A')
            with closing(desk.connect()) as db:
                self.assertIn('A 桌办理台', render_desk_page(db, 'A'))


if __name__ == '__main__':
    unittest.main()
