#!/usr/bin/env python3
"""Tests of the parts of costs.py that need neither the pinned tools nor element-web."""
import copy
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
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
        for path, text in ((".gitignore", "/build/\n/results/\n"), ("src/main.blood", "x\n"), ("scripts/a.sh", "x\n"), ("build/redline", "#!/bin/sh\necho '%s'\n" % json.dumps(DOCTOR))):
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
