import importlib.util
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('gen_bench', ROOT / 'scripts/generate_procedural_benchmark.py')
BENCH = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BENCH)


class ProceduralBenchmarkTest(unittest.TestCase):
    def test_small_batch_controllability_uniqueness_and_zero_leakage(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'bench'
            summary = BENCH.run_benchmark(out, seeds_per_combo=2, base_seed=910001)
            self.assertEqual(summary['total'], 42)
            self.assertEqual(summary['passed'], 42)
            self.assertEqual(summary['unique_layout_rate'], 1.0)
            self.assertEqual(summary['cross_split_leakage'], 0)
            # Controllability check: hard has more objects than medium, which has more than easy
            self.assertGreater(
                summary['by_difficulty']['hard']['mean_total_objects'],
                summary['by_difficulty']['medium']['mean_total_objects'],
            )
            self.assertGreater(
                summary['by_difficulty']['medium']['mean_total_objects'],
                summary['by_difficulty']['easy']['mean_total_objects'],
            )
            # Detour ratio controllability check: hard > medium > easy (monotonic!)
            self.assertGreater(
                summary['by_difficulty']['hard']['mean_detour_ratio'],
                summary['by_difficulty']['medium']['mean_detour_ratio'],
            )
            self.assertGreater(
                summary['by_difficulty']['medium']['mean_detour_ratio'],
                summary['by_difficulty']['easy']['mean_detour_ratio'],
            )
            self.assertTrue((out / 'dataset_index.json').is_file())
            self.assertTrue((out / 'benchmark_table.csv').is_file())
            self.assertTrue((out / 'benchmark_stats.png').is_file())


if __name__ == '__main__':
    unittest.main()
