"""Private source exports are opt-in. A verified packet never awards a grade."""
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest

from investmentideas import review_evidence as evidence


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / 'packet'
        self.peer = self.root / 'peer.json'
        self.peer.write_text(json.dumps(dict(cik=12, facts={'us-gaap': {'Assets': {}}})))
        self.memo = self.root / 'memo.md'
        self.memo.write_text('Filing [S2] and https://data.sec.gov/api/xbrl/companyfacts/CIK0000000012.json')
        self.source = self.root / 'sources_raw/S2.txt'
        self.source.parent.mkdir()
        self.source.write_text('Revenue by customer group in quarter three.')
        self.row = dict(id='S2',url='https://example.com/filing',archive='sources_raw/S2.txt',
                        archive_sha256=sha256(self.source.read_bytes()).hexdigest())
        self.save([self.row])
        (self.root/'state.json').write_text('{"ticker":"TEST","unrelated":"private"}')

    def save(self,rows):
        (self.root/'sources.json').write_text(json.dumps(rows))

    def export(self):
        return evidence.export(self.root,self.root,self.out,['S2'],[self.peer])

    def test_exact_edition_and_explicit_records_only(self):
        digest = self.export()
        manifest = evidence.verify(self.root,self.out,digest)
        self.assertEqual([r['id'] for r in manifest['records']],['S2','CIK0000000012'])
        self.assertEqual({p.name for p in self.out.iterdir()},{'evidence.json','S2.txt','CIK0000000012.txt'})
        with self.assertRaises(ValueError):
            self.export()
        for f in (self.memo,self.out/'S2.txt',self.out/'CIK0000000012.txt',self.out/'evidence.json'):
            original=f.read_bytes()
            f.write_bytes(original+b' ')
            with self.assertRaises(ValueError):
                evidence.verify(self.root,self.out,digest)
            f.write_bytes(original)
        (self.out/'extra.txt').touch()
        with self.assertRaises(ValueError):
            evidence.verify(self.root,self.out,digest)

    def test_reject_ambiguous_replaced_linked_and_unrelated(self):
        for rows in ([self.row,self.row],[],[dict(self.row,archive='../S2.txt')],
                     [dict(self.row,archive_sha256='0'*64)]):
            self.save(rows)
            with self.assertRaises(ValueError):
                self.export()
            self.assertFalse(self.out.exists())
        self.save([self.row])
        text = self.memo.read_text()
        self.memo.write_text(text+'-other')
        with self.assertRaises(ValueError):
            self.export()
        self.memo.write_text(text)
        new = self.source.rename(self.root/'renamed')
        self.source.symlink_to(new)
        with self.assertRaises(ValueError):
            self.export()
        self.assertFalse(self.out.exists())
