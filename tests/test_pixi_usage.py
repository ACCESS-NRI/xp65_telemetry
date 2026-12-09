import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]


class PixiUsageTests(unittest.TestCase):
    def setUp(self):
        dashboard = json.loads((REPO / 'grafana/provisioning/dashboards/conda-telemetry.json').read_text())
        self.panels = {p['id']: p for p in dashboard['panels']}
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.execute('CREATE TABLE conda_env_sessions (user_id TEXT, env_name TEXT, event_time TEXT)')
        self.db.executemany('INSERT INTO conda_env_sessions VALUES (?, ?, ?)', [
            ('alice', 'are-pixi-py313', '2026-12-01T00:00:00+00:00'),
            ('alice', 'are-pixi-py313', '2026-12-02T00:00:00+00:00'),
            ('alice', 'are-pixi-py314', '2026-12-02T00:00:00+00:00'),
            ('bob', 'are-pixi-py313', '2026-12-03T00:00:00+00:00'),
            ('bob', 'analysis3-26.12', '2026-12-03T00:00:00+00:00'),
            ('conda-only', 'analysis3-26.12', '2026-12-03T00:00:00+00:00'),
            ('older-user', 'are-pixi-py315', '2026-10-01T00:00:00+00:00'),
        ])

    def query(self, panel_id, since='2026-12-01T00:00:00+00:00'):
        # These count/group queries are standard SQL. Substitute Grafana's time
        # macro and run the actual dashboard SQL against a small local fixture.
        sql = self.panels[panel_id]['targets'][0]['rawSql'].replace(
            '$__timeFilter(s.event_time)', 's.event_time >= ? AND s.event_time <= ?')
        return self.db.execute(sql, (since, '2026-12-09T23:59:59+00:00')).fetchall()

    def test_total_deduplicates_days_and_environments_and_excludes_conda(self):
        self.assertEqual(self.query(10), [(2,)])

    def test_per_environment_counts_and_time_range(self):
        self.assertEqual(self.query(11), [('are-pixi-py313', 2), ('are-pixi-py314', 1)])
        self.assertEqual(self.query(10, '2026-01-01T00:00:00+00:00'), [(3,)])

    def test_empty_period_shows_zero_total(self):
        self.assertEqual(self.query(10, '2026-12-08T00:00:00+00:00'), [(0,)])
        self.assertEqual(self.query(11, '2026-12-08T00:00:00+00:00'), [])

    def test_existing_flattener_accepts_minimal_pixi_records_alongside_conda(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for environment in ('are-pixi-py313', 'analysis3-26.12'):
                path = root / 'logs' / environment / 'alice' / 'imports.jsonl'
                path.parent.mkdir(parents=True)
                path.write_text(json.dumps({'user': 'alice', 'timestamp': '2026-12-01T00:00:00+00:00',
                                            'release': 'r-test'}) + '\n')
            output = root / 'events.ndjson'
            subprocess.run([sys.executable, str(REPO / 'ingester/dump_conda_telemetry.py'),
                            '--source-dir', str(root / 'logs'), '--output-file', str(output)],
                           check=True, capture_output=True)
            records = [json.loads(line) for line in output.read_text().splitlines()]
            self.assertEqual({r['env_name'] for r in records}, {'are-pixi-py313', 'analysis3-26.12'})
            self.assertEqual({r['user_id'] for r in records}, {'alice'})
            self.assertTrue(all(r['packages'] == [] for r in records))


if __name__ == '__main__':
    unittest.main()
