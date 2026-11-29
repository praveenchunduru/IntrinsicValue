#!/usr/bin/env python3
"""Build the valuation workbook for a saved run folder, offline.

Usage:
  tools/build_workbook.py RUN_DIR --history HISTORY.json --peers PEERS.json [--peers-latest PEERS_LATEST.json]
                          [--extras EXTRAS.json] [--out OUT.xlsx] [--built YYYY-MM-DD]

RUN_DIR holds the run's assumptions.json, valuation.json and sources.json. HISTORY.json is
history.collect_history output (sixteen fiscal years: the first is the opening year), PEERS.json
is peers.collect_peers output on fiscal-year-end balance sheets, PEERS_LATEST.json the same on the
latest balance sheet (for the latest quarter's balances). Without --history or --peers the command
looks for workbook-inputs/history.json and workbook-inputs/peers.json in RUN_DIR. Nothing is fetched.
The workbook and its keys file (OUT.xlsx.keys.json) are written; the command prints the checks.
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from investmentideas.workbook import WorkbookError, build_workbook  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('run_dir')
    parser.add_argument('--history')
    parser.add_argument('--peers')
    parser.add_argument('--peers-latest')
    parser.add_argument('--extras')
    parser.add_argument('--out')
    parser.add_argument('--built')
    parser.add_argument('--lenient', action='store_true', help='save even when a check fails (for diagnosis)')
    args = parser.parse_args(argv)
    inputs = os.path.join(args.run_dir, 'workbook-inputs')
    history = args.history or os.path.join(inputs, 'history.json')
    peers = args.peers or os.path.join(inputs, 'peers.json')
    latest = args.peers_latest or (os.path.join(inputs, 'peers-latest.json') if os.path.exists(os.path.join(inputs, 'peers-latest.json')) else None)
    out = args.out or os.path.join(args.run_dir, 'model.xlsx')
    try:
        summary = build_workbook(args.run_dir, history, peers, out, peers_latest=latest, extras=args.extras, built=args.built,
                                 strict=not args.lenient)
    except (WorkbookError, ValueError, OSError) as error:
        print('Workbook not built: %s' % error, file=sys.stderr)
        return 1
    print(json.dumps({k: v for k, v in summary.items() if k not in ('failing',)}, indent=1, default=str))
    for line in summary['failing'][:40]:
        print('FAILING', line)
    return 0 if summary['master'] == 'OK' else 2


if __name__ == '__main__':
    sys.exit(main())
