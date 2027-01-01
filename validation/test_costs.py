#!/usr/bin/env python3
"""Tests of the parts of costs.py that need neither the pinned tools nor element-web."""
import copy
import ctypes
import errno
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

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

    def test_the_whole_suite_has_to_pass(self):
        def report(**changed):
            return "".join("# %s %d\n" % one for one in dict({"tests": 9, "suites": 2, "pass": 9, "fail": 0, "cancelled": 0, "skipped": 0, "todo": 0}, **changed).items())
        costs.require_all_passed(0, report(), 9)
        wrong = [(1, report()), (0, report(tests=10)), (0, report(tests=8, **{"pass": 8})), (0, "")]
        wrong += [(0, report(**{k: 1})) for k in ("fail", "cancelled", "skipped", "todo")] + [(0, report(**{"pass": 8, k: 1})) for k in ("fail", "skipped")]
        for status, text in wrong:
            with self.subTest(status=status, text=text), self.assertRaisesRegex(v.Stop, "do not all pass"):
                costs.require_all_passed(status, text, 9)

    def expected(self):
        order = [costs.CALLERS.get(n, "test/%d.test.ts" % n) for n in range(1, 401)]
        found = {p: {"loads": n < 296, "functions": ["costOf"] if p in costs.CALLERS.values() else []} for n, p in enumerate(order)}
        return order, dict(found, **{costs.ENTRY_TEST: {"loads": True, "functions": []}})

    def test_only_the_recorded_coverage_is_accepted(self):
        self.assertEqual(sorted(costs.CALLERS), [1, 2, 3, 4, 5, 14])
        costs.require_expected_coverage(*self.expected())

        def swap(order, a, b):
            order[a - 1], order[b - 1] = order[b - 1], order[a - 1]
        entry, first = costs.ENTRY_TEST, costs.CALLERS[1]
        wrong = {
            "a test file is missing": ("every test file", lambda o, f: f.pop("test/20.test.ts")),
            "the entry test is missing": ("every test file", lambda o, f: f.pop(entry)),
            "another test file": ("every test file", lambda o, f: f.update({"test/x.test.ts": {"loads": False, "functions": []}})),
            "one is selected twice": ("every test file", lambda o, f: o.append(o[-1])),
            "the last of them does not load it": ("exactly the first 296", lambda o, f: f["test/296.test.ts"].update(loads=False)),
            "one in between does not load it": ("exactly the first 296", lambda o, f: f["test/100.test.ts"].update(loads=False)),
            "one more loads it": ("exactly the first 296", lambda o, f: f["test/297.test.ts"].update(loads=True)),
            "as many load it, but others": ("exactly the first 296", lambda o, f: swap(o, 296, 297)),
            "one calls nothing": ("not the recorded test files", lambda o, f: f[first].update(functions=[])),
            "one more calls it": ("not the recorded test files", lambda o, f: f["test/20.test.ts"].update(functions=["costOf"])),
            "a caller is at another position": ("not the recorded test files", lambda o, f: swap(o, 14, 15)),
            "two callers changed places": ("not the recorded test files", lambda o, f: swap(o, 1, 2)),
            "the entry test does not load it": ("the entry test", lambda o, f: f[entry].update(loads=False)),
            "the entry test calls it": ("the entry test", lambda o, f: f[entry].update(functions=["costOf"])),
        }
        for what, (message, change) in wrong.items():
            order, found = self.expected()
            change(order, found)
            with self.subTest(what), self.assertRaisesRegex(v.Stop, message):
                costs.require_expected_coverage(order, found)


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


# Committed as part of the copy's costs.py: an experiment that measures nothing. So the real program is
# started, as `make validation-costs` starts it.
START = '\nif __name__ == "__main__":\n'
NOTHING = """

def nothing(work, inputs):
    how, _, path = os.environ.get("TEST_HOW", "").partition(" ")
    inputs.project("generated", "1" * 40)
    if how != "forget":
        inputs.project("element-web", "2" * 40, "3" * 64)
    if how == "append":
        with open(path, "a") as f:
            f.write("more\\n")
    if how == "remove":
        os.remove(path)
    if how == "chmod":
        os.chmod(path, 0o755)
    if how == "load":
        sys.path.insert(0, path)
        import late
    return {"projects": {}}


EXPERIMENTS["graph"] = nothing
v.private_words = set  # CI's user is called "runner", which is no secret.


# For `processes`, which runs as it is, with small programs in the places of the tools.
def a_project(name):
    def make(work, inputs):
        inputs.project(name, "1" * 40)
        return work if name == "generated" else (work, ["b"] * 60, [], {})
    return make


# The real reading, until the first command has noted that it runs and a whole look after that has found
# memory. In the next look nothing can be read. That command runs on until it is ended.
def failing(tree, memory):
    good = []

    def look(self, pid):
        if good:
            self.footprint = self.proportional_set_size = lambda pid: (None, "Operation not permitted")
        elif os.path.getsize(os.path.join(ROOT, "results", "ran")):
            self.ready = True
        return tree(self, pid)

    def read(self, pid):
        found = memory(self, pid)
        if found and getattr(self, "ready", False):
            good.append(found)
        return found
    return look, read


generated_worktree, reference_copy, selection = a_project("generated"), a_project("element-web"), lambda: ["a"] * 400
v.wait_until_quiet = lambda *args: 0
if os.environ.get("TEST_HOW") == "unreadable":
    Processes.tree, Processes.memory = failing(Processes.tree, Processes.memory)
"""
DOCTOR = {"host": {"logical_cpus": 1}, "tools": [{"name": n, "state": "ready"} for n in ("typescript", "node")]}


class Origin(unittest.TestCase):
    """In a small repository with the real programs. Nothing is measured."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.join(os.path.realpath(tmp.name), "redline")
        for path in costs.MEASURING + ("Makefile", "package.blood"):
            os.makedirs(os.path.dirname(self.at(path)), exist_ok=True)
            shutil.copy(os.path.join(costs.c.ROOT, path), self.at(path))
        for path, text in ((".gitignore", "/build/\n/results/\n/.toolchain/\n"), ("src/main.blood", "x\n"), ("scripts/a.sh", "x\n"), ("build/redline", "#!/bin/sh\necho '%s'\n" % json.dumps(DOCTOR))):
            os.makedirs(os.path.dirname(self.at(path)), exist_ok=True)
            self.write(path, text)
        os.chmod(self.at("build/redline"), 0o755)
        with open(self.at("validation/costs.py"), encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(text.count(START), 1)
        self.write("validation/costs.py", text.replace(START, NOTHING + START))
        self.git("init", "-q")
        self.commit()

    def at(self, path):
        return os.path.join(self.root, path)

    def write(self, path, text, mode="w"):
        with open(self.at(path), mode, encoding="utf-8") as f:
            f.write(text)

    def git(self, *args):
        return costs.c.command(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"] + list(args), self.root)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "all")

    def main(self, *how, program="validation/costs.py", **env):
        """Its result, or what it said when it wrote none."""
        path = self.at("results/costs-graph.json")
        if os.path.exists(path):
            os.remove(path)
        done = subprocess.run([sys.executable, "-B", program, "graph"], cwd=self.root, env=dict(os.environ, TEST_HOW=" ".join(how), **env), stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(done.returncode == 0, os.path.exists(path), done.stderr)
        if done.returncode:
            return done.stderr
        with open(path, "rb") as f:
            result = v.parse(f.read())
        self.assertIsNone(costs.origin_problem(result))
        for name, digest in result["measured_by"]["files"].items():
            with open(self.at(name), "rb") as f:
                self.assertEqual(hashlib.sha256(f.read()).hexdigest(), digest)
        return result

    def test_an_unchanged_checkout(self):
        result = self.main()
        self.assertEqual((result["schema"], result["source"]["changed_files"], result["measured_by"]["changed"]), (costs.SCHEMA, False, []))
        self.assertEqual(result["source"]["commit"], self.git("rev-parse", "HEAD").strip())
        self.assertEqual([(p["name"], p["commit"]) for p in result["inputs"]["projects"]], [("generated", "1" * 40), ("element-web", "2" * 40)])

    def test_a_change_to_any_measuring_file_shows(self):
        for name in ("validation/costs.py", "calibration/calibrate.py", "validation/validate.py"):
            self.assertIn(name, costs.MEASURING)
        clean = self.main()["measured_by"]["files"]
        for path in costs.MEASURING:
            for flag in (None, "assume-unchanged", "skip-worktree"):
                with self.subTest(path=path, flag=flag):
                    if flag:
                        self.git("update-index", "--" + flag, path)
                    self.write(path, "\n", "a")
                    result = self.main()
                    self.assertEqual((result["source"]["changed_files"], result["measured_by"]["changed"]), (True, [path]))
                    self.assertEqual([p for p in clean if result["measured_by"]["files"][p] != clean[p]], [path])
                    self.assertIn("**Measured with changes that are not committed: %s.**" % path, costs.to_markdown(result))
                    if flag:
                        self.git("update-index", "--no-" + flag, path)
                    self.git("checkout", "-q", ".")

    def test_a_change_to_redline_itself_shows(self):
        for path in ("src/main.blood", "scripts/a.sh", "Makefile", "package.blood"):
            with self.subTest(path=path):
                self.git("update-index", "--assume-unchanged", path)
                self.write(path, "\n", "a")
                result = self.main()
                self.assertEqual((result["source"]["changed_files"], result["measured_by"]["changed"]), (True, [path]))
                self.git("update-index", "--no-assume-unchanged", path)
                self.git("checkout", "-q", ".")
        self.write("src/more.blood", "x\n")
        self.assertTrue(self.main()["source"]["changed_files"])

    def test_a_measuring_file_that_is_not_in_the_commit_shows(self):
        self.git("rm", "-q", "--cached", "validation/costs.py")
        self.git("commit", "-qm", "without")
        self.assertEqual(self.main()["measured_by"]["changed"], ["validation/costs.py"])

    def test_a_file_that_changes_during_the_experiment_leaves_no_result(self):
        for path in costs.MEASURING + ("src/main.blood",):
            with self.subTest(path=path):
                self.assertIn("changed during the experiment", self.main("append", path))
                self.git("checkout", "-q", ".")

    def test_a_file_that_differed_already_and_changes_again_leaves_no_result(self):
        """Neither the names of changed files nor "has changes" differ then."""
        self.write(".git/info/exclude", "hidden.blood\n")
        for path in costs.MEASURING + ("src/main.blood", "scripts/a.sh", "Makefile", "package.blood", "src/new.blood", "src/hidden.blood", "scripts/new.sh"):
            for how in (None, "append", "remove", "chmod"):
                with self.subTest(path=path, how=how):
                    self.write(path, "\n", "a")
                    if not how:
                        # It may differ, as long as it stays the same.
                        self.assertTrue(self.main()["source"]["changed_files"])
                        continue
                    self.assertIn("changed during the experiment", self.main(how, path))
                    self.git("checkout", "-q", ".")
                    self.git("clean", "-fdxq", "src", "scripts")

    def test_a_file_that_appears_during_the_experiment_leaves_no_result(self):
        self.write("src/first.blood", "x\n")
        self.assertIn("changed during the experiment", self.main("append", "src/second.blood"))

    def test_a_link_among_the_sources_leaves_no_result(self):
        """What it leads to could change without a trace."""
        os.symlink(self.at("build/redline"), self.at("src/link.blood"))
        self.assertIn("include a link: src/link.blood", self.main())

    def stand_in(self, path, source=None):
        """A file that says that it ran, and then does the same as SOURCE."""
        os.makedirs(os.path.dirname(self.at(path)), exist_ok=True)
        text = ""
        if source:
            with open(source, encoding="utf-8") as f:
                text = "__file__ = %r\n" % source + f.read()
        self.write(path, "open(%r, 'w').close()\n" % self.at("ran") + text)

    def test_another_module_or_package_of_the_same_name_is_not_run(self):
        real = {"calibrate": self.at("calibration/calibrate.py"), "validate": self.at("validation/validate.py"), "glob": glob.__file__}
        for path in ("validation/calibrate.py", "validation/calibrate/__init__.py", "calibration/calibrate/__init__.py", "calibration/validate.py", "validation/validate/__init__.py", "calibrate.py", "validate.py",
                     "validation/glob.py", "calibration/glob.py", "glob.py"):
            name = path[:-len(".py")].replace("/__init__", "").split("/")[-1]
            for places in ("", "validation", "calibration", "."):
                with self.subTest(path=path, places=places):
                    self.stand_in(path, real[name])
                    result = self.main(PYTHONPATH=places and self.at(places))
                    self.assertFalse(os.path.exists(self.at("ran")))
                    self.assertEqual((result["source"]["changed_files"], result["measured_by"]["changed"]), (False, []))
                    self.git("clean", "-fdxq", "validation", "calibration", "calibrate.py", "validate.py", "glob.py")

    def test_a_program_that_is_not_recorded_leaves_no_result(self):
        self.stand_in("other/glob.py", glob.__file__)
        self.assertIn("not recorded: other/glob.py", self.main(PYTHONPATH=self.at("other")))
        self.assertTrue(os.path.exists(self.at("ran")))
        self.write("other/late.py", "")
        self.assertIn("not recorded: other/late.py", self.main("load", self.at("other")))
        for path in ("validation/copy.py", "calibration/costs.py"):
            shutil.copy(self.at("validation/costs.py"), self.at(path))
            self.assertIn("not recorded: " + path, self.main(program=path))

    def test_an_experiment_that_does_not_note_what_it_used_leaves_no_result(self):
        self.assertIn("not those that the experiment uses", self.main("forget"))

    def test_an_old_compiled_copy_is_never_run(self):
        """Python trusts such a copy without comparing it to the source."""
        script = "import py_compile, sys; py_compile.compile(sys.argv[1], invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)"
        path = self.at("calibration/calibrate.py")
        with open(path) as f:
            text = f.read()
        self.write("calibration/calibrate.py", "raise SystemExit('an old copy ran')\n")
        subprocess.run([sys.executable, "-c", script, path], check=True, env={k: x for k, x in os.environ.items() if not k.startswith("PYTHON")})
        self.write("calibration/calibrate.py", text)
        done = subprocess.run([sys.executable, "-c", "import calibrate"], cwd=self.at("calibration"), stderr=subprocess.PIPE, universal_newlines=True)
        self.assertIn("an old copy ran", done.stderr)
        self.assertEqual(self.main()["measured_by"]["changed"], [])

    def test_every_program_of_this_repository_that_it_loads_is_recorded(self):
        script = "import sys; sys.path.insert(0, %r); import costs; print('\\n'.join(m.__file__ for m in list(sys.modules.values()) if getattr(m, '__file__', None)))" % costs.HERE
        loaded = subprocess.run([sys.executable, "-B", "-c", script], stdout=subprocess.PIPE, check=True, universal_newlines=True).stdout.split("\n")
        ours = {os.path.relpath(p, costs.c.ROOT) for p in loaded if p.startswith(costs.c.ROOT + os.sep)}
        self.assertEqual(ours, {p for p in costs.MEASURING if p.endswith(".py")})

    def processes(self, how="", earlier=None):
        """Runs `costs.py processes` with programs that note their name and start another one. Nothing
        but EARLIER, a result, is there before."""
        shutil.rmtree(self.at("results"), ignore_errors=True)
        os.makedirs(self.at("results"))
        if earlier:
            self.write("results/costs-processes.json", earlier)
        tools = {"node": costs.NODE, "esbuild": costs.ESBUILD, "tsc": os.path.join(costs.c.TYPESCRIPT, "lib", "tsc")}
        for name, path in tools.items():
            path = os.path.relpath(path, costs.c.ROOT)
            os.makedirs(os.path.dirname(self.at(path)), exist_ok=True)
            # The first command has to be there still when its reading fails, however late that is.
            seconds = "30" if (how, name) == ("unreadable", "tsc") else "0.15"
            self.write(path, "#!/bin/sh\necho %s $# >> '%s'\nsleep %s\n%s\n" % (name, self.at("results/ran"), seconds, "exit 1" if how == "fail " + name else "exit 0"))
            os.chmod(self.at(path), 0o755)
        self.write("results/ran", "")
        done = subprocess.run([sys.executable, "-B", "validation/costs.py", "processes"], cwd=self.root, env=dict(os.environ, TEST_HOW=how), stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=120)
        with open(self.at("results/ran")) as f:
            return done, f.read().splitlines()

    def test_processes_are_sampled_and_written(self):
        done, ran = self.processes()
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        with open(self.at("results/costs-processes.json"), "rb") as f:
            result = v.parse(f.read())
        self.assertIsNone(costs.origin_problem(result))
        found = result["found"]
        self.assertEqual((sorted(found), found["sampled_every_ms"]), (["commands", "memory_is", "sampled_every_ms"], 20))
        self.assertEqual([r["name"] for r in found["commands"]], ["type check"] + ["generated tests, %d files" % n for n in v.SIZES] + ["build"] + ["element-web tests, %d files" % n for n in costs.PARTS])
        # Every command in turn: a warmup, which is not in the result, and the runs.
        self.assertEqual([len(r["runs"]) for r in found["commands"]], [costs.SAMPLED_RUNS] * 10)
        tests, vitest = [len(costs.TEST) - 1 + n for n in v.SIZES], [len(costs.vitest_command([], [], "")) - 1 + n for n in costs.PARTS]
        expected = ["tsc 3"] + ["node %d" % n for n in tests] + ["esbuild %d" % len(costs.BUILD)] + ["node %d" % n for n in vitest]
        self.assertEqual(ran, [line for line in expected for _ in range(1 + costs.SAMPLED_RUNS)])
        for run in (run for r in found["commands"] for run in r["runs"]):
            self.assertEqual(sorted(run), ["highest_memory_bytes", "looks", "mean_processes", "most_processes", "wall_ns"])
            self.assertGreater(run["highest_memory_bytes"], 0)
            self.assertLessEqual(run["most_processes"], 2)

    def test_sampling_that_fails_leaves_no_result_and_no_change_to_an_earlier_one(self):
        for how, why, commands in (("unreadable", "the memory of a running process cannot be read: Operation not permitted", 1), ("fail esbuild", "a sampled command failed", 25)):
            for earlier in (None, "an earlier result\n"):
                with self.subTest(how=how, earlier=earlier):
                    done, ran = self.processes(how, earlier)
                    self.assertEqual((done.returncode, done.stdout, done.stderr), (1, "", "costs: %s\n" % why))
                    self.assertEqual(len(ran), commands)
                    self.assertEqual(sorted(os.listdir(self.at("results"))), (["costs-processes.json"] if earlier else []) + ["ran"])
                    if earlier:
                        with open(self.at("results/costs-processes.json")) as f:
                            self.assertEqual(f.read(), earlier)

    def test_a_result_that_does_not_say_where_it_comes_from(self):
        whole = self.main()
        self.assertIsNone(costs.origin_problem(whole))

        def without(*keys):
            result = copy.deepcopy(whole)
            at = result
            for key in keys[:-1]:
                at = at[key]
            del at[keys[-1]]
            return result
        broken = [without("source"), without("measured_by"), without("inputs"), without("inputs", "selections"), without("inputs", "projects", 0), without("inputs", "projects", 0, "commit"), dict(whole, experiment="tests"),
                  dict(whole, schema=costs.FIRST_SCHEMA), dict(whole, measured_by=dict(whole["measured_by"], changed=["src/main.blood"]))]
        broken += [without("measured_by", "files", path) for path in costs.MEASURING]
        for n, result in enumerate(broken):
            with self.subTest(n):
                self.assertIsNotNone(costs.origin_problem(result))


class Noting(unittest.TestCase):
    def test_a_selection_is_noted_as_it_is_given_to_the_command(self):
        inputs = costs.Inputs()
        self.assertEqual(inputs.files("generated", ["b", "a"]), ["b", "a"])
        inputs.files("generated", ["b", "a"])
        self.assertEqual(inputs.selections, [{"project": "generated", "test_files": 2, "paths_sha256": hashlib.sha256(b"b\na\n").hexdigest()}])
        inputs.files("generated", ["a", "b"])
        inputs.files("element-web", ["b", "a"])
        self.assertEqual(len(inputs.selections), 3)

    def test_the_reference_is_noted_only_after_it_was_checked(self):
        inputs, ref = costs.Inputs(), costs.reference()

        def refuse(ref):
            raise costs.c.Stop("changed")
        with mock.patch.object(costs.c, "check_reference", refuse), self.assertRaises(costs.c.Stop):
            costs.checked_reference(inputs)
        self.assertEqual(inputs.projects, [])
        with mock.patch.object(costs.c, "check_reference", lambda ref: "/somewhere"):
            costs.checked_reference(inputs)
        self.assertEqual(inputs.projects, [{"name": "element-web", "commit": ref["commit"], "lockfile_sha256": ref["lockfile_sha256"]}])


# The results that do not record what measured them. They stay as they are, and none is added.
FIRST = {
    "2026-12-26-mac-m4-bundles.json": "c4f53cf64507f59c8b0e0fabbf2d8fd85c7db38392a06dce34dc448c8100d3c0",
    "2026-12-26-mac-m4-coverage.json": "5d3e3d0f4064cca281c9429e37cf4baedd2635f3806b38982e101eb2d6d531c4",
    "2026-12-26-mac-m4-graph.json": "6ce269a7bb9bef2777c2a16cdbdfaa67243c77de95fa63612b211377e1049acf",
    "2026-12-26-mac-m4-processes.json": "1de12c18af84e75772c98cfea7fe464a8e7643f3f268e5782ada24dc28ee6a12",
    "2026-12-26-mac-m4-tests.json": "c72259ea1215a3591c5f3ad0f1cd483afab201d22cab1f75897c4db87efbcce7",
}


class Published(unittest.TestCase):
    def test_the_first_results_are_unchanged_and_every_later_one_says_where_it_comes_from(self):
        home = os.path.join(costs.HERE, "costs")
        self.assertLessEqual(set(FIRST), set(os.listdir(home)))
        for name in os.listdir(home):
            with open(os.path.join(home, name), "rb") as f:
                data = f.read()
            result = v.parse(data)
            if name in FIRST:
                self.assertEqual((hashlib.sha256(data).hexdigest(), result["schema"]), (FIRST[name], costs.FIRST_SCHEMA))
                self.assertIn("is not recorded, and cannot be found out now", costs.to_markdown(result))
                self.assertIsNotNone(costs.origin_problem(result))
            else:
                self.assertIsNone(costs.origin_problem(result), name)

    def test_the_published_results_can_be_shown_and_hold_no_path(self):
        home = os.path.join(costs.HERE, "costs")
        names = sorted(os.listdir(home))
        self.assertEqual({n.rsplit("-", 1)[1] for n in names}, {"coverage.json", "graph.json", "tests.json", "bundles.json", "processes.json"})
        for name in names:
            with open(os.path.join(home, name), "rb") as f:
                data = f.read()
            result = v.parse(data)
            self.assertIsNone(v.mismatch(result["host"], v.HOST))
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


class OnLinux(unittest.TestCase):
    """The reading of /proc, from files made here, so on every system."""
    PARENT, THREAD, CHILD, GRANDCHILD = 100, 101, 200, 300

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with mock.patch.object(costs.platform, "system", lambda: "Linux"):
            self.processes = costs.Processes()
        self.processes.proc = tmp.name
        # {path below /proc: what happens instead of reading it}
        self.instead = {}
        real = self.processes.read

        def read(*path):
            do = self.instead.get("/".join(map(str, path)))
            return do() if do else real(*path)
        self.processes.read = read
        # The processes that the system still knows, with or without files.
        self.known = set()

        def kill(pid, signal):
            self.assertEqual(signal, 0)
            if pid not in self.known:
                raise ProcessLookupError(errno.ESRCH, "")
            if pid in self.foreign:
                raise PermissionError(errno.EPERM, "")
        self.foreign = set()
        patch = mock.patch.object(costs.os, "kill", kill)
        patch.start()
        self.addCleanup(patch.stop)

    def path(self, *path):
        return os.path.join(self.processes.proc, *map(str, path))

    def write(self, text, *path):
        os.makedirs(os.path.dirname(self.path(*path)), exist_ok=True)
        with open(self.path(*path), "w") as f:
            f.write(text)

    def thread(self, pid, thread, children="", state="S", flags=0x400000):
        self.write(children, pid, "task", thread, "children")
        self.write("%d (a) b (c) %s 1 1 1 0 -1 %d 5 6 7\n" % (thread, state, flags), pid, "task", thread, "stat")

    def process(self, pid, children="", kb=10, **more):
        self.known.add(pid)
        self.thread(pid, pid, children, **more)
        self.write("00400000-7fff0000 ---p 00000000 00:00 0  [rollup]\nRss:  999 kB\nPss:   %d kB\nPss_Anon:  777 kB\n" % kb, pid, "smaps_rollup")

    def family(self):
        self.process(self.PARENT, kb=1)
        self.thread(self.PARENT, self.THREAD, "200 ")
        self.process(self.CHILD, "300 ", kb=2)
        self.process(self.GRANDCHILD, kb=4)

    def gone(self, pid):
        shutil.rmtree(self.path(pid))
        self.known.discard(pid)

    def refused(self, what, call, *args):
        with self.assertRaisesRegex(v.Stop, what):
            call(*args)

    @staticmethod
    def error(number):
        def fail():
            raise OSError(number, os.strerror(number))
        return fail

    def test_a_child_that_another_thread_started_is_found(self):
        self.family()
        self.assertEqual(sorted(self.processes.tree(self.PARENT)), [100, 200, 300])
        self.assertEqual([self.processes.memory(p) for p in (100, 200, 300)], [1024, 2048, 4096])

    def test_a_process_in_several_lists_counts_once(self):
        self.family()
        self.thread(self.PARENT, self.PARENT, "200 300 200 ")
        self.thread(self.GRANDCHILD, self.GRANDCHILD, "200 ")
        self.assertEqual(sorted(self.processes.tree(self.PARENT)), [100, 200, 300])

    def test_an_empty_list_means_no_children(self):
        self.process(self.PARENT)
        self.assertEqual(self.processes.children(self.PARENT), [])

    def test_a_missing_list_is_not_an_empty_one(self):
        for thread in (self.PARENT, self.THREAD):
            self.family()
            os.remove(self.path(self.PARENT, "task", thread, "children"))
            self.refused("the kernel does not offer them", self.processes.tree, self.PARENT)

    def test_an_unreadable_or_malformed_list_is_refused(self):
        self.family()
        for number in (errno.EACCES, errno.EPERM, errno.EIO):
            self.instead["100/task/101/children"] = self.error(number)
            self.refused("cannot be listed: " + os.strerror(number), self.processes.tree, self.PARENT)
        self.instead.clear()
        for text in ("x", "200 x ", "-5 ", "0 ", "200,300", "2\0"):
            with self.subTest(text):
                self.write(text, self.PARENT, "task", self.THREAD, "children")
                self.refused("malformed", self.processes.tree, self.PARENT)
        os.mkdir(self.path(self.CHILD, "task", "x"))
        self.refused("threads is malformed", self.processes.children, self.CHILD)

    def test_the_threads_cannot_be_listed(self):
        self.family()
        with mock.patch.object(costs.os, "listdir", side_effect=PermissionError(errno.EACCES, "Permission denied")):
            self.refused("threads of a process cannot be listed: Permission denied", self.processes.tree, self.PARENT)
        # /proc can hide a process that runs. Then nothing is there, as if it had ended.
        shutil.rmtree(self.path(self.CHILD))
        for self.foreign in (set(), {self.CHILD}):
            self.refused("threads of a running process", self.processes.tree, self.PARENT)
            self.refused("memory of a running process", self.processes.memory, self.CHILD)

    def test_a_process_that_ended_after_it_was_listed(self):
        self.family()
        self.gone(self.CHILD)
        self.assertEqual(self.processes.tree(self.PARENT), [100, 200])
        self.assertIsNone(self.processes.memory(self.CHILD))

    def test_the_children_of_a_thread_that_ends_are_looked_for_again(self):
        """They go to another thread, whose list was read already."""
        for how in ("missing", "empty"):
            with self.subTest(how):
                self.family()

                def end():
                    self.instead.clear()
                    shutil.rmtree(self.path(self.PARENT, "task", self.THREAD))
                    self.thread(self.PARENT, self.PARENT, "200 ")
                    return None if how == "missing" else b""
                self.instead["100/task/101/children"] = end
                self.assertEqual(self.processes.children(self.PARENT), [200])

    def test_threads_that_never_stop_ending(self):
        self.process(self.PARENT)
        lists = iter(range(1000, 9999))
        self.processes.threads = lambda pid: [pid, next(lists)]
        self.refused("its threads kept ending", self.processes.children, self.PARENT)

    def test_a_process_that_ends_while_its_lists_are_read(self):
        self.family()

        def end():
            self.gone(self.PARENT)
        self.instead["100/task/101/children"] = end
        self.assertEqual(self.processes.children(self.PARENT), [])

    def test_a_process_that_is_exiting_or_not_collected_has_no_memory(self):
        for more in ({"state": "Z"}, {"state": "X"}, {"state": "R", "flags": 0x400004}):
            for number in (errno.ESRCH, errno.EACCES):
                with self.subTest(number=number, **more):
                    self.process(self.CHILD, **more)
                    self.instead["200/smaps_rollup"] = self.error(number) if number != errno.ESRCH else lambda: None
                    self.assertIsNone(self.processes.memory(self.CHILD))

    def test_the_memory_of_a_running_process_that_cannot_be_read(self):
        self.process(self.CHILD)
        for number in (errno.EACCES, errno.EPERM, errno.EIO):
            self.instead["200/smaps_rollup"] = self.error(number)
            self.refused("running process cannot be read: " + os.strerror(number), self.processes.memory, self.CHILD)
        # The kernel has no such file, or an empty one.
        for nothing in (None, b""):
            self.instead["200/smaps_rollup"] = lambda: nothing
            self.refused("the kernel offers no figure", self.processes.memory, self.CHILD)
        self.instead.clear()
        self.process(self.CHILD, kb=0)
        self.refused("the system says 0", self.processes.memory, self.CHILD)
        for text in ("Rss: 5 kB\n", "Pss: kB\n", "Pss: x kB\n", "Pss: -5 kB\n", "Pss: 5\n", "Pss: 5 MB\n", "Pss: 5 kB\nPss: 6 kB\n", "Pss_Anon: 5 kB\n"):
            with self.subTest(text):
                self.write(text, self.CHILD, "smaps_rollup")
                self.refused("malformed", self.processes.memory, self.CHILD)

    def test_a_process_whose_main_thread_has_ended_still_runs(self):
        self.process(self.CHILD, state="Z")
        self.thread(self.CHILD, 201)
        os.remove(self.path(self.CHILD, "smaps_rollup"))
        self.refused("running process", self.processes.memory, self.CHILD)
        self.write("Pss: 7 kB\n", self.CHILD, "task", 201, "smaps_rollup")
        self.assertEqual(self.processes.memory(self.CHILD), 7 * 1024)

    def test_a_state_that_cannot_be_read_shows_nothing(self):
        self.process(self.CHILD)
        self.instead["200/smaps_rollup"] = lambda: None
        self.write("200 (a", self.CHILD, "task", self.CHILD, "stat")
        self.refused("state of a process is malformed", self.processes.memory, self.CHILD)
        self.instead["200/task/200/stat"] = self.error(errno.EACCES)
        self.refused("state of a process cannot be read", self.processes.memory, self.CHILD)
        self.instead["200/task/200/stat"] = lambda: None
        self.refused("running process", self.processes.memory, self.CHILD)


class OnMacos(unittest.TestCase):
    """The reading through libproc, with a stand-in for it, so on every system."""

    def setUp(self):
        # {process: its children, or an error}, {process: its memory, or an error}, {process: (status, flags), or an error}
        self.lists, self.memory, self.states = {}, {}, {}
        with mock.patch.object(costs.platform, "system", lambda: "Darwin"), mock.patch.object(costs.ctypes, "CDLL", lambda path, use_errno: self):
            self.processes = costs.Processes()

    def proc_listchildpids(self, pid, buffer, size):
        found = self.lists.get(pid, [])
        if isinstance(found, OSError):
            ctypes.set_errno(found.errno)
            return 0
        found = found[:size // 4]
        buffer[:len(found)] = found
        return len(found)

    def proc_pid_rusage(self, pid, flavor, buffer):
        found = self.memory.get(pid, OSError(errno.ESRCH, ""))
        if isinstance(found, OSError):
            ctypes.set_errno(found.errno)
            return -1
        buffer._obj[9] = found
        return 0

    def proc_pidinfo(self, pid, flavor, zombies, buffer, size):
        self.assertEqual((flavor, zombies, size), (13, 1, 64))
        found = self.states.get(pid, OSError(errno.ESRCH, ""))
        if isinstance(found, OSError):
            ctypes.set_errno(found.errno)
            return 0
        buffer._obj[3], buffer._obj[8] = found
        return size

    def refused(self, what, call, *args):
        with self.assertRaisesRegex(v.Stop, what):
            call(*args)

    def test_a_tree_counts_every_process_once(self):
        self.lists = {1: [2, 3], 2: [4], 3: [4, 2]}
        self.assertEqual(sorted(self.processes.tree(1)), [1, 2, 3, 4])

    def test_a_long_list_is_not_cut_off(self):
        for count in (1023, 1024, 1025, 5000):
            self.lists = {1: list(range(2, 2 + count))}
            self.assertEqual(self.processes.children(1), self.lists[1])

    def test_a_list_that_fails_is_not_an_empty_one(self):
        ctypes.set_errno(errno.EPERM)  # From something earlier, so it says nothing.
        self.assertEqual(self.processes.children(1), [])
        self.lists = {1: [2], 2: OSError(errno.ENOMEM, "")}
        self.refused("cannot be listed: " + os.strerror(errno.ENOMEM), self.processes.tree, 1)
        self.lists = {1: [2, 0]}
        self.refused("malformed", self.processes.tree, 1)

    def test_ended_or_unreadable(self):
        gone, denied, running = OSError(errno.ESRCH, ""), OSError(errno.EPERM, ""), (2, 0)
        self.memory, self.states = {1: 4096}, {1: running}
        self.assertEqual(self.processes.memory(1), 4096)
        # Gone, a zombie, and exiting. macOS gives the last two a memory of 0.
        for memory, state in ((gone, gone), (0, (5, 4)), (0, (2, 4)), (0, gone), (denied, (5, 4))):
            with self.subTest(memory=memory, state=state):
                self.memory, self.states = {1: memory}, {1: state}
                self.assertIsNone(self.processes.memory(1))
        for memory, state, why in ((denied, running, os.strerror(errno.EPERM)), (gone, running, os.strerror(errno.ESRCH)), (0, running, "the system says 0"), (denied, denied, os.strerror(errno.EPERM)), (0, denied, "the system says 0")):
            with self.subTest(memory=memory, state=state):
                self.memory, self.states = {1: memory}, {1: state}
                self.refused("running process cannot be read: " + why, self.processes.memory, 1)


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

    def test_a_process_that_was_not_collected_has_no_memory(self):
        child = subprocess.Popen([sys.executable, "-c", ""])
        self.addCleanup(child.wait)
        self.until(lambda: costs.Processes().ended(child.pid))
        self.assertIsNone(costs.Processes().memory(child.pid))
        self.assertIn(child.pid, costs.Processes().tree(os.getpid()))

    def test_a_child_of_another_thread_is_seen(self):
        started, stop = [], threading.Event()

        def start():
            started.append(subprocess.Popen(["/bin/sleep", "30"]))
            stop.wait(30)
        thread = threading.Thread(target=start)
        thread.start()
        try:
            self.until(lambda: started)
            self.assertIn(started[0].pid, costs.Processes().tree(os.getpid()))
            self.assertGreater(costs.Processes().memory(started[0].pid), 0)
        finally:
            stop.set()
            thread.join()
            for child in started:
                child.kill()
                child.wait()

    def test_processes_that_start_and_end_all_the_time_are_no_failure(self):
        script = "i=0; while [ $i -lt 150 ]; do /bin/sleep 0 & /bin/sleep 0; i=$((i+1)); done; wait"
        with mock.patch.object(costs, "SAMPLE_S", 0):
            self.assertGreater(costs.sampled(["/bin/sh", "-c", script], "/", {})["looks"], 10)

    def test_a_failed_command_gives_nothing(self):
        with self.assertRaisesRegex(v.Stop, "a sampled command failed"):
            costs.sampled(["/bin/sh", "-c", "sleep 0.2; exit 1"], "/", {})

    def test_a_command_that_was_never_seen_gives_nothing(self):
        with mock.patch.object(costs.Processes, "memory", lambda self, pid: None), self.assertRaisesRegex(v.Stop, "ended before it was seen"):
            costs.sampled(["/bin/sleep", "0.1"], "/", {})

    def until(self, true, seconds=10):
        end = time.monotonic() + seconds
        while not true():
            self.assertLess(time.monotonic(), end)
            time.sleep(0.01)

    def test_a_look_that_fails_ends_everything(self):
        """Also after good ones. The command would take 30 s, and so would what it started."""
        real = costs.Processes.memory
        for error, why in ((v.Stop("unreadable"), "^unreadable$"), (ValueError("x"), "^the sampler failed: ValueError$"), (None, None)):
            with self.subTest(why=why), tempfile.TemporaryDirectory() as work:
                note, good, threads, start = os.path.join(work, "pids"), [], threading.active_count(), time.monotonic()

                def memory(processes, pid):
                    if len(good) >= 6 and os.path.exists(note) and error:
                        raise error
                    good.append(real(processes, pid))
                    return good[-1]
                command = ["/bin/sh", "-c", "sleep 30 & echo $$ $! > n; mv n pids; wait"]
                with mock.patch.object(costs.Processes, "memory", memory):
                    if error:
                        with self.assertRaisesRegex(v.Stop, why):
                            costs.sampled(command, work, {})
                        self.assertGreaterEqual(len(good), 6)
                        self.assertGreater(good[0], 0)
                    else:
                        # An interrupt, while the main thread waits for the command.
                        def wait(child, timeout=None, wait=subprocess.Popen.wait):
                            if not os.path.exists(note):
                                self.until(lambda: os.path.exists(note))
                                raise KeyboardInterrupt
                            return wait(child, timeout)
                        with mock.patch.object(subprocess.Popen, "wait", wait), self.assertRaises(KeyboardInterrupt):
                            costs.sampled(command, work, {})
                self.assertLess(time.monotonic() - start, 15)
                self.assertEqual(threading.active_count(), threads)
                with open(note) as f:
                    pids = [int(p) for p in f.read().split()]
                self.assertEqual(len(pids), 2)
                for pid in pids:
                    self.until(lambda: costs.Processes().ended(pid))


if __name__ == "__main__":
    unittest.main()
