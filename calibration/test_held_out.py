"""Tests for held_out.py. No network. `make held-out` must have run: the last class uses the real
project and Vitest, in a copy."""
import copy
import io
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import calibrate as c
import held_out as h


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def git(home, *args):
    done = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"] + list(args), cwd=home, env=c.quiet_env(), check=True, stdout=subprocess.PIPE, universal_newlines=True)
    return done.stdout.strip()


class Project(unittest.TestCase):
    """A small project with the same layout, committed and installed."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp, self.home = os.path.realpath(tmp.name), os.path.join(os.path.realpath(tmp.name), "small")
        for name, text in {"pnpm-lock.yaml": "lock\n", ".gitignore": "node_modules/\ndist/\n", "p/src/a.test.ts": "a\n", "p/src/b.test.ts": "b\n", "p/src/b.ts": "b\n", "p/tests/ui.spec.ts": "ui\n"}.items():
            write(os.path.join(self.home, name), text)
        git(self.home, "init", "-q")
        git(self.home, "add", ".")
        git(self.home, "commit", "-qm", "all")
        self.ref = {"name": "small", "version": "v1", "commit": git(self.home, "rev-parse", "HEAD"), "repository": self.home, "package_manager": "pnpm", "directory": "p", "lockfile": "pnpm-lock.yaml",
                    "lockfile_sha256": c.sha256_file(os.path.join(self.home, "pnpm-lock.yaml")), "installed_packages": ["p"],
                    "excluded_tests": {"tests/ui.spec.ts": "browser"}, "eligible_test_files": 2, "selections": [1, 2]}
        write(self.at("node_modules/.pnpm/x@1/node_modules/x/index.js"), "x\n")
        write(self.at("node_modules/.bin/x"), "/some/place\n")
        write(self.at("node_modules/.modules.yaml"), "today\n")
        os.makedirs(self.at("p/node_modules"))
        os.symlink("../../node_modules/.pnpm/x@1/node_modules/x", self.at("p/node_modules/x"))
        self.installed = {h.this_platform(): h.installed_sha256(self.ref, self.home)}

    def at(self, path):
        return os.path.join(self.home, path)

    def check(self):
        return h.check_files(self.ref, self.home, self.installed)

    def refused(self, why):
        with self.assertRaisesRegex(c.Stop, why):
            self.check()


class Files(Project):
    def test_the_untouched_project_is_accepted(self):
        self.assertEqual(self.check(), self.installed[h.this_platform()])

    def test_what_depends_on_the_place_and_time_does_not_count(self):
        write(self.at("node_modules/.bin/x"), "/another/place\n")
        write(self.at("node_modules/.modules.yaml"), "tomorrow\n")
        self.check()

    def test_changed_added_and_removed_project_files(self):
        write(self.at("p/src/b.ts"), "c\n")
        self.refused("changed ones: +M p/src/b.ts")
        git(self.home, "checkout", "-q", ".")
        write(self.at("p/src/c.test.ts"), "c\n")
        self.refused(r"\?\? p/src/c.test.ts")
        os.remove(self.at("p/src/c.test.ts"))
        os.remove(self.at("p/src/a.test.ts"))
        self.refused("D p/src/a.test.ts")

    def test_a_change_that_git_is_told_to_overlook(self):
        path = self.at("p/src/b.ts")
        with open(path, "rb") as f:
            content = f.read()
        mode = os.stat(path).st_mode
        for flag in ("assume-unchanged", "skip-worktree"):
            for change, why in ((lambda path: write(path, "c\n"), "changed ones:  M p/src/b.ts"), (os.remove, "changed ones:  D p/src/b.ts"), (lambda path: os.chmod(path, 0o755), "changed ones:  M p/src/b.ts")):
                with self.subTest(flag=flag, why=why):
                    git(self.home, "update-index", "--" + flag, "p/src/b.ts")
                    try:
                        self.check()
                        change(path)
                        self.assertEqual(git(self.home, "status", "--porcelain"), "")
                        self.refused(why)
                    finally:
                        # Not with `git checkout`: it can miss a change of the same size.
                        with open(path, "wb") as f:
                            f.write(content)
                        os.chmod(path, mode)
                        git(self.home, "update-index", "--no-" + flag, "p/src/b.ts")
                    with open(path, "rb") as f:
                        self.assertEqual(f.read(), content)
                    self.assertEqual(os.stat(path).st_mode, mode)
                    self.assertEqual(git(self.home, "ls-files", "-v", "p/src/b.ts"), "H p/src/b.ts")
        self.check()

    def test_a_change_that_the_repositorys_settings_hide(self):
        write(self.at("p/src/b.ts"), "c\n")
        write(self.at(".git/info/attributes"), "*.ts filter=hide\n")
        git(self.home, "config", "filter.hide.clean", "sed s/c/b/")
        self.assertEqual(git(self.home, "status", "--porcelain"), "")
        self.refused("changed ones:  M p/src/b.ts")

    def test_a_commit_that_was_replaced(self):
        write(self.at("p/src/b.ts"), "c\n")
        git(self.home, "commit", "-qam", "other")
        other = git(self.home, "rev-parse", "HEAD")
        git(self.home, "reset", "-q", "--soft", self.ref["commit"])
        git(self.home, "replace", self.ref["commit"], other)
        self.assertEqual(git(self.home, "status", "--porcelain"), "")
        self.refused("changed ones:  M p/src/b.ts")

    def test_a_directory_that_became_a_link_to_the_same_files(self):
        git(self.home, "update-index", "--skip-worktree", *git(self.home, "ls-files", "p/src").split())
        os.rename(self.at("p/src"), os.path.join(self.tmp, "src"))
        os.symlink(os.path.join(self.tmp, "src"), self.at("p/src"))
        self.refused("D p/src/")

    def test_ignored_files_count_too(self):
        write(self.at("p/src/node_modules/x/index.js"), "another x\n")
        self.refused("!! p/src/node_modules/")
        shutil.rmtree(self.at("p/src/node_modules"))
        write(self.at("p/dist/a.js"), "built\n")
        self.refused("!! p/dist/")

    def test_another_commit(self):
        git(self.home, "commit", "-q", "--allow-empty", "-m", "more")
        self.refused("not at the pinned commit")

    def test_another_lockfile(self):
        self.ref["lockfile_sha256"] = "0" * 64
        self.refused("the lockfile is not the pinned one")

    def test_changed_added_and_removed_packages(self):
        path = self.at("node_modules/.pnpm/x@1/node_modules/x/index.js")
        write(path, "y\n")
        self.refused("the installed packages are not the recorded ones")
        write(path, "x\n")
        self.check()
        write(self.at("node_modules/y/index.js"), "y\n")
        self.refused("the installed packages are not the recorded ones")
        shutil.rmtree(self.at("node_modules/y"))
        os.remove(path)
        self.refused("the installed packages are not the recorded ones")

    def test_a_link_that_leads_elsewhere(self):
        link = self.at("p/node_modules/x")
        os.remove(link)
        os.symlink("../../node_modules/.pnpm", link)
        self.refused("the installed packages are not the recorded ones")
        for target in ("../../..", self.at("node_modules")):
            os.remove(link)
            os.symlink(target, link)
            self.refused("leads out of the project")

    def test_a_platform_without_a_record(self):
        self.installed = {"Plan9 mips": "0" * 64}
        self.refused("no recorded installation")

    def test_not_installed(self):
        shutil.rmtree(self.home)
        self.refused("is not installed")


class Installing(Project):
    def fetch(self, install):
        """Fetches the small project from itself, with a function in place of the package manager."""
        state, command = os.path.join(self.tmp, "state"), c.command
        os.makedirs(state, exist_ok=True)

        def instead(args, cwd, log=None):
            return install(cwd) if args[0] == "manager" else command(args, cwd, log)
        with mock.patch.object(c, "STATE", state), mock.patch.object(c, "require_tools"), mock.patch.object(c, "package_manager", return_value=["manager"]), \
                mock.patch.object(c, "command", instead), mock.patch.object(h, "pins", return_value={"reference": self.ref, "package_managers": {}}), mock.patch("builtins.print"):
            try:
                h.fetch()
            finally:
                self.left = sorted(os.listdir(state))

    def test_another_lockfile_is_never_installed(self):
        self.ref["lockfile_sha256"] = "0" * 64
        with self.assertRaisesRegex(c.Stop, "lockfile"):
            self.fetch(lambda cwd: self.fail("the package manager was started"))

    def test_an_unfinished_installation_is_not_kept(self):
        def broken(cwd):
            write(os.path.join(cwd, "node_modules", "half"), "")
            raise c.Stop("no network")
        with self.assertRaisesRegex(c.Stop, "no network"):
            self.fetch(broken)
        self.assertEqual(self.left, ["cache"])
        self.fetch(lambda cwd: os.mkdir(os.path.join(cwd, "node_modules")))
        self.assertEqual(self.left, ["small"])

    def test_nothing_from_a_package_runs_and_the_lockfile_cannot_change(self):
        arguments = h.install_arguments(h.pins()["reference"])
        for needed in ("--frozen-lockfile", "--ignore-scripts", "--ignore-pnpmfile"):
            self.assertIn(needed, arguments)

    def test_a_changed_package_manager_is_not_started(self):
        pin = {"pnpm": {"version": "0", "any": {"url": "", "sha256": "", "installed_sha256": "", "script": "bin/pnpm.mjs"}}}
        with mock.patch.object(c, "STATE", self.tmp):
            write(os.path.join(self.tmp, "pnpm-0", "bin", "pnpm.mjs"), "1\n")
            pin["pnpm"]["any"]["installed_sha256"] = c.tree_sha256(os.path.join(self.tmp, "pnpm-0"))
            self.assertEqual(c.package_manager("pnpm", pin), [h.NODE, os.path.join(self.tmp, "pnpm-0", "bin", "pnpm.mjs")])
            write(os.path.join(self.tmp, "pnpm-0", "bin", "pnpm.mjs"), "2\n")
            with self.assertRaisesRegex(c.Stop, "It was not started"):
                c.package_manager("pnpm", pin)


class Selecting(unittest.TestCase):
    def setUp(self):
        self.ref, self.want = h.pins()["reference"], h.expected(h.pins()["reference"])
        self.order = [f["path"] for f in self.want["files"]]
        self.tracked = self.order + list(self.ref["excluded_tests"]) + ["src/index.ts", "src/index.bench.ts", "src/__snapshots__/index.test.ts.snap"]

    def test_the_selections_follow_from_the_paths_alone(self):
        chosen = h.selections(self.ref, h.eligible(self.ref, sorted(self.tracked, reverse=True)))
        self.assertEqual({n: len(files) for n, files in chosen.items()}, {5: 5, 15: 15, 44: 44})
        self.assertEqual((chosen[5], chosen[15]), (chosen[44][:5], chosen[44][:15]))
        h.require_selections(self.want, chosen)

    def test_a_record_of_another_commit_is_not_used(self):
        other = dict(self.want, commit="0" * 40)
        with mock.patch.object(c, "load", lambda *parts: other if parts[0] == "expected" else {"reference": self.ref}), mock.patch.object(c, "require_tools"), \
                mock.patch.object(h, "examine", lambda *a: self.fail("the tests were started")), redirect_stderr(io.StringIO()) as said:
            self.assertEqual(h.main(["check"]), 1)
            del other["commit"]
            self.assertEqual(h.main(["check"]), 1)
        self.assertIn("is about commit %s, not the pinned %s" % ("0" * 40, self.ref["commit"]), said.getvalue())

    def test_a_new_record_keeps_other_platforms_only_for_the_same_commit(self):
        here, there = h.this_platform(), "Plan9 mips"
        for commit, kept in ((self.ref["commit"], [here, there]), ("0" * 40, [here])):
            with self.subTest(commit=commit), tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "expected", self.ref["name"] + ".json")
                write(path, json.dumps({"commit": commit, "installed_sha256": {here: "1" * 64, there: "2" * 64}}))
                ref = self.ref
                with mock.patch.object(c, "HERE", tmp), mock.patch.object(h, "pins", return_value={"reference": ref}), mock.patch.object(c, "require_tools"), \
                        mock.patch.object(h, "examine", return_value=("3" * 64, {})), mock.patch("builtins.print"):
                    h.accept()
                    self.assertEqual((sorted(h.expected(ref)["installed_sha256"]), h.expected(ref)["installed_sha256"][here]), (sorted(kept), "3" * 64))

    def test_a_missing_added_or_unexplained_test_file(self):
        for tracked, why in ((self.tracked[1:], "43 eligible"), (self.tracked + ["src/new.test.ts"], "45 eligible"), (self.tracked + ["src/new.spec.ts"], "not the declared ones: src/new.spec.ts"),
                             ([p for p in self.tracked if p != "tests/ui.spec.ts"], "not the declared ones: tests/ui.spec.ts")):
            with self.assertRaisesRegex(c.Stop, why):
                h.eligible(self.ref, tracked)

    def test_another_order_or_size_is_not_the_frozen_selection(self):
        chosen = h.selections(self.ref, self.order)
        swapped = [self.order[1], self.order[0]] + self.order[2:]
        renamed = ["src/other.test.ts"] + self.order[1:]
        for other in (h.selections(self.ref, swapped), h.selections(self.ref, renamed), {**chosen, 5: chosen[5][:4]}, {5: chosen[5]}, {5: chosen[5], 15: chosen[15], 43: chosen[44][:43]}):
            with self.assertRaisesRegex(c.Stop, "frozen"):
                h.require_selections(self.want, other)

    def test_a_changed_record_is_noticed(self):
        want = copy.deepcopy(self.want)
        want["selections"]["15"]["paths_sha256"] = want["selections"]["5"]["paths_sha256"]
        with self.assertRaisesRegex(c.Stop, "15 test files is not the frozen one"):
            h.require_selections(want, h.selections(self.ref, self.order))

    def test_more_than_there_are(self):
        with self.assertRaisesRegex(c.Stop, "too few"):
            h.selections(dict(self.ref, selections=[5, 60]), self.order)

    def test_the_record_adds_up(self):
        by_file = {f["path"]: f for f in self.want["files"]}
        self.assertEqual(self.want["commit"], self.ref["commit"])
        self.assertEqual(self.want["selections"], h.summary(h.selections(self.ref, self.order), by_file))
        self.assertEqual(set(self.want["installed_sha256"]), {"Darwin arm64", "Linux x86_64", "Linux aarch64"})

    def test_calibration_never_measures_it(self):
        self.assertNotIn("tailwind", str(c.load("references.json")))


def test_of(name, state="passed", *errors):
    return {"name": name, "state": state, "errors": list(errors)}


class Outcomes(unittest.TestCase):
    ref = {"name": "small"}

    def report(self):
        return {"reason": "passed", "unhandled_errors": [], "files": [
            {"path": "a", "state": "passed", "errors": [], "tests": [test_of("one"), test_of("one"), test_of("two", "skipped")]}, {"path": "b", "state": "passed", "errors": [], "tests": [test_of("three")]}]}

    def read(self, report, status=0):
        return h.outcomes(self.ref, status, report, ["a", "b"])

    def refused(self, why, change, status=0):
        report = self.report()
        change(report)
        with self.assertRaisesRegex(c.Stop, why):
            self.read(report, status)

    def test_a_clean_run(self):
        found = self.read(self.report())
        self.assertEqual((found["a"]["passed"], found["a"]["not_run"], found["b"]["passed"]), (2, ["two"], 1))

    def test_a_run_that_was_not_clean(self):
        self.refused("exited with 1", lambda r: None, status=1)
        self.refused(r"\(interrupted\)", lambda r: r.update(reason="interrupted"))
        self.refused("not in a test: late", lambda r: r["unhandled_errors"].append("late"))
        self.refused("a: cannot load", lambda r: r["files"][0]["errors"].append("cannot load"))
        self.refused("b: failed", lambda r: r["files"][1].update(state="failed"))
        self.refused("b: three: failed: 1 is not 2", lambda r: r["files"][1].update(tests=[test_of("three", "failed", "1 is not 2")]))
        self.refused("b: three: pending", lambda r: r["files"][1].update(tests=[test_of("three", "pending")]))

    def test_other_files_than_the_selected_ones(self):
        self.refused("other test files ran than the selected ones: b", lambda r: r["files"].pop())
        self.refused("other test files ran than the selected ones: c", lambda r: r["files"].append(dict(r["files"][1], path="c")))
        self.refused("a ran twice", lambda r: r["files"].append(r["files"][0]))

    def test_a_report_with_a_time_in_it_is_refused(self):
        self.refused("other fields than names and outcomes: duration", lambda r: r.update(duration=1))
        self.refused("other fields than names and outcomes: duration", lambda r: r["files"][0].update(duration=1))
        self.refused("other fields than names and outcomes: heap", lambda r: r["files"][0]["tests"][0].update(heap=1))

    def test_every_difference_from_the_record_is_noticed(self):
        clean = self.read(self.report())
        want = h.record({1: ["a"], 2: ["a", "b"]}, clean)
        h.require_outcomes(want, 2, clean)
        h.require_outcomes(want, 1, {"a": clean["a"]})
        for change in (lambda t: t.pop(0), lambda t: t.append(test_of("four")), lambda t: t[0].update(name="uno"), lambda t: t[0].update(state="skipped"), lambda t: t[2].update(state="passed"), lambda t: t[2].update(state="todo")):
            report = self.report()
            change(report["files"][0]["tests"])
            with self.assertRaisesRegex(c.Stop, "did not do what is recorded:\n  a: "):
                h.require_outcomes(want, 2, self.read(report))
        with self.assertRaisesRegex(c.Stop, "did not do what is recorded"):
            h.require_outcomes(want, 2, {"a": clean["a"]})


class Starting(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = os.path.realpath(tmp.name)

    def test_the_network_is_shown_to_be_out_of_reach(self):
        h.require_offline(self.work)

    def test_a_restriction_that_does_nothing_is_noticed(self):
        real = h.start
        with mock.patch.object(h, "start", lambda *args, online: real(*args, online=True)), self.assertRaisesRegex(c.Stop, "without a network"):
            h.require_offline(self.work)

    def test_programs_started_by_a_program_have_no_network_either(self):
        with socket.socket() as server:
            server.bind(("127.0.0.1", 0))
            server.listen()
            script = "require('child_process').fork(process.argv[1], [process.argv[2]])"
            child = os.path.join(self.work, "child.js")
            write(child, h.CONNECT.replace("argv[1]", "argv[2]"))
            args = [h.NODE, "-e", script, child, str(server.getsockname()[1])]
            self.assertEqual([h.start(args, self.work, self.work, online=online) for online in (True, False)], [(0, "connected\n"), (0, "EPERM\n")])

    def test_the_callers_environment_does_not_reach_it(self):
        with mock.patch.dict(os.environ, {"NODE_OPTIONS": "--no-such-option", "VITEST_X": "1"}):
            _, text = h.start(["/usr/bin/env"], self.work, self.work)
        self.assertNotIn("NODE_OPTIONS", text)
        self.assertNotIn("VITEST_X", text)

    def test_a_program_that_hangs_is_stopped_with_its_children(self):
        with mock.patch.object(h, "TIMEOUT_S", 0.5), self.assertRaisesRegex(c.Stop, "did not finish"):
            h.start(["/bin/sh", "-c", "echo $$ > group; sleep 30 & sleep 30"], self.work, self.work)
        with open(os.path.join(self.work, "group")) as f:
            group = int(f.read())
        for _ in range(100):
            if subprocess.run(["pgrep", "-g", str(group)], stdout=subprocess.DEVNULL).returncode == 1:
                return
            subprocess.run(["sleep", "0.05"])
        self.fail("something is still running")

    def test_a_wrong_command_line(self):
        with redirect_stderr(io.StringIO()) as said:
            self.assertEqual((h.main([]), h.main(["measure"])), (2, 2))
        self.assertIn("held_out.py check", said.getvalue())


class RealProject(unittest.TestCase):
    """Whether real failures get through Vitest and the reporter. Only in a copy."""

    @classmethod
    def setUpClass(cls):
        cls.ref = h.pins()["reference"]
        h.check_files(cls.ref, h.place(cls.ref), h.expected(cls.ref)["installed_sha256"])
        cls.tmp = tempfile.TemporaryDirectory(dir=c.STATE)
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.work, cls.home = os.path.join(cls.tmp.name, "work"), os.path.join(cls.tmp.name, "copy")
        os.mkdir(cls.work)
        c.command(["cp", "-cR" if platform.system() == "Darwin" else "-a", h.place(cls.ref), cls.home], cls.tmp.name)
        cls.package = os.path.join(cls.home, cls.ref["directory"])

    def tearDown(self):
        git(self.home, "checkout", "-q", ".")
        git(self.home, "clean", "-qfd")

    def change(self, path, old, new):
        with open(os.path.join(self.package, path), encoding="utf-8") as f:
            text = f.read()
        self.assertIn(old, text)
        write(os.path.join(self.package, path), text.replace(old, new, 1))

    def run_one(self, path):
        return h.run_tests(self.ref, self.home, [path], self.work)

    def test_it_keeps_no_times(self):
        path = "src/utils/escape.test.ts"
        found = self.run_one(path)
        self.assertEqual(dict(found[path], path=path), next(f for f in h.expected(self.ref)["files"] if f["path"] == path))
        with open(os.path.join(self.work, "outcomes.json"), encoding="utf-8") as f:
            self.assertNotRegex(f.read(), "(?i)duration|startTime|heap")
        h.check_files(self.ref, self.home, h.expected(self.ref)["installed_sha256"])

    def test_a_hidden_change_to_the_real_project_is_refused(self):
        path = self.ref["directory"] + "/src/index.ts"
        for flag in ("assume-unchanged", "skip-worktree"):
            with self.subTest(flag=flag):
                git(self.home, "update-index", "--" + flag, path)
                self.change("src/index.ts", "import", "\nimport")
                with self.assertRaisesRegex(c.Stop, "changed ones:  M " + path):
                    h.check_files(self.ref, self.home)
                git(self.home, "update-index", "--no-" + flag, path)
                git(self.home, "checkout", "-q", ".")

    def test_a_defect_in_the_source_is_a_failure(self):
        self.change("src/utils/escape.ts", "export function escape(value: string) {", "export function escape(value: string) {\n  if (value) return 'wrong'")
        with self.assertRaisesRegex(c.Stop, r"exited with 1 \(failed\)(.|\n)*escape.test.ts: .*: failed: "):
            self.run_one("src/utils/escape.test.ts")
        with self.assertRaisesRegex(c.Stop, "changed ones"):
            h.check_files(self.ref, self.home)

    def test_a_file_that_cannot_be_loaded_is_a_failure(self):
        self.change("src/utils/escape.test.ts", "import", "import './missing'\nimport")
        with self.assertRaisesRegex(c.Stop, r"exited with 1 \(failed\)"):
            self.run_one("src/utils/escape.test.ts")

    def test_a_snapshot_is_never_written(self):
        os.remove(os.path.join(self.package, "src/__snapshots__/intellisense.test.ts.snap"))
        with self.assertRaisesRegex(c.Stop, r"exited with 1 \(failed\)"):
            self.run_one("src/intellisense.test.ts")

    def test_an_added_test_file_is_noticed(self):
        order = [f["path"] for f in h.expected(self.ref)["files"]]
        h.require_same_files(self.ref, self.home, order, self.work)
        write(os.path.join(self.package, "src/new.test.ts"), "")
        with self.assertRaisesRegex(c.Stop, "Vitest finds other test files: src/new.test.ts"):
            h.require_same_files(self.ref, self.home, order, self.work)

    def test_a_test_has_no_network(self):
        write(os.path.join(self.package, "src/net.test.ts"), """
import { connect } from 'node:net'
import { expect, test } from 'vitest'
test('refused', async () => {
  let code = await new Promise((done) => connect(9, '127.0.0.1').on('connect', () => done('connected')).on('error', (e: any) => done(e.code)))
  expect(code).toBe('EPERM')
})
""")
        self.assertEqual(self.run_one("src/net.test.ts")["src/net.test.ts"]["passed"], 1)

    def test_a_missing_native_program_is_a_failure(self):
        plain = {"Darwin arm64": "darwin-arm64", "Linux x86_64": "linux-x64-gnu", "Linux aarch64": "linux-arm64-gnu"}[h.this_platform()]
        program = os.path.join(self.home, "node_modules/.pnpm/lightningcss-%s@1.33.0/node_modules/lightningcss-%s/lightningcss.%s.node" % (plain, plain, plain))
        os.rename(program, program + ".away")
        self.addCleanup(os.rename, program + ".away", program)
        with self.assertRaises(c.Stop):
            self.run_one("src/important.test.ts")


if __name__ == "__main__":
    unittest.main()
