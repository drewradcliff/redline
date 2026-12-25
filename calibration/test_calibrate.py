"""Tests for calibrate.py. No network; the pinned TypeScript must be installed (`make tools`)."""
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import calibrate as c

BURN = "import time\nwhile time.process_time() < %s: pass\n"


class Measuring(unittest.TestCase):
    def test_cpu_time_includes_a_childs_own_children_and_excludes_waiting(self):
        script = "import subprocess, sys, time\nsubprocess.run([sys.executable, '-I', '-c', %r])\n%stime.sleep(0.4)" % (BURN % 0.3, BURN % 0.3)
        sample, _ = c.run([sys.executable, "-I", "-c", script], "/")
        cpu = sample["user_cpu_ns"] + sample["system_cpu_ns"]
        self.assertGreater(cpu, 0.58e9)
        self.assertGreater(sample["wall_ns"] - cpu, 0.3e9)

    def test_peak_memory_is_in_bytes_and_remembers_freed_memory(self):
        sample, _ = c.run([sys.executable, "-I", "-c", "a = bytearray(200 << 20)\nfor i in range(0, len(a), 4096): a[i] = 1\ndel a"], "/")
        self.assertGreater(sample["peak_rss_bytes"], 200 << 20)
        self.assertLess(sample["peak_rss_bytes"], 300 << 20)

    def test_maxrss_differs_by_system(self):
        self.assertEqual((c.peak_bytes(2048, 9999, "Darwin"), c.peak_bytes(2048, 2047, "Linux")), (2048, 2048 * 1024))
        self.assertIsNone(c.peak_bytes(2048, 2048, "Linux"))
        self.assertIsNone(c.statistics([1, None]))

    def test_a_program_that_hangs_is_killed_with_its_children(self):
        with tempfile.TemporaryDirectory() as tmp:
            mark = os.path.join(tmp, "alive")
            started = time.monotonic()
            with self.assertRaisesRegex(c.Stop, "took over"):
                c.run(["/bin/sh", "-c", "(sleep 2; : >'%s') & sleep 30" % mark], tmp, timeout_s=0.5)
            self.assertLess(time.monotonic() - started, 5)
            time.sleep(2)
            self.assertFalse(os.path.exists(mark))

    def test_the_callers_environment_does_not_reach_the_compiler(self):
        os.environ["GOGC"] = "off"
        try:
            self.assertNotIn("GOGC", c.run(["/usr/bin/env"], "/")[1])
        finally:
            del os.environ["GOGC"]

    def test_statistics(self):
        self.assertEqual(c.statistics([5, 1, 3, 100, 4]), {"count": 5, "median": 4, "min": 1, "max": 100, "mad": 1})
        self.assertEqual(c.statistics([1, 2])["median"], 1.5)


class Reading(unittest.TestCase):
    def test_errors_keep_the_place_and_code_only(self):
        self.assertEqual(c.parse_errors("b.ts(2,3): error TS2: secret\n  more\na.ts(1,1): error TS1: x\nFiles: 3\n"), ["a.ts(1,1) TS1", "b.ts(2,3) TS2"])

    def test_diagnostics(self):
        text = "Files:   3\nLines: 20\nSymbols: 5\nTypes: 7\nInstantiations: 9\nMemory used: 2K\nParse time: 0.010s\nBind time: 0.002s\nCheck time: 1.5s\n"
        got = c.parse_diagnostics(text)
        self.assertEqual((got["types"], got["live_heap_bytes"], got["check_ns"]), (7, 2048, 1500000000))
        with self.assertRaisesRegex(c.Stop, "types"):
            c.parse_diagnostics(text.replace("Types: 7\n", ""))

    def test_listing_skips_errors_and_redirected_copies(self):
        text = ("a.ts(1,1): error TS1: x\n  Imported via \"./no\" from file 'no.ts'\na.ts\n   Imported via \"./a\" from file 'b.ts'\n   Matched by include pattern\n"
                "copy.d.ts\n   Imported via \"p\" from file 'b.ts' with packageId 'p@1'\n   File redirects to file 'p.d.ts'\nb.ts\n")
        self.assertEqual(dict(c.parse_listing(text)), {"a.ts": ["b.ts"], "b.ts": []})

    def test_lines_as_the_compiler_counts_them(self):
        self.assertEqual([c.line_count(t.encode()) for t in ("", "a", "a\n", "a\r\nb\rc\u2028d")], [1, 1, 2, 4])

    def test_groups(self):
        want = {"packages/x/src/a.tsx": "own_source", "apps/web/test/a.ts": "own_tests", "src/a.test.ts": "own_tests", "src/test.ts": "own_source", "src/a.d.ts": "own_declarations_and_json",
                "src/a.json": "own_declarations_and_json", "node_modules/p/a.ts": "dependency_source", "node_modules/p/a.d.mts": "dependency_declarations", "typescript:lib.d.ts": "typescript_libraries"}
        self.assertEqual({p: c.group(p) for p in want}, want)

    def test_a_file_outside_the_reference_is_refused(self):
        with self.assertRaisesRegex(c.Stop, "outside"):
            c.locate("../../other/a.ts", "/r/project", "app")

    def test_a_changed_reference_is_noticed(self):
        facts = {"types": 1, "errors": ["a TS1"]}
        self.assertEqual(c.differences(facts, facts), [])
        self.assertEqual(c.differences(facts, {"types": 2, "errors": ["b TS1"]}), ["unexpected error: a TS1", "missing error: b TS1", "types: found 1, expected 2"])


class Topology(unittest.TestCase):
    def test_a_graph_worked_out_by_hand(self):
        # test > a > b <> c > d, and e alone.
        got = c.topology({"a.ts": {"b.ts"}, "b.ts": {"c.ts"}, "c.ts": {"b.ts", "d.ts"}, "d.ts": set(), "e.ts": set(), "a.test.ts": {"a.ts"}})
        self.assertEqual((got["files"], got["source_files"], got["test_files"], got["imports_total"]), (6, 5, 1, 5))
        self.assertEqual(got["imports_per_source_file"]["distribution"], [(0, 2), (1, 2), (2, 1)])
        self.assertEqual(got["importers_per_source_file"]["distribution"], [(0, 1), (1, 3), (2, 1)])
        # a: test. b: a, c, test. c: a, b, test. d: a, b, c, test. e: none.
        self.assertEqual(got["affected_by_changing_a_source_file"]["distribution"], [(0, 1), (1, 1), (3, 2), (4, 1)])
        self.assertEqual((got["largest_cycle_files"], got["longest_chain"]), (2, 4))
        self.assertAlmostEqual(got["files_in_cycles_percent"], 100 * 2 / 6)
        self.assertAlmostEqual(got["affected_median_percent"], 100 * 3 / 6)

    def test_agrees_with_a_direct_search_on_a_tangled_graph(self):
        n = 60
        graph = {"%d.ts" % i: {"%d.ts" % ((i * k + 7) % n) for k in range(1, 1 + i % 4)} - {"%d.ts" % i} for i in range(n)}

        def dependents(f):
            seen, todo = {f}, [f]
            while todo:
                at = todo.pop()
                for g in graph:
                    if at in graph[g] and g not in seen:
                        seen.add(g)
                        todo.append(g)
            return seen - {f}
        got = c.topology(graph)
        self.assertEqual(got["affected_by_changing_a_source_file"], c.spread([len(dependents(f)) for f in graph]))
        cyclic = [f for f in graph if any(f in dependents(g) for g in dependents(f))]
        self.assertAlmostEqual(got["files_in_cycles_percent"], 100 * len(cyclic) / n)

    def test_percentiles_are_real_values(self):
        self.assertEqual([c.percentile(range(1, 11), p) for p in (0, 50, 90, 99, 100)], [1, 5, 9, 9, 10])


class Limits(unittest.TestCase):
    def test_exactly_the_approved_limits(self):
        project = {"complexity": {"types_per_1000_lines": 1000, "instantiations_per_1000_lines": 1000},
                   "cost": {"cpu_ns": {"median": 1000}, "live_heap_bytes": {"median": 1000}},
                   "topology": {"imports_per_source_file": {"median": 2, "p90": 10, "p99": 30}, "importers_per_source_file": {"median": 2, "p90": 10, "p99": 30},
                                "files_in_cycles_percent": 30, "affected_median_percent": 60}}

        def failing(section, key, value, at=None):
            changed = json.loads(json.dumps(project))
            if at:
                changed[section][key][at] = value
            else:
                changed[section][key] = value
            return [r["measure"] for r in c.compare(changed, project) if not r["within"]]
        self.assertEqual(len(c.LIMITS), 12)
        for section, key, at in (("complexity", "types_per_1000_lines", None), ("complexity", "instantiations_per_1000_lines", None), ("cost", "cpu_ns", "median"), ("cost", "live_heap_bytes", "median")):
            self.assertEqual([len(failing(section, key, v, at)) for v in (666, 667, 1500, 1501)], [1, 0, 0, 1], key)
        for key in ("imports_per_source_file", "importers_per_source_file"):
            self.assertEqual([len(failing("topology", key, v, "median")) for v in (0, 4, 5)], [0, 0, 1], key)
            self.assertEqual([len(failing("topology", key, v, "p99")) for v in (19, 20, 45, 46)], [1, 0, 0, 1], key)
        self.assertEqual([len(failing("topology", "files_in_cycles_percent", v)) for v in (19, 20, 40, 41)], [1, 0, 0, 1])
        self.assertEqual([len(failing("topology", "affected_median_percent", v)) for v in (44, 45, 75, 76)], [1, 0, 0, 1])


class WithTheRealCompiler(unittest.TestCase):
    def test_a_small_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.realpath(tmp)
            files = {"tsconfig.json": '{"compilerOptions": {"noEmit": true, "strict": true, "module": "preserve"}, "include": ["src"]}',
                     "src/a.ts": "import { b } from './b';\nimport type { D } from './d';\nexport const a: D = b;\n",
                     "src/b.ts": "import './c';\nexport const b: string = 1;\n", "src/c.ts": "export const c = () => import('./b');\n",
                     "src/d.ts": "export type D = string;\n", "src/a.test.ts": "export * from './a';\n"}
            os.mkdir(os.path.join(home, "src"))
            for name, text in files.items():
                with open(os.path.join(home, name), "w") as f:
                    f.write(text)
            tsc = [os.path.join(c.TYPESCRIPT, "lib", "tsc"), "-p", ".", "--pretty", "false"]
            sample, text = c.run(tsc + ["--extendedDiagnostics"], home)
            self.assertEqual((sample["exit_status"], c.parse_errors(text)), (2, ["src/b.ts(2,14) TS2322"]))
            counts, listing = c.parse_diagnostics(text), c.parse_listing(c.run(tsc + ["--explainFiles"], home)[1])
            content, graph = c.contents(listing, home, ".")
            self.assertEqual((len(listing), sum(content["lines_by_origin"].values())), (counts["files"], counts["lines"]))
            self.assertEqual((graph["files"], graph["imports_total"], graph["largest_cycle_files"], graph["longest_chain"]), (5, 5, 2, 3))
            before = content["inputs_sha256"]
            with open(os.path.join(home, "src/d.ts"), "a") as f:
                f.write("\n")
            self.assertNotEqual(c.contents(listing, home, ".")[0]["inputs_sha256"], before)


if __name__ == "__main__":
    unittest.main()
