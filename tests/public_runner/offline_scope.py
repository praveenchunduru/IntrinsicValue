"""Version 1's scope gate reads the filer's scope on every run, a memo-only run included. Offline tests give the real
collector a scope reading and make no SEC request: its CIK lookup and its scope read are replaced."""
import copy
from unittest.mock import patch

OPERATING_SCOPE = {'supported': True, 'category': 'operating',
                   'reasons': ['A synthetic operating company for the offline tests.'], 'evidence': {}}


def patches(scope=None):
    from investmentideas import report_stage
    reading = copy.deepcopy(OPERATING_SCOPE if scope is None else scope)
    return [patch.object(report_stage.Collector, 'cik', lambda self, ticker: 1),
            patch.object(report_stage.Collector, 'scope', lambda self, cik, as_of=None: copy.deepcopy(reading))]
