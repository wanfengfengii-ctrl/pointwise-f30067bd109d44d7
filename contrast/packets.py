"""对照讲评拨件、评语件、结束归还件的字节封装。

报文为离线交接的原件：教师台与讲评桌只通过这些字节通信。
报文内部使用规范 JSON（键序固定、无空白），原件重投按 SHA-256 去重。
"""
import hashlib
import json

MAGIC = 'photo-workshop/contrast-packet'
VERSION = 1

GRANT = 'grant'
NOTE = 'note'
FINISH = 'finish'


class PacketError(ValueError):
    """报文无法解析或内容与本端事实冲突。"""


def canonical(payload: dict) -> bytes:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')


def encode_packet(payload: dict) -> bytes:
    packet = {'magic': MAGIC, 'version': VERSION, 'payload': payload}
    return canonical(packet)


def decode_packet(body: bytes) -> dict:
    if not isinstance(body, (bytes, bytearray)):
        raise PacketError('拨件须为下载所得的完整字节。')
    try:
        packet = json.loads(body.decode('utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PacketError('报文不是有效的对照讲评原件。') from exc
    if not isinstance(packet, dict) or packet.get('magic') != MAGIC or packet.get('version') != VERSION:
        raise PacketError('报文版本或格式无法识别。')
    payload = packet.get('payload')
    if not isinstance(payload, dict) or not isinstance(payload.get('type'), str):
        raise PacketError('报文内容不完整。')
    return payload


def packet_hash(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


from collections.abc import Sequence


def _ints(values, *, name: str) -> tuple[int, ...]:
    if not isinstance(values, Sequence) or isinstance(values, str) or len(values) == 0:
        raise PacketError(f'{name} 须为非空整数序列。')
    result = []
    for value in values:
        if type(value) is not int or value < 0:
            raise PacketError(f'{name} 须为非负整数。')
        result.append(value)
    return tuple(result)


def build_grant_packet(
    *, session_id: str, sheet_id: int, desk: str, grant_no: int, origin: str,
    positions: tuple[int, ...], totals: tuple[int, ...], amounts: tuple[int, ...],
    snapshot: tuple[dict, ...] = (),
) -> bytes:
    if desk not in ('A', 'B') or origin not in ('initial', 'regrant'):
        raise PacketError('分拨身份不合法。')
    if not (len(positions) == len(totals) == len(amounts)):
        raise PacketError('格位、总额与分拨数量长度不一致。')
    if any(type(value) is not int or value <= 0 for value in positions):
        raise PacketError('格位须为正整数。')
    if len(snapshot) != len(positions):
        raise PacketError('签页出处快照须与格位一一对应。')
    for item in snapshot:
        if set(item) != {'position', 'group_id', 'photo_id', 'reference'}:
            raise PacketError('签页出处快照字段不完整。')
    payload = {
        'type': GRANT,
        'session': session_id,
        'sheet': sheet_id,
        'desk': desk,
        'grant': grant_no,
        'origin': origin,
        'positions': list(positions),
        'totals': list(_ints(totals, name='总额')),
        'amounts': list(_ints(amounts, name='分拨量')),
        'snapshot': list(snapshot),
    }
    return encode_packet(payload)


def build_note_packet(
    *, session_id: str, sheet_id: int, desk: str, request_no: int,
    left_position: int, right_position: int, body: str,
    left_group_id: int, left_photo_id: int, left_reference: str,
    right_group_id: int, right_photo_id: int, right_reference: str,
    left_grant: int, right_grant: int,
) -> bytes:
    payload = {
        'type': NOTE,
        'session': session_id,
        'sheet': sheet_id,
        'desk': desk,
        'request': request_no,
        'left': left_position,
        'right': right_position,
        'body': body,
        'left_group': left_group_id,
        'left_photo': left_photo_id,
        'left_reference': left_reference,
        'right_group': right_group_id,
        'right_photo': right_photo_id,
        'right_reference': right_reference,
        'left_grant': left_grant,
        'right_grant': right_grant,
    }
    return encode_packet(payload)


def build_finish_packet(
    *, session_id: str, sheet_id: int, desk: str, grant_no: int,
    positions: tuple[int, ...], remaining: tuple[int, ...],
) -> bytes:
    payload = {
        'type': FINISH,
        'session': session_id,
        'sheet': sheet_id,
        'desk': desk,
        'grant': grant_no,
        'positions': list(positions),
        'remaining': list(_ints(remaining, name='余量')),
    }
    return encode_packet(payload)


def require_type(payload: dict, expected: str) -> dict:
    if payload.get('type') != expected:
        raise PacketError(f'这一入口只接收 {expected} 件，收到 {payload.get("type")} 件。')
    return payload
