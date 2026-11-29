from collections import defaultdict
from dataclasses import asdict
from math import isfinite

from .settings import SPEC
from .slab_receipts.service import instant, read_fixture, signature, snapshot
from .surface_metrics.service import describe
from .finish_lof.service import fit, predict
from .finish_lof.explain import local_probe, training_identity
from .blend_cart.compare import compare
from .quarry_benchmark.service import assess, error_allowance, split_samples
from .blend_cart.service import assemble
from .instrument_review.intake import parse_instruments, plate_snapshot
from .instrument_review.service import adjudicator


class Workbench:
    def __init__(self, payload):
        self.payload = payload
        self.cutoff = instant(payload['cutoff'])
        self.rows, self.exceptions = snapshot(payload['tickets'], self.cutoff)
        self.split = split_samples(self.rows, self.cutoff)
        self.model = fit(self.split.train)
        self.audit = assess(self.model, self.split)
        self.audit['training_identity'] = training_identity(self.split.train)
        self.slack = error_allowance(self.model, self.split)
        self.source_hash = signature(payload)
        self.swaps, swap_diagnostics = parse_instruments(payload.get('instruments', []))
        self.plates, plate_diagnostics = plate_snapshot(payload.get('references', []), self.cutoff)
        self.recal_excluded = swap_diagnostics + plate_diagnostics
        plates_by_zone = defaultdict(list)
        for plate in self.plates:
            plates_by_zone[plate.zone].append(plate)
        self.plates_by_zone = {zone: tuple(items) for zone, items in plates_by_zone.items()}

    @classmethod
    def fixture(cls):
        return cls(read_fixture())

    def adjudicator(self, determinations=None):
        return adjudicator(self.swaps, determinations)

    def preview(self, capacity=None, limit=None, determinations=None):
        capacity = SPEC['capacity'] if capacity is None else capacity
        limit = SPEC['limit'] if limit is None else limit
        if type(capacity) is not int or not 0 <= capacity <= 1000:
            raise ValueError('作业额度须为 0–1000 的整数')
        if isinstance(limit, bool) or not isinstance(limit, (float, int)) or not isfinite(limit) or limit < 0:
            raise ValueError('业务阈值须为有限非负数')
        if SPEC['kind'] == 'probability' and limit > 1:
            raise ValueError('概率阈值不得大于 1')
        determinations = determinations or {}
        result = assemble(self.split.pending, self.model, capacity, float(limit), self.slack,
                          adjust=self.adjudicator(determinations))
        units = sum(row['units'] for row in result)
        overhead = 2 * len({row['group'] for row in result if row['units']}) if SPEC['code'] == '2013' else 0
        plan = {'name': SPEC['name'], 'algorithm': SPEC['algorithm'], 'target': SPEC['target'], 'unit': SPEC['unit'],
                'cutoff': self.cutoff.isoformat(), 'source_hash': self.source_hash, 'audit': self.audit,
                'capacity': capacity, 'limit': float(limit), 'allocated': units, 'overhead': overhead,
                'resource_use': units + overhead, 'quarantined': len(self.exceptions),
                'determinations': {zone: determination.fingerprint
                                   for zone, determination in sorted(determinations.items())
                                   if zone in self.swaps},
                'rows': result}
        return plan, signature(plan)

    def incident(self, ticket, determinations=None):
        row = next((row for row in self.split.pending if row.ticket == ticket), None)
        if row is None:
            raise LookupError('没有该待处理单据')
        adjusted, note = self.adjudicator(determinations)(row)
        outcome = asdict(predict(self.model, adjusted))
        result = {'id': row.ticket, 'group': row.group, 'received': row.received.isoformat(),
                  'revision': row.revision, 'measurements': dict(zip(SPEC['features'], row.readings)),
                  'model': outcome, 'sensitivity': local_probe(self.model, adjusted)}
        if adjusted.readings != row.readings:
            result['corrected'] = dict(zip(SPEC['features'], adjusted.readings))
        if note:
            result['remeasure'] = note
        return result

    def compare(self, capacity=None, limit=None, determinations=None):
        usual, _ = self.preview(determinations=determinations)
        adjusted, fingerprint = self.preview(capacity, limit, determinations=determinations)
        return {'fingerprint': fingerprint, 'comparison': compare(usual, adjusted)}

    def data_profile(self):
        return {'accepted': len(self.rows), 'excluded': self.exceptions, 'cutoff': self.cutoff.isoformat(),
                'features': describe(self.model.frame),
                'references': {'accepted': len(self.plates), 'excluded': self.recal_excluded}}
