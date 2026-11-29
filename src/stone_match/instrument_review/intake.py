from collections import defaultdict

from ..settings import SPEC
from ..slab_receipts.service import finite, instant, required_text
from .contracts import Plate, Swap


def parse_instruments(rows):
    """Instrument swaps are valid only for known zones and appear once per zone."""
    swaps = {}
    diagnostics = []
    for line, payload in enumerate(rows, start=1):
        try:
            if not isinstance(payload, dict):
                raise ValueError('记录必须是对象')
            zone = required_text(payload, 'zone')
            device = required_text(payload, 'device')
            swapped = instant(payload['swapped'])
            if zone not in SPEC['zones']:
                raise ValueError('未知作业区')
            if zone in swaps:
                raise ValueError('重复仪器更换记录')
            swaps[zone] = Swap(zone, device, swapped)
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            diagnostics.append({'line': line, 'reason': '无效仪器更换记录', 'detail': str(exc)})
    return swaps, diagnostics


def decode_plate(source):
    if not isinstance(source, dict):
        raise ValueError('记录必须是对象')
    observed = instant(source['observed'])
    received = instant(source['received'])
    if received < observed:
        raise ValueError('收单时间早于观测时间')
    certified = source['certified']
    readings = source['readings']
    if not isinstance(certified, list) or not isinstance(readings, list):
        raise ValueError('对照板读数必须是数组')
    if len(certified) != len(SPEC['features']) or len(readings) != len(SPEC['features']):
        raise ValueError('读数维度不匹配')
    certified = tuple(finite(item) for item in certified)
    readings = tuple(finite(item) for item in readings)
    for value, (low, high) in zip(certified + readings, SPEC['ranges'] * 2):
        if not low <= value <= high:
            raise ValueError('对照板读数超出设备量程')
    zone = required_text(source, 'zone')
    if zone not in SPEC['zones']:
        raise ValueError('未知作业区')
    return Plate(required_text(source, 'plate'), zone, certified, readings, observed, received)


def plate_snapshot(rows, cutoff):
    """Reference plates follow the intake discipline: late or conflicting evidence is set aside."""
    candidates = defaultdict(list)
    diagnostics = []
    for line, payload in enumerate(rows, start=1):
        try:
            plate = decode_plate(payload)
        except (ValueError, TypeError, KeyError, OverflowError) as exc:
            diagnostics.append({'line': line, 'reason': '无效证据', 'detail': str(exc)})
            continue
        if plate.received > cutoff:
            diagnostics.append({'plate': plate.plate, 'reason': '收单晚于截点'})
            continue
        candidates[plate.plate].append(plate)
    selected = []
    for plate_id, items in sorted(candidates.items()):
        distinct = set(items)
        if len(distinct) != 1:
            diagnostics.append({'plate': plate_id, 'reason': '对照板证据冲突'})
            continue
        selected.append(distinct.pop())
    return tuple(selected), diagnostics
