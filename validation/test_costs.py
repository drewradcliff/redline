#!/usr/bin/env python3
"""Tests of the parts of costs.py that need neither the pinned tools nor element-web."""
import os
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import costs
import validate as v


class Coverage(unittest.TestCase):
    def report(self, *scripts):
        return {"result": [{"url": u, "functions": [{"functionName": n, "ranges": [{"count": k}]} for n, k in f]} for u, f in scripts]}

    def test_only_named_functions_that_ran_count(self):
        with tempfile.TemporaryDirectory() as tree:
            root = "file://" + os.path.realpath(tree) + "/"
            test, module = root + "test/a.test.ts", root + costs.EDITED
            self.assertEqual(costs.called(self.report((test, []), (module, [("", 1), ("costOf", 0)])), tree), ("test/a.test.ts", True, []))
            self.assertEqual(costs.called(self.report((test, []), (module, [("", 1), ("costOf", 3), ("create", 1)])), tree), ("test/a.test.ts", True, ["costOf", "create"]))
            self.assertEqual(costs.called(self.report((test, [("x", 1)])), tree), ("test/a.test.ts", False, []))
            # The process that starts the others, and one that loaded two test files.
            self.assertIsNone(costs.called(self.report(("node:internal/x", [])), tree)[0])
            self.assertIsNone(costs.called(self.report((test, []), (root + "test/b.test.ts", [])), tree)[0])


class Graph(unittest.TestCase):
    def test_direct_and_indirect_tests_with_a_cycle(self):
        imports = {"src/a.ts": {"src/b.ts"}, "src/b.ts": {"src/a.ts", "src/c.ts"}, "src/c.ts": set(), "src/d.ts": set(), "test/a.test.ts": {"src/a.ts"}, "test/c.test.ts": {"src/c.ts"}}
        # In the order a, b, c, d.
        self.assertEqual(costs.reach(imports), ([1, 0, 1, 0], [1, 1, 2, 0]))


class Reports(unittest.TestCase):
    def test_totals_come_only_from_whole_lines(self):
        self.assertEqual(costs.totals("# pass 3\n    # fail 9\n# fail 0\n# duration_ms 5\n"), {"pass": 3, "fail": 0})

    def test_the_sample_does_not_depend_on_the_order_it_is_given_in(self):
        paths = ["src/%d.test.ts" % n for n in range(50)]
        self.assertEqual(costs.sample_order(paths), costs.sample_order(paths[::-1]))
        self.assertNotEqual(costs.sample_order(paths), paths)

    def test_commands_take_turns_and_warmups_are_left_out(self):
        order = []
        commands = [(n, ["/bin/sh", "-c", "echo " + n], "/", None, lambda s, text: order.append(text.strip())) for n in "ab"]
        out = costs.in_turn(commands, 2)
        self.assertEqual("".join(order), "abbaab")
        self.assertEqual([len(s) for s in out.values()], [2, 2])


class Published(unittest.TestCase):
    def test_the_published_results_can_be_shown_and_hold_no_path(self):
        home = os.path.join(costs.HERE, "costs")
        names = sorted(os.listdir(home))
        self.assertEqual({n.rsplit("-", 1)[1] for n in names}, {"coverage.json", "graph.json", "tests.json", "bundles.json", "processes.json"})
        for name in names:
            with open(os.path.join(home, name), "rb") as f:
                data = f.read()
            result = v.parse(data)
            self.assertEqual((result["schema"], v.mismatch(result["host"], v.HOST)), (costs.SCHEMA, None))
            self.assertTrue(costs.to_markdown(result))
            # Not the names of whoever runs this test: "runner", CI's user, is also a word in the data.
            self.assertFalse(costs.names_somebody(data.decode(), set()))

    def test_names_and_paths_are_noticed(self):
        self.assertTrue(costs.names_somebody('{"a": "by Alice"}', {"alice"}))
        self.assertTrue(costs.names_somebody('{"a": "/Users/x"}', set()))
        self.assertFalse(costs.names_somebody('{"a": "malice"}', {"alice"}))

    def test_the_coverage_is_the_confirmed_one(self):
        with open(os.path.join(costs.HERE, "costs", "2026-12-26-mac-m4-coverage.json"), "rb") as f:
            rows = v.parse(f.read())["found"]["selections"]
        self.assertEqual([tuple(r.values()) for r in rows], [(1, 44, 1, 1), (5, 159, 5, 3), (15, 473, 15, 4), (60, 1434, 60, 4), (400, 7791, 85, 4)])


class Sampling(unittest.TestCase):
    def test_a_process_tree_is_seen_whole_and_at_one_moment(self):
        script = "import subprocess,sys; ps=[subprocess.Popen([sys.executable,'-c','x=bytearray(b\"x\")*50000000; import time; time.sleep(1)']) for _ in range(3)]; [p.wait() for p in ps]"
        got = costs.sampled([sys.executable, "-c", script], "/", {})
        self.assertGreaterEqual(got["most_processes"], 4)
        # Three children of 50 MB each at the same moment, and not counted several times.
        self.assertGreater(got["highest_memory_bytes"], 140e6)
        self.assertLess(got["highest_memory_bytes"], 400e6)

    def test_a_process_that_has_ended_has_no_memory(self):
        child = subprocess.Popen(["/usr/bin/true"])
        child.wait()
        self.assertIsNone(costs.Processes().memory(child.pid))

    def test_a_failed_command_gives_nothing(self):
        with self.assertRaises(v.Stop):
            costs.sampled(["/bin/sh", "-c", "sleep 0.2; exit 1"], "/", {})


if __name__ == "__main__":
    unittest.main()
