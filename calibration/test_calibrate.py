"""Tests for calibrate.py. No network; the pinned TypeScript must be installed (`make tools`)."""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import known_errors

c = known_errors.c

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

    def test_only_files_inside_the_reference_are_accepted_whatever_links_lead_there(self):
        with tempfile.TemporaryDirectory() as tmp:
            for d in ("real/project/app/node_modules", "real/project-2", "real/store"):
                os.makedirs(os.path.join(tmp, d))
            for f in ("project/app/a.ts", "project/b.ts", "project-2/a.ts", "store/a.ts"):
                open(os.path.join(tmp, "real", f), "w").close()
            os.symlink("real", os.path.join(tmp, "linked"))
            os.symlink("../../../store", os.path.join(tmp, "real/project/app/node_modules/out"))
            os.symlink("../..", os.path.join(tmp, "real/project/app/node_modules/in"))
            physical = os.path.join(os.path.realpath(tmp), "real", "project")
            for home in (os.path.join(tmp, "real/project"), os.path.join(tmp, "linked/project")):
                self.assertEqual(c.locate("a.ts", home, "app"), ("app/a.ts", os.path.join(physical, "app/a.ts")))
                self.assertEqual(c.locate(os.path.join(physical, "b.ts"), home, "app")[0], "b.ts")
                self.assertEqual(c.locate("node_modules/in/b.ts", home, "app")[0], "app/node_modules/in/b.ts")
                for outside in ("../../project-2/a.ts", "../../store/a.ts", "node_modules/out/a.ts", "/etc/hosts", "../.."):
                    with self.assertRaisesRegex(c.Stop, "outside", msg=outside):
                        c.locate(outside, home, "app")

    def test_repeated_errors_are_counted(self):
        once, twice = {"errors": ["a TS1", "b TS2"]}, {"errors": ["a TS1", "a TS1", "b TS2"]}
        self.assertEqual(c.differences(twice, twice), [])
        self.assertEqual(c.differences(twice, once), ["unexpected error: a TS1"])
        self.assertEqual(c.differences(once, twice), ["missing error: a TS1"])
        self.assertEqual(c.differences({"errors": ["a TS1"] * 4}, once), ["unexpected error: a TS1"] * 3 + ["missing error: b TS2"])
        self.assertEqual(c.parse_errors("a.ts(1,1): error TS1: x\na.ts(1,1): error TS1: y\n"), ["a.ts(1,1) TS1"] * 2)

    def test_a_changed_reference_is_noticed(self):
        facts = {"types": 1, "errors": ["a TS1"]}
        self.assertEqual(c.differences(facts, facts), [])
        self.assertEqual(c.differences(facts, {"types": 2, "errors": ["b TS1"]}), ["unexpected error: a TS1", "missing error: b TS1", "types: found 1, expected 2"])


class PackageManagers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        state, c.STATE = c.STATE, self.tmp.name
        self.addCleanup(setattr, c, "STATE", state)
        self.home = os.path.join(c.STATE, "pnpm-1")
        os.makedirs(os.path.join(self.home, "lib"))
        for name in ("pnpm", "lib/a.js"):
            with open(os.path.join(self.home, name), "w") as f:
                f.write(name)
        os.chmod(os.path.join(self.home, "pnpm"), 0o755)
        # The same digest that src/toolchain.blood documents, computed with the system's tools.
        script = "find . -type f | sed 's#^\\./##' | LC_ALL=C sort | xargs %s | %s" % ((("shasum -a 256"),) * 2 if sys.platform == "darwin" else ("sha256sum",) * 2)
        want = c.command(["/bin/sh", "-c", script], self.home).split()[0]
        self.pins = {"pnpm": {"version": "1", "any": {"url": "https://invalid.invalid/", "sha256": "0", "installed_sha256": want}}}

    def refused(self):
        with self.assertRaisesRegex(c.Stop, "It was not started"):
            c.package_manager("pnpm", self.pins)

    def test_an_intact_one_is_used_again(self):
        self.assertEqual(c.package_manager("pnpm", self.pins), [os.path.join(self.home, "pnpm")])

    def test_a_changed_file_is_refused(self):
        with open(os.path.join(self.home, "lib/a.js"), "a") as f:
            f.write(" ")
        self.refused()

    def test_an_added_file_a_link_and_a_lost_permission_are_refused(self):
        extra = os.path.join(self.home, "extra")
        open(extra, "w").close()
        self.refused()
        os.remove(extra)
        os.symlink("lib", extra)
        self.refused()
        os.remove(extra)
        c.package_manager("pnpm", self.pins)
        os.chmod(os.path.join(self.home, "pnpm"), 0o644)
        self.refused()

    def test_a_linked_directory_is_refused(self):
        os.rename(self.home, self.home + "-real")
        os.symlink(self.home + "-real", self.home)
        self.refused()


class Committed(unittest.TestCase):
    def test_names_that_differ_only_in_how_a_line_ends(self):
        with tempfile.TemporaryDirectory() as home:
            names = ["a\rb", "a\nb", "a\r\nb", "tab\there", "\u00fc"]
            for name in names:
                known_errors.write(os.path.join(home, name), json.dumps(name))
            commit = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "all"]
            for args in (["init", "-q"], ["add", "."], commit):
                c.command(["git"] + args, home)
            self.assertEqual(sorted(c.committed(home, "HEAD")), sorted(names))
            self.assertEqual(c.unlike_commit(home, "HEAD"), [])
            for name in names:
                with self.subTest(name=name):
                    known_errors.write(os.path.join(home, name), "changed")
                    self.assertEqual(c.unlike_commit(home, "HEAD"), [" M " + name])
                    known_errors.write(os.path.join(home, name), json.dumps(name))
            # Not text at all. macOS cannot store such a file, so only the commit has it.
            blob = c.committed(home, "HEAD")["a\rb"][1]
            c.command(["git", "update-index", "--add", "--cacheinfo", b"100644," + blob.encode() + b",\xff"], home)
            c.command(["git"] + commit, home)
            self.assertEqual(c.unlike_commit(home, "HEAD"), [" D " + os.fsdecode(b"\xff")])

    def test_a_commit_that_is_not_there(self):
        with tempfile.TemporaryDirectory() as home:
            c.command(["git", "init", "-q"], home)
            with self.assertRaisesRegex(c.Stop, "git failed"):
                c.committed(home, "1" * 40)


class References(unittest.TestCase):
    def test_a_change_that_git_is_told_to_overlook(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(c, "STATE", tmp):
            home, path = os.path.join(tmp, "small"), os.path.join(tmp, "small", "a.ts")
            os.mkdir(home)
            for name in ("small/a.ts", "small/lock", "small.installed.json"):
                known_errors.write(os.path.join(tmp, name), "1\n")
            os.symlink("a.ts", os.path.join(home, "link"))
            for args in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "all"]):
                c.command(["git"] + args, home)
            ref = {"name": "small", "commit": c.command(["git", "rev-parse", "HEAD"], home).strip(), "lockfile": "lock", "lockfile_sha256": c.sha256_file(os.path.join(home, "lock")), "config_from": None}
            for flag in ("assume-unchanged", "skip-worktree"):
                with self.subTest(flag=flag):
                    self.assertEqual(c.check_reference(ref), home)
                    c.command(["git", "update-index", "--" + flag, "a.ts"], home)
                    known_errors.write(path, "2\n")
                    self.assertEqual(c.command(["git", "status", "--porcelain"], home), "")
                    with self.assertRaisesRegex(c.Stop, "has changed files"):
                        c.check_reference(ref)
                    c.command(["git", "update-index", "--no-" + flag, "a.ts"], home)
                    c.command(["git", "checkout", "-q", "."], home)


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


class Generated(unittest.TestCase):
    SAMPLE = {"wall_ns": 1, "user_cpu_ns": 1, "system_cpu_ns": 1, "peak_rss_bytes": 1, "exit_status": 0}

    def generate(self, answers):
        """`answers`: the exit status and commit of each start of the generator."""
        answers = iter(answers)

        def generator(args, cwd):
            os.mkdir(args[1])
            status, commit = next(answers)
            return dict(self.SAMPLE, exit_status=status), json.dumps({"commit": commit})
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(c, "run", generator):
            home, report = c.generate(tmp)
            self.assertEqual(os.listdir(tmp), [os.path.basename(home)])
            return report

    def test_every_generation_must_give_the_recorded_project(self):
        self.assertEqual(self.generate([(0, "a")] * 3)["commit"], "a")
        for bad in ([(1, "a")] * 3, [(0, "a"), (0, "a"), (1, "a")], [(0, "a"), (-9, "a"), (0, "a")]):
            with self.assertRaisesRegex(c.Stop, "not the recorded one"):
                self.generate(bad)
        with self.assertRaisesRegex(c.Stop, "same project every time"):
            self.generate([(0, "a"), (0, "a"), (0, "b")])

    def test_projects_take_turns_and_the_order_reverses(self):
        facts = {"exit_status": 0, "errors": [], "files": 1, "lines": 1, "symbols": 1, "types": 1, "instantiations": 1}
        text = "Files: 1\nLines: 1\nSymbols: 1\nTypes: 1\nInstantiations: 1\nMemory used: 1K\nParse time: 1s\nBind time: 1s\nCheck time: 1s\n"
        projects = [({"name": n}, ([n], "/", facts, {}, {})) for n in "abc"]
        started = []

        def compiler(args, cwd):
            started.append(args[0])
            return dict(self.SAMPLE), text
        with mock.patch.object(c, "run", compiler):
            runs = c.time_in_turn(projects)
        self.assertEqual("".join(started), "abccba" * c.RUNS + "abccba")
        self.assertEqual([len(r) for r in runs.values()], [2 * (1 + c.RUNS)] * 3)
        self.assertEqual(sorted(r["order"] for rs in runs.values() for r in rs), list(range(len(started))))
        for status, wrong in ((-9, text), (0, text.replace("Types: 1", "Types: 2")), (0, "x.ts(1,1): error TS1: x\n" + text)):
            with mock.patch.object(c, "run", lambda args, cwd: (dict(self.SAMPLE, exit_status=status), wrong)), self.assertRaises(c.Stop):
                c.time_in_turn(projects)

    def test_a_distant_or_unknown_peak_is_reported_and_is_not_a_limit(self):
        peak = lambda v: {"cost": {"peak_rss_bytes": v and {"median": v}}}
        self.assertEqual([c.peak_check(peak(v), peak(100))["investigate"] for v in (66, 67, 150, 151, None)], [True, False, False, True, None])
        self.assertIsNone(c.peak_check(peak(100), peak(None))["ratio"])
        self.assertEqual(len(c.LIMITS), 12)
        self.assertFalse([row for row in c.LIMITS if "peak_rss_bytes" in row[2]])

    def test_missing_one_limit_fails_and_still_writes_everything(self):
        # Part C stops it only when `loaded_scripts.unmet` names a line, which it does only when enforced.
        for within, unmet, why in ((True, [], None), (False, [], "misses 1 of 12 limits: CPU time to check"), (False, ["Light"], "misses 1 of 12"), (True, ["Light"], "does not meet part C: Light")):
            with self.subTest(within=within, unmet=unmet), tempfile.TemporaryDirectory() as tmp:
                rows = [{"measure": "Types", "within": True}, {"measure": "CPU time to check", "within": within}]
                about = ([], "", {}, {}, {})
                patches = [mock.patch.object(c, "ROOT", tmp), mock.patch.object(c, "STATE", tmp), mock.patch.object(c, "wait_until_quiet", lambda busy: ({"power_source": "ac", "power_mode": "automatic"}, 0.1)),
                           mock.patch.object(c, "generate", lambda into: (into, {"commit": "a"})), mock.patch.object(c, "describe", lambda ref, home=None: about), mock.patch.object(c, "require_expected", lambda ref, facts: None),
                           # Where a result comes from has tests of its own, in test_provenance.py.
                           mock.patch.object(c, "program", lambda path: mock.Mock(**{"Record.return_value.finish.return_value": {}, "write": lambda name, text, problem: known_errors.write(os.path.join(tmp, "results", name), text),
                                                                                     "part_c.return_value": {"verdict": "would fail"}, "unmet.return_value": unmet})),
                           mock.patch.object(c, "time_in_turn", lambda described: {ref["name"]: [] for ref, _ in described}), mock.patch.object(c, "summarize", lambda ref, about, runs: {"name": ref["name"]}),
                           mock.patch.object(c, "compare", lambda project, primary: rows), mock.patch.object(c, "peak_check", lambda project, primary: None), mock.patch.object(c, "to_markdown", lambda result: ""), mock.patch("builtins.print")]
                for p in patches:
                    p.start()
                try:
                    if not why:
                        c.measure(False)
                    else:
                        with self.assertRaisesRegex(c.Stop, why):
                            c.measure(False)
                finally:
                    for p in patches:
                        p.stop()
                with open(os.path.join(tmp, "results", "calibration.json"), encoding="utf-8") as f:
                    result = json.load(f)
                self.assertEqual((result["generated_passes"], result["part_c"], [p["name"] for p in result["projects"]]), (within, {"verdict": "would fail"}, ["element-web", "generated", "playwright"]))


class KnownErrors(unittest.TestCase):
    ERRORS = ["a.ts(1,1) TS1", "a.ts(1,1) TS1"]
    # (exit status, whether the known errors are printed) that each version must never be accepted with
    WRONG = {False: [(-9, False), (-9, True), (-11, True), (0, True), (0, False), (1, True), (2, False), (134, True)],
             True: [(-9, False), (-11, False), (1, False), (2, False), (2, True), (0, True), (134, False)]}

    def measure(self, wrong_at=None, wrong=None):
        """Runs the whole experiment on a small repository, with one compiler run going wrong."""
        seen = []
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.join(tmp, "fake")
            os.mkdir(home)
            with open(os.path.join(home, "a.ts"), "w") as f:
                f.write("broken")
            for args in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "x"]):
                c.command(["git"] + args, home)
            facts = {"exit_status": 2, "errors": self.ERRORS}

            def correct(home, errors, edits):
                edits.write(os.path.join(home, "a.ts"), "fixed")
                edits.write(os.path.join(home, "added.ts"), "")

            def compiler(args, cwd):
                corrected = known_errors.read(os.path.join(home, "a.ts")) == "fixed"
                status, errors = (0, False) if corrected else (2, True)
                if len(seen) == wrong_at:
                    status, errors = wrong
                seen.append((corrected, "--declaration" in args, "--extendedDiagnostics" in args))
                text = "a.ts(1,1): error TS1: x\n" * (2 if errors else 0)
                text += "Files: 1\nLines: 1\nSymbols: 1\nTypes: 1\nInstantiations: 1\nMemory used: 1K\nParse time: 1s\nBind time: 1s\nCheck time: 1s\n"
                return {"wall_ns": 1, "user_cpu_ns": 1, "system_cpu_ns": 1, "peak_rss_bytes": 1, "exit_status": status}, text
            patches = [mock.patch.object(c, "STATE", tmp), mock.patch.object(c, "run", compiler), mock.patch.object(c, "check_reference", lambda ref: home), mock.patch.object(c, "load", lambda *a: facts),
                       mock.patch.object(c, "describe", lambda ref: (["tsc"], home, facts, {}, {})), mock.patch.object(known_errors, "ROUNDS", 1), mock.patch.dict(known_errors.CORRECT, fake=correct)]
            for p in patches:
                p.start()
            try:
                return known_errors.measure({"name": "fake", "directory": ".", "config": "tsconfig.json", "config_from": None}, mock.Mock()), seen
            finally:
                for p in patches:
                    p.stop()
                self.assertEqual((sorted(os.listdir(home)), known_errors.read(os.path.join(home, "a.ts"))), ([".git", "a.ts"], "broken"))

    def test_every_run_must_exit_as_its_version_should(self):
        result, runs = self.measure()
        self.assertEqual([v["errors"] for v in result["versions"]], [2, 0])
        # Warmups, timed runs and diagnostics, with and without the declaration check.
        self.assertEqual((len(runs), len(set(runs))), (10, 6))
        for at, (corrected, _, _) in enumerate(runs):
            for wrong in self.WRONG[corrected]:
                with self.subTest(run=at, kind=runs[at], wrong=wrong), self.assertRaisesRegex(c.Stop, "exited with|different errors"):
                    self.measure(at, wrong)

    def test_a_killed_compiler_is_not_a_clean_check(self):
        killed, text = c.run(["/bin/sh", "-c", "kill -9 $$"], "/")
        self.assertEqual((killed["exit_status"], c.parse_errors(text)), (-9, []))
        with self.assertRaisesRegex(c.Stop, "exited with -9, not 0"):
            c.require_answer("corrected", killed, text, 0, [])

    def test_the_published_runs_all_exited_as_they_should(self):
        results = os.path.join(c.HERE, "results")
        checked = 0
        for name in sorted(os.listdir(results)):
            with open(os.path.join(results, name), encoding="utf-8") as f:
                for project in json.load(f)["projects"]:
                    pinned = c.load("expected", project["name"] + ".json")["exit_status"]
                    for run in project["runs"]:
                        self.assertEqual(run["exit_status"], 0 if run["kind"] == "corrected" else pinned, (name, run))
                        checked += 1
        self.assertGreaterEqual(checked, 120)

    def test_only_missing_keys_are_added(self):
        target = {"a": "kept", "b": {"c": 1}}
        known_errors.add_missing(target, {"a": "other", "b": {"c": 2, "d": 3}, "e": {"f": 4}})
        self.assertEqual(target, {"a": "kept", "b": {"c": 1, "d": 3}, "e": {"f": 4}})

    def test_a_correction_that_does_not_apply_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.ts")
            for text in ("nothing", "old old"):
                known_errors.write(path, text)
                with self.assertRaisesRegex(c.Stop, "cannot correct a.ts"):
                    known_errors.replace(known_errors.Edits(tmp), path, "old", "new")
                self.assertEqual(known_errors.read(path), text)


class Limits(unittest.TestCase):
    def test_exactly_the_approved_limits(self):
        project = {"complexity": {"types_per_1000_lines": 1000, "instantiations_per_1000_lines": 1000},
                   "cost": {"cpu_ns": {"median": 1000}, "live_heap_bytes": {"median": 1000}},
                   "topology": {"imports_per_source_file": {"median": 2, "p90": 10, "p99": 30}, "importers_per_source_file": {"median": 2, "p90": 10, "p99": 30},
                                "files_in_cycles_percent": 30, "affected_median_percent": 60}}

        self.assertEqual([r["part"] for r in c.compare(project, project)], ["A"] * 10 + ["B"] * 2)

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
            self.check(os.path.realpath(tmp))

    def test_through_links_to_the_project_and_to_the_compiler(self):
        typescript = c.TYPESCRIPT
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "far/away/project"))
            os.symlink("far/away/project", os.path.join(tmp, "project"))
            os.symlink(os.path.realpath(typescript), os.path.join(tmp, "typescript"))
            c.TYPESCRIPT = os.path.join(tmp, "typescript")
            try:
                self.check(os.path.join(tmp, "project"))
            finally:
                c.TYPESCRIPT = typescript

    def check(self, home):
        # One project, whose graph and errors are known.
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
