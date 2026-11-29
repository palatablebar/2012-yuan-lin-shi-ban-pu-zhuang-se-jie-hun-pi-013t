from dataclasses import replace

from .calibrate import determine, determination_from_view


def adjudicator(swaps, determinations):
    """Map a pending row to its gradable form, or to the reason it must be re-measured.

    Rows measured before the instrument swap are untouched. Rows from the replacement
    instrument resume automatic grading only where the active determination has resumed
    every reading range they fall in; anything else keeps being re-measured.
    """
    determinations = determinations or {}

    def adjust(row):
        swap = swaps.get(row.zone)
        if swap is None or row.observed < swap.swapped:
            return row, None
        determination = determinations.get(row.zone)
        if determination is None:
            return row, '测量仪已更换，复机判定未出具'
        corrected, missing = determination.correct(row.readings)
        if missing:
            detail = '、'.join(f"{cell['feature']}[{cell['from']:g}–{cell['to']:g}]{cell['reason']}"
                               for cell in missing)
            return row, f'{detail}，继续复测'
        return replace(row, readings=corrected), None

    return adjust


def zone_reports(swaps, plates_by_zone, actives):
    """Recalibration status per swapped zone for the model review page."""
    reports = []
    for zone in sorted(swaps):
        swap = swaps[zone]
        current = determine(swap, plates_by_zone.get(zone, ()))
        active = actives.get(zone)
        reports.append({'zone': zone, 'device': swap.device, 'swapped': swap.swapped.isoformat(),
                        'plates_received': len(plates_by_zone.get(zone, ())),
                        'current': {**current.summary(), 'segments': [list(cells) for cells in current.segments]},
                        'active': ({**active.brief(), 'segments': active.result['segments']}
                                   if active else None),
                        'stale': active is not None and active.fingerprint != current.fingerprint})
    return reports


def active_determinations(journal, swaps):
    """Reconstruct the governing determination objects from the journal."""
    return {zone: determination_from_view(record.result)
            for zone, record in journal.actives().items() if zone in swaps}


def replay(record):
    """Recompute an archived determination from its own evidence."""
    recomputed = determination_from_view(record.result)
    return {'matches': recomputed.view() == record.result,
            'fingerprint': recomputed.fingerprint,
            'segments': [list(cells) for cells in recomputed.segments]}
