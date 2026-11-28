"""讲评桌（甲 A、乙 B）本地台账：领拨、录评扣额、结束与原件复领。"""
from dataclasses import dataclass
from sqlite3 import Connection

from contrast import packets


class DeskConflict(LookupError):
    """桌端业务冲突：额度不足、同号改参或来件错桌错页；原账保留。"""


@dataclass(frozen=True)
class DeskGrant:
    id: int
    session_id: str
    sheet_id: int
    grant_no: int
    origin: str
    finished: bool
    amounts: dict[int, int]


@dataclass(frozen=True)
class DeskPosition:
    session_id: str
    sheet_id: int
    position: int
    group_id: int
    photo_id: int
    reference: str


@dataclass(frozen=True)
class DeskNote:
    id: int
    session_id: str
    sheet_id: int
    request_no: int
    left_position: int
    right_position: int
    body: str
    shares: tuple[tuple[str, int, int], ...]


def ensure_desk_identity(db: Connection, desk: str) -> None:
    row = db.execute('SELECT desk FROM desk_identity WHERE id = 1').fetchone()
    if row is None:
        db.execute('INSERT INTO desk_identity (id, desk) VALUES (1, ?)', (desk,))
    elif row[0] != desk:
        raise DeskConflict(f'本库原属 {row[0]} 桌，不能按 {desk} 桌重开。')


def read_desk_identity(db: Connection) -> str | None:
    row = db.execute('SELECT desk FROM desk_identity WHERE id = 1').fetchone()
    return None if row is None else row[0]


def list_grants(db: Connection, session_id: str, sheet_id: int) -> tuple[DeskGrant, ...]:
    rows = db.execute(
        'SELECT id, grant_no, origin, finished FROM desk_grants '
        'WHERE session_id = ? AND sheet_id = ? ORDER BY grant_no',
        (session_id, sheet_id),
    )
    grants = []
    for grant_id, grant_no, origin, finished in rows:
        amounts = dict(db.execute(
            'SELECT position, amount FROM desk_grant_amounts WHERE grant_id = ?',
            (grant_id,),
        ))
        grants.append(DeskGrant(
            grant_id, session_id, sheet_id, grant_no, origin, bool(finished), amounts,
        ))
    return tuple(grants)


def list_sheets(db: Connection) -> tuple[tuple[str, int], ...]:
    rows = db.execute(
        'SELECT DISTINCT session_id, sheet_id FROM desk_grants ORDER BY sheet_id, session_id',
    )
    return tuple((session_id, sheet_id) for session_id, sheet_id in rows)


def _used_by_position(db: Connection, grant_id: int) -> dict[int, int]:
    rows = db.execute(
        'SELECT position, COUNT(*) FROM desk_note_shares WHERE grant_id = ? GROUP BY position',
        (grant_id,),
    )
    used = {}
    for position, count in rows:
        used[position] = count
    return used


def grant_remaining(db: Connection, grant: DeskGrant) -> dict[int, int]:
    used = _used_by_position(db, grant.id)
    return {
        position: grant.amounts[position] - used.get(position, 0)
        for position in grant.amounts
    }


def desk_remaining(db: Connection, session_id: str, sheet_id: int) -> dict[int, int]:
    positions = {
        row[0] for row in db.execute(
            'SELECT position FROM desk_sheet_positions WHERE session_id = ? AND sheet_id = ?',
            (session_id, sheet_id),
        )
    }
    remaining = {position: 0 for position in positions}
    for grant in list_grants(db, session_id, sheet_id):
        for position, value in grant_remaining(db, grant).items():
            remaining[position] = remaining.get(position, 0) + value
    return remaining


def import_grant(db: Connection, body: bytes, desk: str) -> DeskGrant:
    payload = packets.decode_packet(body)
    packets.require_type(payload, packets.GRANT)
    if payload.get('desk') != desk:
        raise DeskConflict('拨件桌号与本桌不符，错桌拨件不能导入。')
    session_id = payload['session']
    sheet_id = payload['sheet']
    grant_no = payload['grant']
    positions = payload['positions']
    totals = payload['totals']
    amounts = payload['amounts']
    snapshot = payload.get('snapshot')
    if not (isinstance(positions, list) and isinstance(totals, list) and isinstance(amounts, list)):
        raise packets.PacketError('拨件格位与额度不完整。')
    if not (len(positions) == len(totals) == len(amounts)) or not positions:
        raise packets.PacketError('拨件格位与额度长度不一致。')
    if any(type(value) is not int for value in (*positions, *totals, *amounts)):
        raise packets.PacketError('拨件额度须为整数。')
    if not isinstance(snapshot, list) or len(snapshot) != len(positions):
        raise packets.PacketError('拨件缺少签页出处快照。')
    for item in snapshot:
        if not isinstance(item, dict) or set(item) != {
            'position', 'group_id', 'photo_id', 'reference',
        } or any(type(item[key]) is not int for key in ('position', 'group_id', 'photo_id')):
            raise packets.PacketError('签页出处快照字段不合法。')
        if not isinstance(item['reference'], str) or not item['reference']:
            raise packets.PacketError('签页出处快照缺少相册引用。')
    if [item['position'] for item in snapshot] != positions:
        raise packets.PacketError('签页出处快照与格位不一致。')

    digest = packets.packet_hash(body)
    with db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute('SELECT 1 FROM desk_packets WHERE hash = ?', (digest,)).fetchone():
            return _find_grant(db, session_id, sheet_id, grant_no)
        existing = db.execute(
            'SELECT id FROM desk_grants WHERE session_id = ? AND sheet_id = ? AND grant_no = ?',
            (session_id, sheet_id, grant_no),
        ).fetchone()
        if existing is not None:
            raise DeskConflict('同号分拨参数与已领拨件不一致。')
        for item in snapshot:
            stored = db.execute(
                'SELECT group_id, photo_id, reference FROM desk_sheet_positions '
                'WHERE session_id = ? AND sheet_id = ? AND position = ?',
                (session_id, sheet_id, item['position']),
            ).fetchone()
            if stored is not None and stored != (
                item['group_id'], item['photo_id'], item['reference'],
            ):
                raise DeskConflict('同页格位的原片出处与已领拨件不一致。')
        cursor = db.execute(
            'INSERT INTO desk_grants (session_id, sheet_id, grant_no, origin, finished) '
            'VALUES (?, ?, ?, ?, 0)',
            (session_id, sheet_id, grant_no, payload['origin']),
        )
        grant_id = cursor.lastrowid
        db.executemany(
            'INSERT INTO desk_grant_amounts (grant_id, position, amount) VALUES (?, ?, ?)',
            ((grant_id, position, amount)
             for position, amount in zip(positions, amounts, strict=True)),
        )
        for item in snapshot:
            db.execute(
                'INSERT INTO desk_sheet_positions '
                '(session_id, sheet_id, position, group_id, photo_id, reference) '
                'VALUES (?, ?, ?, ?, ?, ?) '
                'ON CONFLICT(session_id, sheet_id, position) DO NOTHING',
                (session_id, sheet_id, item['position'], item['group_id'],
                 item['photo_id'], item['reference']),
            )
        db.execute(
            'INSERT INTO desk_packets (hash, grant_id, body) VALUES (?, ?, ?)',
            (digest, grant_id, body),
        )
        return _find_grant(db, session_id, sheet_id, grant_no)


def _find_grant(db: Connection, session_id: str, sheet_id: int, grant_no: int) -> DeskGrant:
    row = db.execute(
        'SELECT id, origin, finished FROM desk_grants '
        'WHERE session_id = ? AND sheet_id = ? AND grant_no = ?',
        (session_id, sheet_id, grant_no),
    ).fetchone()
    if row is None:
        raise DeskConflict(f'找不到第 {grant_no} 号分拨。')
    amounts = dict(db.execute(
        'SELECT position, amount FROM desk_grant_amounts WHERE grant_id = ?', (row[0],),
    ))
    return DeskGrant(row[0], session_id, sheet_id, grant_no, row[1], bool(row[2]), amounts)


def read_positions(db: Connection, session_id: str, sheet_id: int) -> tuple[DeskPosition, ...]:
    rows = db.execute(
        'SELECT position, group_id, photo_id, reference FROM desk_sheet_positions '
        'WHERE session_id = ? AND sheet_id = ? ORDER BY position',
        (session_id, sheet_id),
    )
    return tuple(
        DeskPosition(session_id, sheet_id, position, group_id, photo_id, reference)
        for position, group_id, photo_id, reference in rows
    )


def _position_map(db: Connection, session_id: str, sheet_id: int) -> dict[int, DeskPosition]:
    return {item.position: item for item in read_positions(db, session_id, sheet_id)}


def record_note(
    db: Connection, desk: str, sheet_id: int, request_no: int,
    left_position: int, right_position: int, body: str,
) -> DeskNote:
    if type(request_no) is not int or request_no <= 0:
        raise ValueError('办理号须为正整数。')
    if not body or not body.strip():
        raise ValueError('请填写评语正文。')
    with db:
        db.execute('BEGIN IMMEDIATE')
        sheet_rows = db.execute(
            'SELECT DISTINCT session_id FROM desk_grants WHERE sheet_id = ?', (sheet_id,),
        ).fetchall()
        if len(sheet_rows) != 1:
            raise DeskConflict(f'本桌没有签页 {sheet_id} 的分拨。')
        session_id = sheet_rows[0][0]
        if left_position == right_position:
            raise DeskConflict('评语须选择两个不同格位。')
        positions = _position_map(db, session_id, sheet_id)
        if left_position not in positions or right_position not in positions:
            raise DeskConflict('格位不在所领签页上。')
        if positions[left_position].group_id == positions[right_position].group_id:
            raise DeskConflict('两处格位须来自不同照片组。')

        duplicate = db.execute(
            'SELECT id FROM desk_notes WHERE session_id = ? AND sheet_id = ? AND request_no = ?',
            (session_id, sheet_id, request_no),
        ).fetchone()
        if duplicate is not None:
            stored = db.execute(
                'SELECT left_position, right_position, body FROM desk_notes WHERE id = ?',
                (duplicate[0],),
            ).fetchone()
            if stored != (left_position, right_position, body):
                raise DeskConflict('同号办理的格位或正文与首次参数不一致。')
            return read_note(db, request_no, session_id=session_id, sheet_id=sheet_id)

        grants = list_grants(db, session_id, sheet_id)
        if not grants:
            raise DeskConflict('本桌还没有可扣用的分拨。')
        plan = _allocate(db, grants, left_position, right_position)
        note_id = db.execute(
            'INSERT INTO desk_notes (session_id, sheet_id, request_no, left_position, '
            'right_position, body, packet) VALUES (?, ?, ?, ?, ?, ?, ?)',
            (session_id, sheet_id, request_no, left_position, right_position, body, b''),
        ).lastrowid
        for side, position, grant in plan:
            db.execute(
                'INSERT INTO desk_note_shares (note_id, grant_id, side, position) '
                'VALUES (?, ?, ?, ?)',
                (note_id, grant.id, side, position),
            )
        note = read_note(db, request_no, session_id=session_id, sheet_id=sheet_id)
        packet = _build_note_packet(db, desk, note, positions)
        db.execute('UPDATE desk_notes SET packet = ? WHERE id = ?', (packet, note_id))
        return read_note(db, request_no, session_id=session_id, sheet_id=sheet_id)

def _allocate(
    db: Connection, grants: tuple[DeskGrant, ...], left_position: int, right_position: int,
) -> tuple[tuple[str, int, DeskGrant], ...]:
    plan = []
    for side, position in (('L', left_position), ('R', right_position)):
        chosen = None
        for grant in grants:
            if grant.finished:
                continue
            if grant_remaining(db, grant).get(position, 0) > 0:
                chosen = grant
                break
        if chosen is None:
            raise DeskConflict(f'第 {position} 格没有可扣用的未结束分拨，整条评语退回。')
        plan.append((side, position, chosen))
    return tuple(plan)


def _build_note_packet(
    db: Connection, desk: str, note: DeskNote, positions: dict[int, DeskPosition],
) -> bytes:
    left = positions[note.left_position]
    right = positions[note.right_position]
    grant_numbers = dict(db.execute(
        'SELECT id, grant_no FROM desk_grants WHERE session_id = ? AND sheet_id = ?',
        (note.session_id, note.sheet_id),
    ))
    grant_by_side = {
        side: grant_numbers[grant_id] for side, _position, grant_id in note.shares
    }
    return packets.build_note_packet(
        session_id=note.session_id, sheet_id=note.sheet_id, desk=desk, request_no=note.request_no,
        left_position=note.left_position, right_position=note.right_position, body=note.body,
        left_group_id=left.group_id, left_photo_id=left.photo_id, left_reference=left.reference,
        right_group_id=right.group_id, right_photo_id=right.photo_id, right_reference=right.reference,
        left_grant=grant_by_side['L'], right_grant=grant_by_side['R'],
    )


def read_note(
    db: Connection, request_no: int, *, session_id: str | None = None, sheet_id: int | None = None,
) -> DeskNote:
    if session_id is None or sheet_id is None:
        row = db.execute(
            'SELECT id, session_id, sheet_id, left_position, right_position, body '
            'FROM desk_notes WHERE request_no = ? ORDER BY id',
            (request_no,),
        ).fetchall()
        if len(row) != 1:
            raise DeskConflict(f'找不到办理号 {request_no} 的评语。')
        note_id, session_id, sheet_id, left, right, body = row[0]
    else:
        row = db.execute(
            'SELECT id, left_position, right_position, body FROM desk_notes '
            'WHERE session_id = ? AND sheet_id = ? AND request_no = ?',
            (session_id, sheet_id, request_no),
        ).fetchone()
        if row is None:
            raise DeskConflict(f'找不到办理号 {request_no} 的评语。')
        note_id, left, right, body = row
    shares = tuple(db.execute(
        'SELECT side, position, grant_id FROM desk_note_shares WHERE note_id = ? ORDER BY side',
        (note_id,),
    ))
    return DeskNote(note_id, session_id, sheet_id, request_no, left, right, body, shares)


def list_notes(db: Connection, session_id: str, sheet_id: int) -> tuple[DeskNote, ...]:
    rows = db.execute(
        'SELECT id, request_no, left_position, right_position, body FROM desk_notes '
        'WHERE session_id = ? AND sheet_id = ? ORDER BY request_no',
        (session_id, sheet_id),
    )
    return tuple(
        DeskNote(note_id, session_id, sheet_id, request_no, left, right, body, ())
        for note_id, request_no, left, right, body in rows
    )


def note_packet(db: Connection, note_id: int) -> bytes:
    row = db.execute('SELECT packet FROM desk_notes WHERE id = ?', (note_id,)).fetchone()
    if row is None or not row[0]:
        raise DeskConflict('评语原件尚未生成。')
    return row[0]


def finish_grant(db: Connection, desk: str, grant_no: int) -> bytes:
    with db:
        db.execute('BEGIN IMMEDIATE')
        rows = db.execute(
            'SELECT id, session_id, sheet_id, finished FROM desk_grants WHERE grant_no = ?',
            (grant_no,),
        ).fetchall()
        if len(rows) != 1:
            raise DeskConflict(f'找不到第 {grant_no} 号分拨。')
        grant_id, session_id, sheet_id, finished = rows[0]
        if finished:
            stored = db.execute(
                'SELECT packet FROM desk_finishes WHERE grant_id = ?', (grant_id,),
            ).fetchone()
            return stored[0]
        grant = _find_grant(db, session_id, sheet_id, grant_no)
        remaining = grant_remaining(db, grant)
        positions = tuple(sorted(grant.amounts))
        body = packets.build_finish_packet(
            session_id=session_id, sheet_id=sheet_id, desk=desk, grant_no=grant_no,
            positions=positions,
            remaining=tuple(remaining[position] for position in positions),
        )
        db.execute('UPDATE desk_grants SET finished = 1 WHERE id = ?', (grant_id,))
        db.execute(
            'INSERT INTO desk_finishes (grant_id, packet) VALUES (?, ?)', (grant_id, body),
        )
        return body


def finish_packet(db: Connection, grant_no: int) -> bytes:
    row = db.execute(
        'SELECT f.packet FROM desk_finishes f JOIN desk_grants g ON g.id = f.grant_id '
        'WHERE g.grant_no = ?',
        (grant_no,),
    ).fetchone()
    if row is None:
        raise DeskConflict(f'第 {grant_no} 号分拨尚未结束。')
    return row[0]


def grant_packet(db: Connection, grant_id: int) -> bytes:
    row = db.execute('SELECT body FROM desk_packets WHERE grant_id = ?', (grant_id,)).fetchone()
    if row is None:
        raise DeskConflict('找不到该分拨的原件。')
    return row[0]


def note_origin_for_packet(db: Connection, note: DeskNote) -> dict[int, DeskPosition]:
    return _position_map(db, note.session_id, note.sheet_id)
