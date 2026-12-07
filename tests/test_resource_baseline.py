import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / 'app' / 'resource_baseline.py'


def load_script():
    spec = importlib.util.spec_from_file_location('resource_baseline', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ResourceBaselineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.script = load_script()

    def tearDown(self):
        self.temp.cleanup()

    def write(self, relative, value):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding='ascii')

    def make_v2(self):
        self.write('memory.current', '1048576\n')
        self.write('memory.max', '1073741824\n')
        self.write('memory.stat', 'anon 524288\ninactive_file 131072\nfile 262144\n')
        self.write('memory.swap.current', '0\n')
        self.write('memory.swap.max', '1073741824\n')
        self.write('memory.swap.peak', '4096\n')
        self.write('cpu.max', '100000 100000\n')
        self.write('cpu.stat', (
            'usage_usec 2000000\n'
            'user_usec 1500000\n'
            'system_usec 500000\n'
            'nr_periods 10\n'
            'nr_throttled 2\n'
            'throttled_usec 50000\n'
        ))
        self.write('pids.current', '20\n')
        self.write('pids.peak', '52\n')
        self.write('pids.max', '256\n')

    def test_v2_snapshot_keeps_zero_swap_and_matches_runtime_working_memory(self):
        self.make_v2()

        sample = self.script.read_snapshot(self.root)

        self.assertEqual(sample['cgroup_version'], 2)
        self.assertEqual(sample['memory']['current'], 1048576)
        self.assertEqual(sample['memory']['anon'], 524288)
        self.assertEqual(sample['memory']['working'], 1048576 - 131072)
        self.assertEqual(sample['memory']['swap_current'], 0)
        self.assertEqual(sample['memory']['swap_peak'], 4096)
        self.assertEqual(sample['cpu']['quota_cpus'], 1.0)
        self.assertEqual(sample['cpu']['throttled_usec'], 50000)
        self.assertEqual(sample['pids']['peak'], 52)
        self.assertEqual(self.script.missing_core_metrics(sample), [])

    def test_cpu_delta_uses_interval_not_cumulative_counters(self):
        self.make_v2()
        previous = self.script.read_snapshot(self.root)
        self.write('cpu.stat', (
            'usage_usec 3000000\n'
            'user_usec 2200000\n'
            'system_usec 800000\n'
            'nr_periods 14\n'
            'nr_throttled 4\n'
            'throttled_usec 150000\n'
        ))
        current = self.script.read_snapshot(self.root)

        self.script.add_cpu_delta(current, previous, 2.0)

        self.assertEqual(current['cpu']['delta_usage_usec'], 1000000)
        self.assertEqual(current['cpu']['usage_cores'], 0.5)
        self.assertEqual(current['cpu']['delta_nr_periods'], 4)
        self.assertEqual(current['cpu']['delta_nr_throttled'], 2)
        self.assertEqual(current['cpu']['throttled_period_ratio'], 0.5)
        self.assertEqual(current['cpu']['delta_throttled_usec'], 100000)
        self.assertEqual(current['cpu']['throttled_time_ratio'], 0.05)

    def test_v1_snapshot_derives_swap_and_normalizes_cpu_units(self):
        self.write('memory/memory.usage_in_bytes', '2000\n')
        self.write('memory/memory.limit_in_bytes', '2000\n')
        self.write('memory/memory.stat', 'total_rss 300\ntotal_inactive_file 100\n')
        self.write('memory/memory.memsw.usage_in_bytes', '2500\n')
        self.write('memory/memory.memsw.limit_in_bytes', '3000\n')
        self.write('cpu,cpuacct/cpu.cfs_quota_us', '100000\n')
        self.write('cpu,cpuacct/cpu.cfs_period_us', '100000\n')
        self.write('cpu,cpuacct/cpu.stat', (
            'nr_periods 7\nnr_throttled 1\nthrottled_time 25000000\n'
        ))
        self.write('cpu,cpuacct/cpuacct.usage', '4000000000\n')

        sample = self.script.read_snapshot(self.root)

        self.assertEqual(sample['cgroup_version'], 1)
        self.assertEqual(sample['memory']['anon'], 300)
        self.assertEqual(sample['memory']['working'], 1900)
        self.assertEqual(sample['memory']['swap_current'], 500)
        self.assertEqual(sample['memory']['swap_limit'], 1000)
        self.assertEqual(sample['cpu']['usage_usec'], 4000000)
        self.assertEqual(sample['cpu']['throttled_usec'], 25000)
        self.assertEqual(sample['cpu']['quota_cpus'], 1.0)
        self.assertEqual(self.script.missing_core_metrics(sample), [])

    def test_cli_writes_jsonl_and_summary(self):
        self.make_v2()
        output = self.root / 'baseline.jsonl'

        result = subprocess.run(
            [sys.executable, str(SCRIPT), '--cgroup-root', str(self.root),
             '--samples', '2', '--interval', '0.01', '--output', str(output)],
            capture_output=True, text=True, encoding='utf-8', check=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        samples = [json.loads(line) for line in output.read_text(encoding='utf-8').splitlines()]
        summary = json.loads(result.stderr)
        self.assertEqual(len(samples), 2)
        self.assertIsNone(samples[0]['cpu']['usage_cores'])
        self.assertEqual(samples[1]['cpu']['delta_usage_usec'], 0)
        self.assertEqual(summary['samples'], 2)
        self.assertEqual(summary['memory_current_max'], 1048576)
        self.assertEqual(summary['anon_max'], 524288)
        self.assertEqual(summary['swap_current_max'], 0)

    def test_cli_fails_when_core_metrics_are_missing(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), '--cgroup-root', str(self.root), '--samples', '1'],
            capture_output=True, text=True, encoding='utf-8', check=False,
        )

        self.assertEqual(result.returncode, 2)
        error = json.loads(result.stderr)
        self.assertEqual(error['event'], 'error')
        self.assertEqual(error['missing'], [
            'memory.current',
            'memory.stat anon/rss',
            'memory.swap.current',
            'cpu.stat nr_periods/nr_throttled',
            'cpu.stat throttled_usec/throttled_time',
        ])


if __name__ == '__main__':
    unittest.main()
