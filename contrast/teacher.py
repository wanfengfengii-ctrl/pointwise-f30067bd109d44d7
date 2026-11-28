"""教师台对照讲评台账：启用、初拨、再拨、来件导入与收课核验。"""
from dataclasses import dataclass
from sqlite3 import Connection

from contrast import packets
from critique.photo_refs import resolve_photo_origin
from lesson.session import require_session
from press.sheets import UnknownSheet, read_sheet


class ContrastConflict(LookupError):
    """来件与已核事实冲突，或当前不允许该办理；原账保留。"""


@dataclass(frozen=True)
class GrantAmount:
    position: int
    total: int
    amount: int
    remaining: int | None


@dataclass(frozen=True)
class GrantRecord:
    id: int
    desk: str
    grant_no: int
    origin: str
    finished: bool
    amounts: tuple[GrantAmount, ...]


@dataclass(frozen=True)
class ContrastNoteRecord:
    id: int
    desk: str
    request_no: int
    left_position: int
    right_position: int
    left_reference: str
    right_reference: str
    body: str


@dataclass(frozen=True)
class ContrastSheetRecord:
    id: int
    session_id: str
    sheet_id: int
    positions: int
    grants: tuple[GrantRecord, ...]
    notes: tuple[ContrastNoteRecord, ...]


@dataclass(frozen=True)
class CloseoutBlockers:
    unfinished_grants: tuple[GrantRecord, ...]
    deficits: tuple[tuple[int, int], ...]


def _position_list(count: int) -> tuple[int, ...]:
    return tuple(range(1, count + 1))


def sheet_snapshot(db: Connection, sheet_id: int) -> tuple[dict, ...]:
    sheet = read_sheet(db, sheet_id)
    snapshot = []
    for group in sheet.groups:
        for photo in group.photos:
            snapshot.append({
                'position': photo.position,
                'group_id': group.group_id,
                'photo_id': photo.photo_id,
                'reference': photo.reference,
            })
    return tuple(sorted(snapshot, key=lambda item: item['position']))


def parse_amounts(text: str, *, expected: int | None = None) -> tuple[int, ...]:
    pieces = text.split()
    if not pieces:
        raise ValueError('请按格位填写整数。')
    amounts = []
    for piece in pieces:
        if not piece.isascii() or not piece.isdecimal():
            raise ValueError('额度须为非负整数。')
        value = int(piece)
        if value > 2**63 - 1:
            raise ValueError('额度超出范围。')
        amounts.append(value)
    if expected is not None and len(amounts) != expected:
        raise ValueError(f'本场签页有 {expected} 格，请逐格填写。')
    return tuple(amounts)


def find_contrast_sheet(db: Connection, session_id: str, sheet_id: int) -> ContrastSheetRecord | None:
    row = db.execute(
        'SELECT id, positions FROM contrast_sheets WHERE session_id = ? AND sheet_id = ?',
        (session_id, sheet_id),
    ).fetchone()
    if row is None:
        return None
    return _read_contrast_sheet(db, row[0], session_id, sheet_id, row[1])


def list_contrast_sheets(db: Connection, session_id: str) -> tuple[ContrastSheetRecord, ...]:
    rows = db.execute(
        'SELECT id, sheet_id, positions FROM contrast_sheets WHERE session_id = ? ORDER BY id',
        (session_id,),
    )
    return tuple(
        _read_contrast_sheet(db, row[0], session_id, row[1], row[2]) for row in rows
    )


def _read_contrast_sheet(
    db: Connection, record_id: int, session_id: str, sheet_id: int, positions: int,
) -> ContrastSheetRecord:
    grant_rows = db.execute(
        'SELECT id, desk, grant_no, origin, finished FROM contrast_grants '
        'WHERE contrast_sheet_id = ? ORDER BY desk, grant_no',
        (record_id,),
    )
    grants = []
    for grant_id, desk, grant_no, origin, finished in grant_rows:
        amount_rows = db.execute(
            'SELECT position, total, amount, remaining FROM contrast_grant_amounts '
            'WHERE grant_id = ? ORDER BY position',
            (grant_id,),
        )
        grants.append(GrantRecord(
            grant_id, desk, grant_no, origin, bool(finished),
            tuple(GrantAmount(*row) for row in amount_rows),
        ))
    note_rows = db.execute(
        'SELECT id, desk, request_no, left_position, right_position, left_reference, '
        'right_reference, body FROM contrast_notes WHERE contrast_sheet_id = ? ORDER BY id',
        (record_id,),
    )
    notes = tuple(ContrastNoteRecord(*row) for row in note_rows)
    return ContrastSheetRecord(record_id, session_id, sheet_id, positions, tuple(grants), notes)


def regrantable(record: ContrastSheetRecord) -> dict[int, int]:
    """甲桌初拨实际交回、可再拨给乙的逐格余额（取自归还件登记的余量）。"""
    initial_a = next(
        (grant for grant in record.grants if grant.desk == 'A' and grant.origin == 'initial'), None,
    )
    if initial_a is None or not initial_a.finished:
        return {}
    return {
        amount.position: (amount.remaining if amount.remaining is not None else amount.amount)
        for amount in initial_a.amounts
    }


def enable_contrast(
    db: Connection, session_id: str, sheet_id: int,
    totals: tuple[int, ...], a_amounts: tuple[int, ...], b_amounts: tuple[int, ...],
) -> ContrastSheetRecord:
    require_session(db, session_id)
    try:
        sheet = read_sheet(db, sheet_id)
    except UnknownSheet as exc:
        raise ContrastConflict(str(exc)) from exc
    if sheet.session_id != session_id:
        raise ContrastConflict('签页不属于该场次。')
    position_count = sum(len(group.photos) for group in sheet.groups)
    if not (len(totals) == len(a_amounts) == len(b_amounts) == position_count):
        raise ValueError(f'本场签页有 {position_count} 格，请逐格填写。')
    if any(value < 0 for value in (*totals, *a_amounts, *b_amounts)):
        raise ValueError('额度须为非负整数。')
    for position, total, a_value, b_value in zip(_position_list(position_count), totals, a_amounts, b_amounts):
        if a_value + b_value > total:
            raise ContrastConflict(f'第 {position} 格甲、乙初拨合计超过总额。')

    with db:
        db.execute('BEGIN IMMEDIATE')
        if find_contrast_sheet(db, session_id, sheet_id) is not None:
            raise ContrastConflict('该签页已启用对照讲评。')
        if db.execute(
            'SELECT 1 FROM books WHERE session_id = ?', (session_id,),
        ).fetchone() is not None:
            raise ContrastConflict('本场已收课，不能再启用对照讲评。')
        cursor = db.execute(
            'INSERT INTO contrast_sheets (session_id, sheet_id, positions) VALUES (?, ?, ?)',
            (session_id, sheet_id, position_count),
        )
        record_id = cursor.lastrowid
        positions = _position_list(position_count)
        for desk, grant_no, origin, amounts in (
            ('A', 1, 'initial', a_amounts), ('B', 1, 'initial', b_amounts),
        ):
            grant_id = db.execute(
                'INSERT INTO contrast_grants (contrast_sheet_id, desk, grant_no, origin) '
                'VALUES (?, ?, ?, ?)',
                (record_id, desk, grant_no, origin),
            ).lastrowid
            db.executemany(
                'INSERT INTO contrast_grant_amounts (grant_id, position, total, amount, remaining) '
                'VALUES (?, ?, ?, ?, NULL)',
                ((grant_id, position, total, amount)
                 for position, total, amount in zip(positions, totals, amounts)),
            )
        record = _read_contrast_sheet(db, record_id, session_id, sheet_id, position_count)
        snapshot = sheet_snapshot(db, sheet_id)
        for grant in record.grants:
            body = packets.build_grant_packet(
                session_id=session_id, sheet_id=sheet_id, desk=grant.desk, grant_no=grant.grant_no,
                origin=grant.origin, positions=positions,
                totals=tuple(amount.total for amount in grant.amounts),
                amounts=tuple(amount.amount for amount in grant.amounts),
                snapshot=snapshot,
            )
            _store_packet(db, _grant_key(record, grant), body, packets.GRANT)
        return record


def regrant_contrast(
    db: Connection, session_id: str, sheet_id: int, amounts: tuple[int, ...],
) -> ContrastSheetRecord:
    with db:
        db.execute('BEGIN IMMEDIATE')
        record = find_contrast_sheet(db, session_id, sheet_id)
        if record is None:
            raise ContrastConflict('该签页尚未启用对照讲评。')
        if len(amounts) != record.positions:
            raise ValueError(f'本场签页有 {record.positions} 格，请逐格填写。')
        initial_a = next(
            (grant for grant in record.grants if grant.desk == 'A' and grant.origin == 'initial'), None,
        )
        if initial_a is None or not initial_a.finished:
            raise ContrastConflict('甲桌初拨尚未结束并交回归还件，不能再拨。')
        if any(grant.origin == 'regrant' for grant in record.grants):
            raise ContrastConflict('该签页已经办理过一次再拨。')
        available = regrantable(record)
        for position, amount in zip(_position_list(record.positions), amounts):
            if amount < 0:
                raise ValueError('额度须为非负整数。')
            if amount > available[position]:
                raise ContrastConflict(
                    f'第 {position} 格可再拨余额只有 {available[position]} 份。',
                )
        totals = tuple(amount.total for amount in initial_a.amounts)
        grant_no = max(
            (grant.grant_no for grant in record.grants if grant.desk == 'B'), default=0,
        ) + 1
        grant_id = db.execute(
            'INSERT INTO contrast_grants (contrast_sheet_id, desk, grant_no, origin) VALUES (?, ?, ?, ?)',
            (record.id, 'B', grant_no, 'regrant'),
        ).lastrowid
        positions = _position_list(record.positions)
        db.executemany(
            'INSERT INTO contrast_grant_amounts (grant_id, position, total, amount, remaining) '
            'VALUES (?, ?, ?, ?, NULL)',
            ((grant_id, position, total, amount)
             for position, total, amount in zip(positions, totals, amounts)),
        )
        refreshed = _read_contrast_sheet(db, record.id, session_id, sheet_id, record.positions)
        grant = next(item for item in refreshed.grants if item.id == grant_id)
        body = packets.build_grant_packet(
            session_id=session_id, sheet_id=sheet_id, desk='B', grant_no=grant_no, origin='regrant',
            positions=positions, totals=totals, amounts=amounts,
            snapshot=sheet_snapshot(db, sheet_id),
        )
        _store_packet(db, _grant_key(refreshed, grant), body, packets.GRANT)
        return refreshed


def _grant_key(record: ContrastSheetRecord, grant: GrantRecord) -> str:
    return f'grant:{record.session_id}:{record.sheet_id}:{grant.desk}:{grant.grant_no}'


def _note_key(payload: dict) -> str:
    return (f"note:{payload['session']}:{payload['sheet']}:{payload['desk']}:"
            f"{payload['request']}")


def _finish_key(payload: dict) -> str:
    return (f"finish:{payload['session']}:{payload['sheet']}:{payload['desk']}:"
            f"{payload['grant']}")


def _store_packet(db: Connection, natural_key: str, body: bytes, kind: str) -> None:
    db.execute(
        'INSERT INTO contrast_packets (natural_key, hash, kind, body) VALUES (?, ?, ?, ?)',
        (natural_key, packets.packet_hash(body), kind, body),
    )


def read_packet(db: Connection, natural_key: str) -> bytes | None:
    row = db.execute(
        'SELECT body FROM contrast_packets WHERE natural_key = ?', (natural_key,),
    ).fetchone()
    return None if row is None else row[0]


def _require_int(payload: dict, key: str) -> int:
    value = payload.get(key)
    if type(value) is not int:
        raise packets.PacketError(f'报文字段 {key} 须为整数。')
    return value


def _verify_sheet_facts(db: Connection, payload: dict) -> ContrastSheetRecord:
    session_id = payload['session']
    sheet_id = _require_int(payload, 'sheet')
    require_session(db, session_id)
    try:
        sheet = read_sheet(db, sheet_id)
    except UnknownSheet as exc:
        raise ContrastConflict(str(exc)) from exc
    if sheet.session_id != session_id:
        raise ContrastConflict('来件签页不属于该场次。')
    record = find_contrast_sheet(db, session_id, sheet_id)
    if record is None:
        raise ContrastConflict('该签页尚未启用对照讲评。')
    return record


def _find_grant(record: ContrastSheetRecord, desk: str, grant_no: int) -> GrantRecord:
    for grant in record.grants:
        if grant.desk == desk and grant.grant_no == grant_no:
            return grant
    raise ContrastConflict(f'找不到 {desk} 桌第 {grant_no} 号分拨。')


def import_packet(db: Connection, body: bytes) -> ContrastSheetRecord:
    payload = packets.decode_packet(body)
    kind = payload['type']
    if kind not in (packets.NOTE, packets.FINISH):
        raise ContrastConflict('教师台只接收评语件或结束归还件，不接收拨件导入。')
    digest = packets.packet_hash(body)
    with db:
        db.execute('BEGIN IMMEDIATE')
        duplicate = db.execute(
            'SELECT natural_key FROM contrast_packets WHERE hash = ?', (digest,),
        ).fetchone()
        if duplicate is not None:
            natural_key = duplicate[0]
            sheet_id = int(natural_key.split(':')[2])
            record = find_contrast_sheet(db, payload['session'], sheet_id)
            return record
        if kind == packets.NOTE:
            return _import_note(db, payload, body, digest)
        return _import_finish(db, payload, body, digest)


def _import_note(db: Connection, payload: dict, body: bytes, digest: str) -> ContrastSheetRecord:
    record = _verify_sheet_facts(db, payload)
    desk = payload.get('desk')
    if desk not in ('A', 'B'):
        raise packets.PacketError('报文桌号须为 A 或 B。')
    request_no = _require_int(payload, 'request')
    if request_no <= 0:
        raise packets.PacketError('办理号须为正整数。')
    left = _require_int(payload, 'left')
    right = _require_int(payload, 'right')
    text = payload.get('body')
    if not isinstance(text, str) or not text.strip():
        raise packets.PacketError('评语正文不能为空。')
    if left == right or not (0 < left <= record.positions and 0 < right <= record.positions):
        raise ContrastConflict('评语须选择同页不同组的两个有效格位。')
    sheet = read_sheet(db, record.sheet_id)
    left_origin = resolve_photo_origin(sheet, left)
    right_origin = resolve_photo_origin(sheet, right)
    if left_origin.group_id == right_origin.group_id:
        raise ContrastConflict('两处格位须来自不同照片组。')
    expected = {
        'left_group': left_origin.group_id, 'left_photo': left_origin.photo_id,
        'left_reference': left_origin.reference,
        'right_group': right_origin.group_id, 'right_photo': right_origin.photo_id,
        'right_reference': right_origin.reference,
    }
    for key, value in expected.items():
        if payload.get(key) != value:
            raise ContrastConflict(f'来件 {key} 与教师台登记的原片出处不一致。')

    natural_key = _note_key(payload)
    existing = db.execute(
        'SELECT 1 FROM contrast_packets WHERE natural_key = ?', (natural_key,),
    ).fetchone()
    if existing is not None:
        raise ContrastConflict('同号办理参数与已核评语不一致。')

    # 两侧扣额须能各自查到所属分拨，且该分拨在对应格位确有额度。
    side_grants = []
    for side, position, grant_field in (
        ('L', left, 'left_grant'), ('R', right, 'right_grant'),
    ):
        grant_no = _require_int(payload, grant_field)
        grant = _find_grant(record, desk, grant_no)
        amount = next((item for item in grant.amounts if item.position == position), None)
        if amount is None or amount.amount <= 0:
            raise ContrastConflict(
                f'{desk} 桌第 {grant_no} 拨在第 {position} 格没有额度，整条评语退回。',
            )
        side_grants.append((side, position, grant, amount))

    # 按分拨统计已核评语，避免跨分拨串用额度。
    per_grant_used: dict[int, dict[int, int]] = {}
    for note in record.notes:
        if note.desk != desk:
            continue
        rows = db.execute(
            'SELECT side, grant_id, position FROM contrast_note_grants WHERE note_id = ?',
            (note.id,),
        )
        for _side, grant_id, grant_position in rows:
            per_grant_used.setdefault(grant_id, {})
            per_grant_used[grant_id][grant_position] = (
                per_grant_used[grant_id].get(grant_position, 0) + 1
            )
    for side, position, grant, amount in side_grants:
        used = per_grant_used.get(grant.id, {}).get(position, 0)
        if used + 1 > amount.amount:
            raise ContrastConflict(
                f'{desk} 桌第 {grant.grant_no} 拨第 {position} 格额度不足，整条评语退回。',
            )

    cursor = db.execute(
        'INSERT INTO contrast_notes (contrast_sheet_id, desk, request_no, left_position, right_position, '
        'left_group_id, left_photo_id, left_reference, right_group_id, right_photo_id, right_reference, body) '
        'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
        (record.id, desk, request_no, left, right, left_origin.group_id, left_origin.photo_id,
         left_origin.reference, right_origin.group_id, right_origin.photo_id,
         right_origin.reference, text),
    )
    note_id = cursor.lastrowid
    db.executemany(
        'INSERT INTO contrast_note_grants (note_id, side, grant_id, position) VALUES (?, ?, ?, ?)',
        ((note_id, side, grant.id, position) for side, position, grant, _amount in side_grants),
    )
    _store_packet(db, natural_key, body, packets.NOTE)
    return _read_contrast_sheet(db, record.id, record.session_id, record.sheet_id, record.positions)


def _import_finish(db: Connection, payload: dict, body: bytes, digest: str) -> ContrastSheetRecord:
    record = _verify_sheet_facts(db, payload)
    desk = payload.get('desk')
    if desk not in ('A', 'B'):
        raise packets.PacketError('报文桌号须为 A 或 B。')
    grant_no = _require_int(payload, 'grant')
    positions = payload.get('positions')
    remaining = payload.get('remaining')
    if (not isinstance(positions, list) or not isinstance(remaining, list)
            or len(positions) != len(remaining) != record.positions):
        raise packets.PacketError('结束件的格位与余量不完整。')
    if [value for value in positions if type(value) is not int] or positions != list(
        _position_list(record.positions),
    ):
        raise packets.PacketError('结束件格位须与原签页一致。')
    grant = _find_grant(record, desk, grant_no)
    natural_key = _finish_key(payload)
    if grant.finished:
        stored = read_packet(db, natural_key)
        if stored is None or packets.packet_hash(stored) != digest:
            raise ContrastConflict('同号结束件参数与已接纳归还件不一致。')
        return record
    # 评语件可能晚于结束件到达（两个结束件可在评语两侧到达），
    # 此处只核验本分拨实际持有额度格位的基本合法性；
    # 已用未交正文的欠件差额在收课时按分拨核算。
    usage = _granted_note_usage(db, record).get(grant.id, {})
    for amount, value in zip(grant.amounts, remaining):
        if type(value) is not int or value < 0:
            raise packets.PacketError('余量须为非负整数。')
        if amount.amount == 0:
            if value != 0:
                raise ContrastConflict(f'第 {amount.position} 格本拨无额度，余量须为 0。')
            continue
        if value > amount.amount:
            raise ContrastConflict(
                f'第 {amount.position} 格归还余量 {value} 超过原拨额度 {amount.amount}。',
            )
        if value + usage.get(amount.position, 0) > amount.amount:
            raise ContrastConflict(
                f'第 {amount.position} 格归还余量与本拨已核评语合计超过原拨额度。',
            )
    db.execute('UPDATE contrast_grants SET finished = 1 WHERE id = ?', (grant.id,))
    for amount, value in zip(grant.amounts, remaining):
        db.execute(
            'UPDATE contrast_grant_amounts SET remaining = ? WHERE grant_id = ? AND position = ?',
            (value, grant.id, amount.position),
        )
    _store_packet(db, natural_key, body, packets.FINISH)
    return _read_contrast_sheet(db, record.id, record.session_id, record.sheet_id, record.positions)


def _granted_note_usage(db: Connection, record: ContrastSheetRecord) -> dict[int, dict[int, int]]:
    """每个分拨各格已核评语实际扣用份数（按评语件登记的扣拨来源）。"""
    usage: dict[int, dict[int, int]] = {}
    note_ids = tuple(note.id for note in record.notes)
    if not note_ids:
        return usage
    placeholders = ','.join('?' for _ in note_ids)
    rows = db.execute(
        f'SELECT grant_id, position, COUNT(*) FROM contrast_note_grants '
        f'WHERE note_id IN ({placeholders}) GROUP BY grant_id, position',
        note_ids,
    )
    for grant_id, position, count in rows:
        usage.setdefault(grant_id, {})[position] = count
    return usage


def closeout_blockers(db: Connection, session_id: str) -> CloseoutBlockers | None:
    """返回阻止收课的事项；没有启用页时返回 None（走原收课路径）。"""
    records = list_contrast_sheets(db, session_id)
    if not records:
        return None
    unfinished = []
    deficits: dict[int, int] = {}
    for record in records:
        usage = _granted_note_usage(db, record)
        for grant in record.grants:
            if not grant.finished:
                unfinished.append(grant)
                continue
            grant_usage = usage.get(grant.id, {})
            for amount in grant.amounts:
                if amount.amount == 0:
                    continue
                # 归还件登记的已用份数，减去已交齐正文的份数，即欠件差额。
                spent = amount.amount - (amount.remaining or 0)
                missing = spent - grant_usage.get(amount.position, 0)
                if missing > 0:
                    deficits[amount.position] = deficits.get(amount.position, 0) + missing
    return CloseoutBlockers(tuple(unfinished), tuple(sorted(deficits.items())))


def save_contrast_book(db: Connection, session_id: str, book_id: int) -> None:
    ordered_notes = []
    for record in list_contrast_sheets(db, session_id):
        sheet = read_sheet(db, record.sheet_id)
        for note in record.notes:
            left_origin = resolve_photo_origin(sheet, note.left_position)
            right_origin = resolve_photo_origin(sheet, note.right_position)
            ordered_notes.append((
                record.sheet_id, note.left_position, note, left_origin, right_origin,
            ))
    # 每条对照评语在册中只列一次，按签页、桌号与原格位固定排序，
    # 使同册内条目的次序与到达先后无关、重开可复现。
    ordered_notes.sort(key=lambda item: (item[0], item[2].desk, item[1]))
    for ordinal, (sheet_id, _left, note, left_origin, right_origin) in enumerate(ordered_notes, 1):
        db.execute(
            'INSERT INTO contrast_book_notes (book_id, ordinal, desk, request_no, sheet_id, '
            'left_position, right_position, left_group_id, left_photo_id, left_reference, '
            'right_group_id, right_photo_id, right_reference, body) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (book_id, ordinal, note.desk, note.request_no, sheet_id,
             note.left_position, note.right_position, left_origin.group_id,
             left_origin.photo_id, left_origin.reference, right_origin.group_id,
             right_origin.photo_id, right_origin.reference, note.body),
        )


def read_contrast_book_notes(db: Connection, book_id: int):
    rows = db.execute(
        'SELECT ordinal, desk, request_no, sheet_id, left_position, right_position, '
        'left_group_id, left_photo_id, left_reference, right_group_id, right_photo_id, '
        'right_reference, body FROM contrast_book_notes WHERE book_id = ? ORDER BY ordinal',
        (book_id,),
    )
    return tuple(rows)


def note_would_block_single_entry(db: Connection, sheet_id: int) -> bool:
    return db.execute(
        'SELECT 1 FROM contrast_sheets WHERE sheet_id = ?', (sheet_id,),
    ).fetchone() is not None
