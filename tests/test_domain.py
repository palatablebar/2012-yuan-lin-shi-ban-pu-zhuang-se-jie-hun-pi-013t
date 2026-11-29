from dataclasses import replace
from stone_match.settings import SPEC
from stone_match.blend_cart.allocation import choose
from stone_match.blend_cart.business import evaluate
from stone_match.blend_cart.service import Candidate


def candidate(ticket, group, score, units=1, route='普通', held=None, raw=(0,0,0,0), zone=None):
    return Candidate(ticket, group, zone or SPEC['zones'][0], .5, raw, score, units, route, held, None)


def test_field_rule_with_known_readings(bench):
    record = bench.split.pending[0]
    assert evaluate(record,(.4,.4,.4,.4),1.8,1.55,0)[3] == '局部密度偏离'


def test_domain_allocation_with_exact_expected_tasks():
    rows = [candidate('a','g',4,raw=(1,1,1,14)),candidate('b','g',3,raw=(1,1,1,15)),candidate('c','g',2,raw=(1,1,1,16)),candidate('d','g',1,raw=(1,1,1,27))]
    assert choose(rows, 6) == {'a':1,'b':1,'c':1}
    assert choose(list(reversed(rows)), 6) == {'a':1,'b':1,'c':1}
