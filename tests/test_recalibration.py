from datetime import timedelta

import pytest

from stone_match.instrument_review.calibrate import (
    POLICY, determine, determination_from_view, split_role)
from stone_match.instrument_review.contracts import Plate
from stone_match.instrument_review.journal import Journal
from stone_match.instrument_review.service import adjudicator, replay, zone_reports


@pytest.fixture
def journal(tmp_path):
    return Journal(tmp_path / 'determinations.sqlite3')


@pytest.fixture
def qingshi(bench):
    swap = bench.swaps['青石区']
    return swap, determine(swap, bench.plates_by_zone['青石区'])


def cells(determination):
    return [cell for row in determination.segments for cell in row]


def test_plate_role_is_stable_and_disjoint(bench):
    # TRAP-61 支撑：同一块对照板的用途只由板号决定
    roles = {plate.plate: split_role(plate.plate) for plate in bench.plates}
    assert set(roles.values()) == {'calibration', 'acceptance'}
    assert all(split_role(plate.plate) == roles[plate.plate] for plate in bench.plates)


def test_same_plate_never_calibrates_and_validates(qingshi):
    # TRAP-61
    _, determination = qingshi
    for cell in cells(determination):
        assert not set(cell['calibration_plates']) & set(cell['acceptance_plates'])
    used = {}
    for cell in cells(determination):
        for plate in cell['calibration_plates']:
            assert used.setdefault(plate, 'calibration') == 'calibration'
        for plate in cell['acceptance_plates']:
            assert used.setdefault(plate, 'acceptance') == 'acceptance'


def test_determination_is_a_pure_function(qingshi, bench):
    swap, determination = qingshi
    plates = bench.plates_by_zone['青石区']
    assert determine(swap, plates).fingerprint == determination.fingerprint
    assert determine(swap, tuple(reversed(plates))).fingerprint == determination.fingerprint


def test_partial_resume_per_reading_range(qingshi):
    # 等整区对照板测齐才放开会拖住供料：证据足够的范围先恢复
    _, determination = qingshi
    by_name = {(cell['feature'], cell['segment']): cell for cell in cells(determination)}
    assert by_name[('明度', 2)]['status'] == '复测' and by_name[('明度', 2)]['reason'] == '对照证据不足'
    assert by_name[('厚度毫米', 2)]['status'] == '复测' and by_name[('厚度毫米', 2)]['reason'] == '验收残差超限'
    assert sum(cell['status'] == '恢复' for cell in cells(determination)) == 10
    assert sum(cell['status'] == '复测' for cell in cells(determination)) == 2


def test_replay_reproduces_issued_determination(qingshi):
    _, determination = qingshi
    clone = determination_from_view(determination.view())
    assert clone.view() == determination.view()
    assert clone.fingerprint == determination.fingerprint


def test_late_plate_cannot_rewrite_issued_determination(qingshi, journal, bench):
    # TRAP-62
    swap, determination = qingshi
    record, created = journal.commit(determination, '验收员')
    assert created
    late = Plate('QS-REF-12', '青石区', (55.0, 3.0, 5.0, 28.0), (56.7, 2.1, 5.4, 28.6),
                 swap.swapped, swap.swapped + timedelta(hours=1))
    extended = determine(swap, (*bench.plates_by_zone['青石区'], late))
    assert extended.fingerprint != determination.fingerprint
    journal.commit(extended, '验收员')
    kept = journal.lookup(record.fingerprint)
    assert kept.result == record.result
    assert replay(kept)['matches']
    assert journal.active('青石区').fingerprint == extended.fingerprint


def test_commit_is_idempotent(qingshi, journal):
    _, determination = qingshi
    first, created = journal.commit(determination, '交班甲')
    again, duplicate = journal.commit(determination, '交班乙')
    assert created and not duplicate
    assert again == first and again.operator == '交班甲'


def test_calibration_is_consistent_between_acceptance_and_inference(qingshi, bench):
    # TRAP-63：验收时的校正与推理时的校正出自同一份判定
    from stone_match.settings import SPEC
    _, determination = qingshi
    adjust = adjudicator(bench.swaps, {'青石区': determination})
    row = next(row for row in bench.split.pending
               if row.zone == '青石区' and row.ticket == '2012-217')
    adjusted, note = adjust(row)
    assert note is None
    assert adjusted.readings == determination.correct(row.readings)[0]
    for cell in cells(determination):
        if cell['status'] != '恢复':
            continue
        feature = SPEC['features'].index(cell['feature'])
        low, high = SPEC['ranges'][feature]
        for plate in bench.plates_by_zone['青石区']:
            if plate.plate in cell['acceptance_plates']:
                corrected = round(min(high, max(low, plate.readings[feature] - cell['offset'])), 6)
                assert abs(corrected - plate.certified[feature]) <= cell['tolerance']
                out = determination.correct(plate.readings)[0]
                assert out[feature] == corrected


def test_unjudged_zone_waits_for_remeasure(bench):
    plan, _ = bench.preview()
    swapped = {'青石区', '浅麻区'}
    held = [row for row in plan['rows'] if row['zone'] in swapped]
    assert held and all(row['status'] == '复测' and row['units'] == 0 for row in held)
    assert all('复机判定未出具' in row['reason'] for row in held)
    assert any(row['status'] == '已安排' for row in plan['rows'] if row['zone'] == '灰砂区')


def test_determination_restores_grading_only_in_resumed_ranges(qingshi, bench):
    # TRAP-64
    _, determination = qingshi
    plan, _ = bench.preview(determinations={'青石区': determination})
    rows = {row['ticket']: row for row in plan['rows'] if row['zone'] == '青石区'}
    assert rows['2012-217']['status'] != '复测' and 'corrected' in rows['2012-217']
    assert rows['2012-245']['status'] == '复测' and '明度' in rows['2012-245']['reason']
    assert rows['2012-244']['status'] == '复测' and '厚度毫米' in rows['2012-244']['reason']
    assert rows['2012-217']['readings'] != rows['2012-217']['corrected']
    assert plan['determinations']['青石区'] == determination.fingerprint


def test_rows_measured_before_swap_are_untouched(qingshi, bench):
    _, determination = qingshi
    adjust = adjudicator(bench.swaps, {'青石区': determination})
    old = next(row for row in bench.rows
               if row.zone == '青石区' and row.observed < bench.swaps['青石区'].swapped)
    adjusted, note = adjust(old)
    assert adjusted is old and note is None


def test_plan_fingerprint_binds_determinations(qingshi, bench):
    _, determination = qingshi
    _, without = bench.preview()
    _, within = bench.preview(determinations={'青石区': determination})
    assert without != within
    _, repeated = bench.preview(determinations={'青石区': determination})
    assert within == repeated


def test_late_reference_is_excluded_at_intake(bench):
    assert any(item.get('plate') == 'QS-REF-11' and item['reason'] == '收单晚于截点'
               for item in bench.recal_excluded)
    assert len(bench.plates_by_zone['青石区']) == 10


def test_zone_reports_flag_new_evidence(qingshi, journal, bench):
    _, determination = qingshi
    journal.commit(determination, '验收员')
    (report,) = [item for item in zone_reports(bench.swaps, bench.plates_by_zone, journal.actives())
                 if item['zone'] == '青石区']
    assert report['active']['fingerprint'] == determination.fingerprint
    assert not report['stale']
    plates = bench.plates_by_zone['青石区'][:-1]
    (report,) = [item for item in zone_reports(bench.swaps, {'青石区': plates}, journal.actives())
                 if item['zone'] == '青石区']
    assert report['stale']


def test_policy_is_archived_with_determination(qingshi):
    _, determination = qingshi
    assert determination.view()['policy'] == POLICY


@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from stone_match.webapi import app
    monkeypatch.setenv('APP_STATE', str(tmp_path))
    return TestClient(app)


def determine_via_api(client, zone='青石区', operator='验收员'):
    return client.post(f'/api/recalibration/{zone}/determine', json={'operator': operator})


def test_audit_page_carries_recalibration(client):
    report = client.get('/api/model/audit').json()
    zones = {item['zone']: item for item in report['recalibration']}
    assert set(zones) == {'青石区', '浅麻区'}
    assert zones['青石区']['active'] is None and zones['青石区']['plates_received'] == 10
    assert zones['浅麻区']['current']['resumed'] == 0


def test_determine_endpoint_is_idempotent_and_replayable(client):
    first = determine_via_api(client)
    assert first.status_code == 200, first.text
    assert first.json()['created']
    fingerprint = first.json()['decision']['fingerprint']
    again = determine_via_api(client, operator='另一班')
    assert again.json()['created'] is False
    assert again.json()['decision']['fingerprint'] == fingerprint
    assert again.json()['decision']['operator'] == '验收员'
    replayed = client.get(f'/api/recalibration/determinations/{fingerprint}/replay').json()
    assert replayed['replay']['matches'] and replayed['replay']['fingerprint'] == fingerprint
    readback = client.get(f'/api/recalibration/determinations/{fingerprint}').json()
    assert len(readback['determination']['plates']) == 10
    assert client.get('/api/recalibration/determinations/none-here').status_code == 404


def test_determine_unknown_zone_is_404(client):
    assert determine_via_api(client, zone='未知区').status_code == 404


def test_plan_follows_active_determination(client):
    before = client.get('/api/plan').json()
    held = [row for row in before['plan']['rows'] if row['zone'] == '青石区']
    assert held and all(row['status'] == '复测' for row in held)
    determine_via_api(client)
    after = client.get('/api/plan').json()
    assert after['fingerprint'] != before['fingerprint']
    assert after['plan']['determinations']['青石区']
    rows = {row['ticket']: row for row in after['plan']['rows']}
    assert rows['2012-217']['status'] != '复测' and 'corrected' in rows['2012-217']
    assert rows['2012-245']['status'] == '复测'
    detail = client.get('/api/tickets/2012-217').json()
    assert detail['corrected'] and detail['measurements']['明度'] != detail['corrected']['明度']


def test_issued_receipt_binds_determination(client):
    determine_via_api(client)
    preview = client.get('/api/plan').json()
    response = client.post('/api/plan/issue',
                           json={'fingerprint': preview['fingerprint'], 'operator': '验收员'})
    assert response.status_code == 200, response.text
    bound = response.json()['receipt']['evidence']['determinations']
    assert bound == preview['plan']['determinations']


def test_history_keeps_every_version(client):
    first = determine_via_api(client).json()['decision']['fingerprint']
    items = client.get('/api/recalibration/determinations?zone=青石区').json()['items']
    assert [item['fingerprint'] for item in items] == [first]
    assert items[0]['resumed'] == 10 and items[0]['remeasure'] == 2

