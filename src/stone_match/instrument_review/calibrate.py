from dataclasses import dataclass
from hashlib import sha256
from statistics import median

from ..settings import SPEC
from ..slab_receipts.service import instant, signature
from .contracts import Plate, Swap

# 复机判定策略：每个读数范围按对照板证据独立判定，参数随判定存档以便日后复现。
POLICY = {'segments': 3, 'min_calibration': 2, 'min_acceptance': 1, 'tolerance_ratio': 0.02}

RESUMED = '恢复'
REMEASURE = '复测'


def segment_of(value, low, high, segments):
    width = (high - low) / segments
    return min(segments - 1, max(0, int((value - low) / width)))


def segment_bounds(low, high, index, segments):
    width = (high - low) / segments
    return low + width * index, low + width * (index + 1)


def split_role(plate):
    """A reference plate serves exactly one purpose, decided by its identity alone."""
    return 'acceptance' if sha256(plate.encode('utf-8')).digest()[0] % 3 == 0 else 'calibration'


def plate_evidence(plate):
    return {'plate': plate.plate, 'certified': list(plate.certified), 'readings': list(plate.readings),
            'observed': plate.observed.isoformat(), 'received': plate.received.isoformat()}


def determine(swap, plates, policy=POLICY):
    """A determination is a pure function of the swap, the received plates and the policy."""
    plates = tuple(sorted(plates, key=lambda plate: (plate.received, plate.plate)))
    features = []
    for feature, (low, high) in enumerate(SPEC['ranges']):
        cells = []
        for index in range(policy['segments']):
            start, end = segment_bounds(low, high, index, policy['segments'])
            members = [plate for plate in plates
                       if segment_of(plate.certified[feature], low, high, policy['segments']) == index]
            calibration = [plate for plate in members if split_role(plate.plate) == 'calibration']
            acceptance = [plate for plate in members if split_role(plate.plate) == 'acceptance']
            tolerance = round(policy['tolerance_ratio'] * (high - low), 6)
            offset = max_residual = None
            if calibration:
                offset = round(median(plate.readings[feature] - plate.certified[feature]
                                      for plate in calibration), 6)
            if acceptance and offset is not None:
                max_residual = round(max(abs(plate.readings[feature] - offset - plate.certified[feature])
                                         for plate in acceptance), 6)
            status, reason = RESUMED, None
            if len(calibration) < policy['min_calibration'] or len(acceptance) < policy['min_acceptance']:
                status, reason = REMEASURE, '对照证据不足'
            elif max_residual > tolerance:
                status, reason = REMEASURE, '验收残差超限'
            cells.append({'feature': SPEC['features'][feature], 'segment': index,
                          'from': round(start, 6), 'to': round(end, 6),
                          'calibration': len(calibration), 'acceptance': len(acceptance),
                          'calibration_plates': [plate.plate for plate in calibration],
                          'acceptance_plates': [plate.plate for plate in acceptance],
                          'offset': offset, 'max_residual': max_residual, 'tolerance': tolerance,
                          'status': status, 'reason': reason})
        features.append(tuple(cells))
    return Determination(swap.zone, swap.device, swap.swapped.isoformat(), dict(policy),
                         tuple(plate_evidence(plate) for plate in plates), tuple(features))


@dataclass(frozen=True)
class Determination:
    zone: str
    device: str
    swapped: str
    policy: dict
    plates: tuple
    segments: tuple

    def view(self):
        return {'zone': self.zone, 'device': self.device, 'swapped': self.swapped,
                'policy': self.policy, 'plates': list(self.plates),
                'segments': [list(cells) for cells in self.segments]}

    @property
    def fingerprint(self):
        return signature(self.view())

    def correct(self, readings):
        """Correct replacement-instrument readings. Uncovered ranges stay untouched and are reported."""
        corrected, missing = [], []
        for feature, (low, high) in enumerate(SPEC['ranges']):
            value = readings[feature]
            cell = self.segments[feature][segment_of(value, low, high, self.policy['segments'])]
            if cell['status'] != RESUMED:
                missing.append(cell)
                corrected.append(value)
            else:
                corrected.append(round(min(high, max(low, value - cell['offset'])), 6))
        return tuple(corrected), missing

    def summary(self):
        cells = [cell for cells in self.segments for cell in cells]
        return {'fingerprint': self.fingerprint, 'zone': self.zone,
                'resumed': sum(cell['status'] == RESUMED for cell in cells),
                'remeasure': sum(cell['status'] == REMEASURE for cell in cells)}


def determination_from_view(view):
    """Rebuild the determination from its archived evidence; used to replay past decisions."""
    swap = Swap(view['zone'], view['device'], instant(view['swapped']))
    plates = tuple(Plate(item['plate'], view['zone'], tuple(item['certified']), tuple(item['readings']),
                         instant(item['observed']), instant(item['received']))
                   for item in view['plates'])
    return determine(swap, plates, view['policy'])
