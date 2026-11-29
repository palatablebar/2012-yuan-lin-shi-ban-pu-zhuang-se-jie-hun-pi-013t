import argparse
import json
from pathlib import Path
import sys

from .instrument_review.calibrate import determine
from .instrument_review.journal import Journal
from .instrument_review.service import active_determinations, replay, zone_reports
from .shade_book.records import Missing, WriteConflict, export_plan
from .shade_book.service import Register
from .workbench import Workbench


def journal_for(state):
    return Journal(Path(state).parent / 'determinations.sqlite3')


def main(argv=None):
    parser = argparse.ArgumentParser(description='回放交班证据、复算及签发作业')
    parser.add_argument('--file', type=Path, help='自有交班证据 JSON，默认预置演练')
    parser.add_argument('--state', type=Path, default=Path('.state') / 'receipts.sqlite3')
    commands = parser.add_subparsers(dest='action', required=True)
    for action in ('preview', 'issue', 'export', 'compare'):
        sub = commands.add_parser(action)
        sub.add_argument('--capacity', type=int)
        sub.add_argument('--limit', type=float)
        if action == 'issue':
            sub.add_argument('--fingerprint', required=True)
            sub.add_argument('--expected')
            sub.add_argument('--operator', required=True)
    commands.add_parser('audit')
    commands.add_parser('profile')
    commands.add_parser('recalibration')
    determine_cmd = commands.add_parser('determine')
    determine_cmd.add_argument('--zone', required=True)
    determine_cmd.add_argument('--operator', required=True)
    determinations_cmd = commands.add_parser('determinations')
    determinations_cmd.add_argument('--zone')
    determinations_cmd.add_argument('--after', type=int, default=0)
    single = commands.add_parser('determination')
    single.add_argument('fingerprint')
    history = commands.add_parser('history')
    history.add_argument('--after', type=int, default=0)
    single_receipt = commands.add_parser('receipt')
    single_receipt.add_argument('fingerprint')
    args = parser.parse_args(argv)
    try:
        if args.action == 'history':
            result = [row.brief() for row in Register(args.state).history(args.after)]
        elif args.action == 'receipt':
            row = Register(args.state).lookup(args.fingerprint)
            result = {'receipt': row.brief(), 'plan': row.plan}
        elif args.action == 'determinations':
            result = [row.brief() for row in journal_for(args.state).history(args.zone, args.after)]
        elif args.action == 'determination':
            record = journal_for(args.state).lookup(args.fingerprint)
            result = {'decision': record.brief(), 'determination': record.result,
                      'replay': replay(record)}
        else:
            bench = Workbench(json.loads(args.file.read_text())) if args.file else Workbench.fixture()
            if args.action == 'recalibration':
                result = {'zones': zone_reports(bench.swaps, bench.plates_by_zone,
                                                journal_for(args.state).actives())}
            elif args.action == 'determine':
                swap = bench.swaps.get(args.zone)
                if swap is None:
                    raise LookupError('该区域没有仪器更换记录')
                record, created = journal_for(args.state).commit(
                    determine(swap, bench.plates_by_zone.get(args.zone, ())), args.operator)
                result = {'created': created, 'decision': record.brief(), 'determination': record.result}
            elif args.action == 'audit':
                result = bench.audit
            elif args.action == 'compare':
                result = bench.compare(args.capacity, args.limit,
                                       active_determinations(journal_for(args.state), bench.swaps))
            elif args.action == 'profile':
                result = bench.data_profile()
            else:
                plan, fingerprint = bench.preview(args.capacity, args.limit,
                                                  active_determinations(journal_for(args.state), bench.swaps))
                if args.action == 'export':
                    sys.stdout.write(export_plan(plan))
                    return 0
                if args.action == 'issue':
                    row, created = Register(args.state).commit(plan, args.fingerprint, args.expected, args.operator)
                    result = {'created': created, 'receipt': row.brief()}
                else:
                    result = {'plan': plan, 'fingerprint': fingerprint}
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return 0
    except (ValueError, OSError, LookupError, WriteConflict) as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
