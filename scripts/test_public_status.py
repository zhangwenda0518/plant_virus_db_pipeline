import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import sync_public_status as sync


class StatusTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.docs = Path(temp.name)
        self.data = self.docs / 'data'
        self.data.mkdir()
        self.stats = self.data / 'platform_stats.json'
        self.catalog = self.data / 'download_manifest.json'
        self.stats.write_bytes(b'{"stats":{"n":1},"generated":"old"}')
        self.local = self.data / 'test.txt'
        self.local.write_bytes(b'test')
        self.page = self.docs / 'download.html'
        self.page.write_bytes(b'<article class="card"><h3>One</h3><a href="data/test.txt" download>Get</a></article>')
        self.catalog.write_bytes(sync.encode(dict(schema='pvdb-download-manifest/1.0', count=1,
            resources=[dict(title='One', files=[dict(href='data/test.txt')])])))
        edition = '2026-01-01-rc1'
        path = self.docs / 'release' / edition / 'manifest.json'
        path.parent.mkdir(parents=True)
        path.write_bytes(sync.encode(dict(edition=edition)))
        self.inv = dict(edition=edition, manifest_sha256=sync.sha(path.read_bytes()), status='HOLD',
                        fields={}, statistics_generated='fixed', pipeline_stamp='old', exclusions=[])
        (self.docs / 'numbers.html').write_bytes(sync.fragment(self.inv).encode())

    def sync(self, check=lambda _: 4):
        return sync.refresh(self.docs, self.inv, 'https://example.org', True, check)

    def test_separate_clocks_and_digest(self):
        result = self.sync()
        self.assertEqual(result['sha256'], sync.sha(self.catalog.read_bytes()))
        self.assertEqual(json.loads(self.stats.read_bytes()), dict(stats=dict(n=1), generated='old',
                                                                   inventory=self.inv, downloads=result))
        with self.assertRaisesRegex(ValueError, 'No live files'):
            self.sync(lambda _: None)
        catalog = json.loads(self.catalog.read_bytes())
        catalog['resources'][0]['files'][0]['status'] = 'unavailable'
        self.catalog.write_bytes(sync.encode(catalog))
        with self.assertRaisesRegex(ValueError, 'provenance'):
            self.sync()

    def test_drift_and_network(self):
        before = self.catalog.read_bytes()
        with self.assertRaises(TimeoutError):
            self.sync(lambda _: self.fail_network())
        with self.assertRaisesRegex(ValueError, 'Size mismatch'):
            self.sync(lambda _: 3)
        self.page.write_bytes(self.page.read_bytes().replace(b'test.txt', b'other.txt'))
        with self.assertRaisesRegex(ValueError, 'Reconcile'):
            self.sync()
        self.assertEqual(self.catalog.read_bytes(), before)

    def fail_network(self):
        raise TimeoutError

    def test_concurrent_write(self):
        def changed(_):
            self.stats.write_bytes(b'new')
            return 4
        with self.assertRaisesRegex(ValueError, 'Concurrent change'):
            self.sync(changed)
        self.assertEqual(self.stats.read_bytes(), b'new')

    def test_rollback(self):
        old = self.catalog.read_bytes()
        write = sync.atomic
        def fail(path, data):
            if path == self.stats:
                raise OSError
            write(path, data)
        with patch.object(sync, 'atomic', fail), self.assertRaises(OSError):
            self.sync()
        self.assertEqual(self.catalog.read_bytes(), old)

    def test_wrong_snapshot(self):
        self.inv['manifest_sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'Receipt mismatch'):
            self.sync()


if __name__ == '__main__':
    unittest.main()
