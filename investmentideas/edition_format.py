"""Identify computed owner editions even when a saved summary is incomplete."""
import json
from pathlib import Path


def requires_owner_link(folder, record, *, memo=None):
    """A missing or withheld decision must never revive the analyst illustration."""
    markers = {'economic_link', 'owner_model', 'payout_comparison', 'decision_path',
               'presentation', 'research'}
    if isinstance(record, dict) and markers.intersection(record):
        return True
    folder = Path(folder)
    if memo is None:
        path = folder / 'memo.md'
        memo = path.read_text(encoding='utf-8') if path.is_file() else ''
    if any(text in memo for text in (
            '| Base operations | EPS | Sale | Resale IRR |',
            '### The operating forecast behind the sale',
            'Owner return and entry price withheld pending a reconciliation',
    )):
        return True
    analyst = folder / 'analyst.json'
    if analyst.is_file():
        draft = json.loads(analyst.read_text(encoding='utf-8'))
        if not isinstance(draft, dict):
            raise ValueError('Invalid analyst record')
        return bool({'owner_model', 'decision_path'}.intersection(draft))
    return False
