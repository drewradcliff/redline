#!/usr/bin/env python3
"""Tests of validate.py. Most build a set on disk, damage it in one way, and require that way to be
named. The results are a real one from a rehearsal, with other times."""
import copy
import datetime
import hashlib
import itertools
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from fractions import Fraction
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import validate as v

with open(os.path.join(v.HERE, "testdata", "result.json"), "rb") as f:
    REAL = v.parse(f.read())
# The real one is older. What changed since is only what it calls itself, what it says about power on
# Linux, and that it also says how long `test-related` may run.
OLD_RESULT, ONE_LIMIT_RESULT, RESULT = REAL["schema"], "redline.experimental.typescript/1", "redline.experimental.typescript/2"
# For each number of test files: the limits of every command and of `test-related`, in ms.
LIMITS = {1: (120000, 120000), 5: (120000, 120000), 15: (120000, 120000), 60: (120000, 120000), 400: (120000, 1800000)}


def renew(r, files):
    """Makes an older result one of the present form, for a run with this many files."""
    r["schema"] = RESULT
    r["configuration"]["test_related_timeout_ms"] = LIMITS[files][1]


def one_limit(r, schema=ONE_LIMIT_RESULT):
    """The same result as a Redline made it that had one limit for everything."""
    r["schema"] = schema
    del r["configuration"]["test_related_timeout_ms"]


renew(REAL, 1)
with open(os.path.join(v.HERE, "testdata", "linux-power.json"), encoding="utf-8") as f:
    POWER = json.load(f)
PATHS = ["test/a/t-%03d.test.ts" % n for n in range(400)]
FAKE = {n: (n * 10, min(n, 85), hashlib.sha256("".join(p + "\n" for p in PATHS[:n]).encode()).hexdigest()) for n in v.SIZES}
# Two projects that differ in everything, so that no test depends on whether the real two do.
PROJECT = v.Fixture(FAKE, "1" * 40, "2" * 64, "3" * 64, (50, 9))
LIGHT = v.LIGHT._replace(selections={n: (cases + 1, min(n, 80), digest) for n, (cases, _, digest) in FAKE.items()})
BASE = 100_000_000
MAC = {"load_average": 1.0, "power_source": "ac", "power_mode": "normal", "speed_limit_percent": None, "throttle_events": None, "linux_power": None}
UNIQUE = itertools.count(1)
# What a ThinkPad with Ubuntu 24.04 says on mains power.
LINUX = {"driver": "intel_pstate", "governor": "powersave", "energy_preference": "balance_performance", "platform_profile": None, "platform_profile_unreadable": False, "battery": True}


def stamp(second):
    return (datetime.datetime(2026, 1, 1) + datetime.timedelta(seconds=second)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def summarize(r):
    r["summary"] = []
    for name, category in v.STEPS + [("total", None)]:
        s = v.samples_of(r, name)
        r["summary"].append({"step": name, "category": category, "statistics": {"samples": len(s), "median_ns": int(v.median(s)), "min_ns": min(s), "max_ns": max(s), "mad_ns": int(v.mad(s))}})


def about(r, fixture):
    """Makes a result one of `fixture`, with the same times."""
    files = r["tests"]["related"]["files"]
    cases, loading, digest = fixture.selections[files]
    r["fixture"].update(commit=fixture.commit, packages_sha256=fixture.packages)
    r["tests"].update(one_cases=fixture.one_file[0], one_expected_failures=fixture.one_file[1])
    r["tests"]["related"].update(loading_edited_module=loading, cases=cases, sha256=digest)
    r["bundle"]["sha256"] = fixture.bundle


def result(files, warmup, iterations, duration):
    """Every step takes `duration(step, i)` in iteration i. Two short edits differ by a few nanoseconds
    that cancel out, so that no two iterations are alike, as in real runs, and every total is exact."""
    r = copy.deepcopy(REAL)
    r["environment"]["load_average_before"] = 1.0
    r["configuration"].update(iterations=iterations, warmup_iterations=warmup)
    renew(r, files)
    r["tests"]["related"] = {"files": files, "paths": PATHS[:files]}
    about(r, PROJECT)
    r["iterations"] = []
    for i in range(warmup + iterations):
        steps = [{"step": s, "category": c, "duration_ns": duration(s, i)} for s, c in v.STEPS]
        n = next(UNIQUE)
        steps[2]["duration_ns"] += n
        steps[4]["duration_ns"] -= n
        r["iterations"].append({"index": i, "warmup": i < warmup, "status": "completed", "steps": steps, "total_ns": sum(s["duration_ns"] for s in steps), "failure": None})
    summarize(r)
    return r


def lay_out(root, case):
    """Lays out below ROOT what a case of testdata/linux-power.json describes. That file says how."""
    def kept(paths):
        return {k: x for k, x in paths.items() if not any((k + "/").startswith(w + "/") for w in case.get("without", []))}
    links, files = dict(kept(POWER["links"]), **case.get("links", {})), dict(kept(POWER["files"]), **case.get("files", {}))
    for path in case.get("empty", []) + case.get("unreadable", []):
        files.pop(path, None)
        os.makedirs(os.path.join(root, path))
    for path in list(files) + list(links):
        at = os.path.join(root, path)
        os.makedirs(os.path.dirname(at), exist_ok=True)
        if path in links:
            os.symlink(links[path], at)
        else:
            with open(at, "w", encoding="utf-8", newline="") as f:
                f.write(files[path] + "\n")


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        names = {"selections": "SELECTIONS", "commit": "COMMIT", "packages": "PACKAGES", "bundle": "BUNDLE", "one_file": "ONE_FILE"}
        for patch in (mock.patch.multiple(v, LIGHT=LIGHT, **{names[k]: x for k, x in PROJECT._asdict().items()}), mock.patch.object(v, "LOCAL", os.path.join(self.tmp.name, "local")), mock.patch.object(v, "PUBLISHED", os.path.join(self.tmp.name, "published"))):
            patch.start()
            self.addCleanup(patch.stop)

    def build(self, kind="repeat", files=15, duration=lambda run, step, i: BASE + i, label="mac-a", number=1, attempts=None):
        """A complete acceptance set. `duration` also gets the planned run."""
        settings = v.MIX if kind == "mix" else v.REPEAT
        plan = v.mix_plan(5) if kind == "mix" else v.repeat_plan(files, 5)
        name = "2026-01-01-%s-%s-%d" % (label, kind, number)
        home = os.path.join(self.tmp.name, name)
        os.mkdir(home)
        clock = next(UNIQUE) / 1e6
        manifest = {"schema": v.SCHEMA, "set": name, "kind": kind, "purpose": "acceptance", "created_at": "2026-01-01T00:00:00Z", "earlier_sets": ["2026-01-01-%s-%s-%d" % (label, kind, n) for n in range(1, number)],
                    "protocol": {"warmup": settings["warmup"], "iterations": settings["iterations"], "quiet_below_load": 2.5, "quiet_wait_s": 600},
                    "source": {"commit": "a" * 40, "source_tree": "b" * 40, "changed_files": False, "compiler": "blood 0.0.22", "binary_sha256": "c" * 64},
                    "machine": {"label": label, "host": copy.deepcopy(REAL["environment"]["host"]), "model": "Mac16,10" if label == "mac-a" else label, "virtual": False, "container": False, "shared_ci": False, "mains_stated_by_operator": False, "note": None},
                    "plan": plan, "attempts": [], "state": "complete", "void_reason": None}
        for p in plan[:attempts]:
            r = result(p["test_files"], settings["warmup"], settings["iterations"], lambda s, i: duration(p, s, i))
            wall = r["setup"]["fixture_ns"] + sum(i["total_ns"] for i in r["iterations"]) + 10**9
            start = clock + 30.1
            clock = start + wall / 1e9
            r["started_at"] = stamp(start + 0.1)
            manifest["attempts"].append(dict(p, state="completed", file="attempt-%02d.json" % p["number"], sha256="", exit_status=0, waited_s=30.0, started_at=stamp(start), ended_at=stamp(clock),
                                             wall_ns=wall, cpu_ns=2 * wall, other_cpu_percent=1.5, before=dict(MAC), after=dict(MAC)))
            self.put(home, manifest, p["number"], json.dumps(r).encode())
        self.manifest(home, manifest)
        return home, manifest

    def put(self, home, manifest, number, data):
        a = manifest["attempts"][number - 1]
        with open(os.path.join(home, a["file"]), "wb") as f:
            f.write(data)
        a["sha256"] = hashlib.sha256(data).hexdigest()

    def manifest(self, home, manifest):
        with open(os.path.join(home, "manifest.json"), "w") as f:
            json.dump(manifest, f)

    def change(self, home, manifest, number, edit):
        with open(os.path.join(home, manifest["attempts"][number - 1]["file"]), "rb") as f:
            r = json.loads(f.read())
        edit(r)
        self.put(home, manifest, number, json.dumps(r).encode())
        self.manifest(home, manifest)

    def rehearsal(self, home, m):
        """The same set as a rehearsal, sound in itself."""
        m["purpose"], m["earlier_sets"] = "rehearsal", []
        m["set"] = m["set"].rsplit("-", 1)[0] + "-rehearsal"
        self.manifest(home, m)
        target = os.path.join(self.tmp.name, m["set"])
        os.rename(home, target)
        self.assertEqual(v.read_set(target)[2], [])
        return target

    def older(self, home, m, schema=v.GOVERNOR_SCHEMA, governor="powersave"):
        """The same set as an older tool and an older Redline made it."""
        m["schema"] = schema
        for a in m["attempts"]:
            for state in (a["before"], a["after"]):
                if state["linux_power"]:
                    del state["linux_power"]["platform_profile_unreadable"]
                if schema == v.FIRST_SCHEMA:
                    del state["linux_power"]
        host = m["machine"]["host"]
        if host["os"] == "linux":
            host.update(power_source=None, power_mode=governor)
        for a in m["attempts"]:
            self.change(home, m, a["number"], lambda r: (one_limit(r, OLD_RESULT), r["environment"].update(host=dict(host)), about(r, LIGHT)))

    def light(self, home, m):
        """The same set as the tool made it that still had the first project."""
        m["schema"] = v.LIGHT_SCHEMA
        for a in m["attempts"]:
            self.change(home, m, a["number"], lambda r: (one_limit(r), about(r, LIGHT)))

    def one_limit(self, home, m):
        """The same set as the tool made it that had the present project, and one limit for everything."""
        m["schema"] = v.ONE_LIMIT_SCHEMA
        for a in m["attempts"]:
            self.change(home, m, a["number"], one_limit)

    def ages(self):
        """For every schema: what makes a present set one of it."""
        return [(schema, lambda home, m, schema=schema: self.older(home, m, schema)) for schema in v.OLD_SCHEMAS] + [(v.LIGHT_SCHEMA, self.light), (v.ONE_LIMIT_SCHEMA, self.one_limit), (v.SCHEMA, lambda home, m: None)]

    def assertProblem(self, home, pattern):
        problems = v.read_set(home)[2]
        self.assertTrue(any(re.search(pattern, p) for p in problems), "%s not in %s" % (pattern, problems))
        with self.assertRaises(v.Stop):
            v.analyse(home)


class Protocol(unittest.TestCase):
    def test_the_document_declares_the_numbers_in_the_code(self):
        with open(os.path.join(v.ROOT, "docs", "validation.md"), encoding="utf-8") as f:
            text = f.read()
        order = "\n".join("| %d | %s |" % (r + 1, " | ".join(str(p["test_files"]) for p in v.mix_plan(5) if p["round"] == r + 1)) for r in range(5))
        for part in ["%(rounds)d rounds" % v.MIX, "%(warmup)d warmups and %(iterations)d measured iterations" % v.MIX, "%(runs)d runs" % v.REPEAT, "%(warmup)d warmups and %(iterations)d measured iterations" % v.REPEAT,
                     "at most 5%", "100 ms", "60%", "10%", "10 minutes", "a quarter of the logical CPUs", order]:
            self.assertIn(part, text)
        self.assertEqual((v.SPREAD_LIMIT, v.JUDGED_FROM_NS, v.SHARE_LIMIT, v.SENSITIVITY_LIMIT, v.QUIET_WAIT_S), (Fraction(1, 20), 10**8, Fraction(3, 5), Fraction(1, 10), 600))
        self.assertEqual((v.MIX, v.REPEAT), ({"rounds": 5, "warmup": 2, "iterations": 6}, {"runs": 5, "warmup": 3, "iterations": 20}))

    def test_every_size_is_once_in_every_round_and_position(self):
        plan = v.mix_plan(5)
        self.assertEqual([p["number"] for p in plan], list(range(1, 26)))
        rounds = [[p["test_files"] for p in plan if p["round"] == r] for r in range(1, 6)]
        for line in rounds + [list(c) for c in zip(*rounds)]:
            self.assertEqual(sorted(line), sorted(v.SIZES))

    def test_the_expected_workload_is_the_one_in_the_source(self):
        def source(name, pattern):
            with open(os.path.join(v.ROOT, "src", name), encoding="utf-8") as f:
                return re.search(pattern, f.read()).group(1)
        self.assertEqual(source("project/project.blood", r' COMMIT: str = "(.*)"'), v.COMMIT)
        self.assertEqual(source("project/project.blood", r'PACKAGES_SHA256: str = "(.*)"'), v.PACKAGES)
        self.assertEqual(source("typescript.blood", r'BUNDLE_SHA256: str = "(.*)"'), v.BUNDLE)
        self.assertEqual([int(n) for n in source("typescript.blood", r"SELECTIONS: \[u64; 5\] = \[(.*)\]").split(", ")], list(v.SIZES))
        default, chosen, limit = (int(source(name, pattern).replace("_", "")) for name, pattern in (("exec.blood", r"DEFAULT_TIMEOUT_NS: u64 = ([0-9_]+)"), ("typescript.blood", r"LONG_SELECTION: u64 = ([0-9_]+)"), ("typescript.blood", r"LONG_TIMEOUT_NS: u64 = ([0-9_]+)")))
        self.assertEqual((v.TIMEOUT_MS * 10**6, {n: ms * 10**6 for n, ms in v.RELATED_TIMEOUT_MS.items()}), (default, {n: limit if n == chosen else default for n in v.SIZES}))
        self.assertEqual({n: (v.TIMEOUT_MS, ms) for n, ms in v.RELATED_TIMEOUT_MS.items()}, LIMITS)
        # The real result is one of the first project, which no longer has to be the one in the source.
        self.assertEqual(REAL["tests"]["related"]["sha256"], v.LIGHT.selections[1][2])
        self.assertEqual(v.result_problems(REAL, 1, v.REHEARSAL, v.LIGHT), [])

    def test_the_first_project_is_the_one_of_the_published_sets(self):
        """Their files are pinned by digest, so this holds the record to what was measured."""
        seen = {}
        for name in PUBLISHED:
            manifest, results, problems = v.read_set(os.path.join(v.PUBLISHED, name))
            self.assertEqual((manifest["schema"] in v.LIGHT_SCHEMAS, problems), (True, []))
            for r in results.values():
                related = r["tests"]["related"]
                seen[related["files"]] = (related["cases"], related["loading_edited_module"], related["sha256"])
                self.assertEqual((r["fixture"]["commit"], r["fixture"]["packages_sha256"], r["bundle"]["sha256"], (r["tests"]["one_cases"], r["tests"]["one_expected_failures"])), v.LIGHT[1:])
        self.assertEqual(seen, v.LIGHT.selections)
        with open(os.path.join(v.HERE, "costs", "2026-12-26-mac-m4-coverage.json"), encoding="utf-8") as f:
            rows = json.load(f)["found"]["selections"]
        self.assertEqual({r["test_files"]: (r["cases"], r["load_edited_module"]) for r in rows}, {n: row[:2] for n, row in v.LIGHT.selections.items()})


class Statistics(unittest.TestCase):
    def test_medians_centers_and_spreads(self):
        self.assertEqual(v.median([3, 1, 2]), 2)
        self.assertEqual(v.median([1, 2, 3, 4]), Fraction(5, 2))
        self.assertEqual(v.mad([1, 1, 2, 2, 4, 6, 9]), 1)
        self.assertEqual(v.center_and_spread([100, 104, 101, 102, 103]), (102, Fraction(4, 102)))
        self.assertEqual(v.center_and_spread([7]), (7, None))


class Repeat(Case):
    def test_a_set_at_the_limit_passes_and_one_above_it_fails(self):
        # Run medians 100, 100, 100, 100 and 105 ms: a spread of exactly 5%.
        for extra, passes in ((5_000_000, True), (5_000_001, False)):
            home, _ = self.build(duration=lambda p, s, i: BASE + (extra if p["number"] == 5 else 0), number=1 + passes)
            a = v.analyse(home)
            self.assertIs(a["repeatable"], passes)
            self.assertIn("PASS" if passes else "FAIL", v.set_markdown(a))

    def test_one_judged_step_is_enough_to_fail_and_a_short_one_is_not(self):
        for base, passes in ((BASE, False), (BASE - 1, True)):
            home, _ = self.build(duration=lambda p, s, i: (base + (base // 5 if p["number"] == 1 else 0)) if s == "build" else 10 * BASE, number=1 + passes)
            a = v.analyse(home)
            build = next(m for m in a["selections"][0]["measures"] if m["measure"] == "build")
            self.assertEqual((a["repeatable"], build["within_limit"], build["judged"]), (passes, False, not passes))
            self.assertEqual("unsuitable for comparing machines" in v.set_markdown(a), passes)

    def test_warmups_do_not_count(self):
        home, _ = self.build(duration=lambda p, s, i: BASE * 50 if i < 3 else BASE)
        self.assertEqual(v.analyse(home)["selections"][0]["measures"][0]["center_ns"], BASE)

    def test_a_void_set_is_kept_but_never_passes(self):
        home, m = self.build(attempts=3)
        self.change(home, m, 3, lambda r: r.update(status="interrupted"))
        m["attempts"][2].update(state="interrupted", exit_status=130)
        m.update(state="void", void_reason="run 3 was interrupted")
        self.manifest(home, m)
        self.assertEqual(v.read_set(home)[2], [])
        a = v.analyse(home)
        self.assertIsNone(a["repeatable"])
        self.assertEqual((a["attempts"], a["selections"][0]["runs"]), (3, 2))
        self.assertIn("VOID", v.set_markdown(a))

    def test_an_empty_result_of_a_failed_run_is_kept(self):
        home, m = self.build(attempts=2)
        self.put(home, m, 2, b"")
        m["attempts"][1].update(state="failed", exit_status=1)
        m.update(state="void", void_reason="run 2 failed")
        self.manifest(home, m)
        self.assertEqual(v.read_set(home)[2], [])

    def test_a_set_cut_off_by_a_crash_is_incomplete_and_has_no_verdict(self):
        home, m = self.build(attempts=2)
        m.update(state="in_progress")
        self.manifest(home, m)
        open(os.path.join(home, "attempt-03.json"), "w").close()
        self.assertEqual(v.read_set(home)[2], [])
        self.assertIsNone(v.analyse(home)["repeatable"])
        with open(os.path.join(home, "attempt-03.json"), "w") as f:
            f.write("{}")
        self.assertProblem(home, "exactly the listed files")


class Damage(Case):
    def test_incomplete_sets_cannot_be_called_complete(self):
        home, _ = self.build(attempts=4)
        self.assertProblem(home, "state does not follow")

    def test_files_that_are_changed_missing_extra_or_repeated(self):
        def rewrite(home, m):
            with open(os.path.join(home, "attempt-02.json"), "a") as f:
                f.write(" ")

        def repeat(home, m):
            with open(os.path.join(home, "attempt-01.json"), "rb") as f:
                self.put(home, m, 2, f.read())
            self.manifest(home, m)
        cases = [(rewrite, "attempt 2: its file has changed"), (lambda h, m: os.remove(os.path.join(h, "attempt-02.json")), "exactly the listed files"),
                 (lambda h, m: open(os.path.join(h, "notes.txt"), "w").close(), "exactly the listed files"), (repeat, "two attempts have the same result")]
        for n, (damage, pattern) in enumerate(cases):
            home, m = self.build(number=n + 1)
            damage(home, m)
            self.assertProblem(home, pattern)

    def test_the_same_run_saved_twice_with_other_spacing(self):
        home, m = self.build()
        with open(os.path.join(home, "attempt-01.json"), "rb") as f:
            self.put(home, m, 2, f.read() + b"\n")
        self.manifest(home, m)
        self.assertProblem(home, "same moment")

    def test_a_name_that_does_not_fit_and_an_earlier_set_that_is_hidden(self):
        for n, (edit, pattern) in enumerate([(lambda m: m["machine"].update(label="mac-b"), "name does not follow"), (lambda m: m.update(created_at="2026-01-02T00:00:00Z"), "name does not follow"),
                                             (lambda m: m["earlier_sets"].pop(), "every earlier one"), (lambda m: m["earlier_sets"].append("2026-01-01-mac-a-mix-1"), "every earlier one")]):
            home, m = self.build(number=n + 1)
            edit(m)
            self.manifest(home, m)
            self.assertProblem(home, pattern)

    def test_an_iteration_that_is_there_twice(self):
        home, m = self.build()
        with open(os.path.join(home, "attempt-01.json")) as f:
            copied = json.load(f)["iterations"][7]
        def edit(r):
            r["iterations"][7] = copied
            summarize(r)
        self.change(home, m, 4, edit)
        self.assertProblem(home, "two iterations have exactly the same times")

    def test_malformed_documents(self):
        for n, (data, pattern) in enumerate([(b"{", "not a JSON"), (b"[]", "expected fields"), (b'{"a": 1, "a": 2}', "not a JSON"), (b'{"a": NaN}', "not a JSON"), (b"\xff", "not a JSON")]):
            home, m = self.build(number=n + 1)
            self.put(home, m, 3, data)
            self.manifest(home, m)
            self.assertProblem(home, "attempt 3.*" + pattern)
        with open(os.path.join(home, "manifest.json"), "w") as f:
            f.write("{")
        self.assertProblem(home, "manifest.json cannot be read")

    def test_results_that_are_not_the_expected_run(self):
        def drop_step(r):
            r["iterations"][4]["steps"].pop(3)

        def shorten(r):
            r["iterations"].pop()

        def total(r):
            r["iterations"][5]["total_ns"] += 1

        def forge(r):
            r["summary"][-1]["statistics"]["median_ns"] += 5
        cases = [
            (drop_step, "every step once"), (shorten, "every iteration|not every iteration"), (total, "not the sum"), (forge, "summary does not follow"),
            (lambda r: r["iterations"].reverse(), "not every iteration"), (lambda r: r["iterations"][3].update(warmup=True), "warmups are not"),
            (lambda r: r.update(status="failed"), "did not complete"), (lambda r: r["fixture"].update(commit="0" * 40), "another fixture"),
            (lambda r: r["fixture"].update(packages_sha256="0" * 64), "another fixture"), (lambda r: r["tests"].update(related=REAL["tests"]["related"]), "another selection"),
            (lambda r: r["tests"]["related"]["paths"].reverse(), "recorded digest"), (lambda r: r["bundle"].update(sha256="0" * 64), "another bundle"),
            (lambda r: r["configuration"].update(iterations=21), "another configuration"), (lambda r: r["tools"][0].update(version="7.1.3"), "other tools"),
            (lambda r: r["tools"][0].update(state="modified"), "other tools"), (lambda r: r["parallelism"]["tools"][0].update(requested=2), "parallelism was set"),
            (lambda r: r["workload"].update(version=1), "another workload"), (lambda r: r["environment"]["host"].update(cpu_model="Apple M9"), "different machines"),
        ]
        for n, (edit, pattern) in enumerate(cases):
            home, m = self.build(number=n + 1)
            self.change(home, m, 2, edit)
            self.assertProblem(home, pattern)

    def test_plans_and_orders_that_are_not_the_protocol(self):
        def swap(m):
            m["attempts"][0], m["attempts"][1] = m["attempts"][1], m["attempts"][0]

        def fewer(m):
            m["plan"].pop()
            m["attempts"].pop()
        cases = [(swap, "did not follow the plan"), (fewer, "not the one in the protocol"), (lambda m: m["protocol"].update(iterations=6), "not the one in the protocol"),
                 (lambda m: m["protocol"].update(quiet_wait_s=6000), "not the one in the protocol"), (lambda m: m["attempts"][1].update(started_at="2026-01-01T00:00:01Z"), "one after another"), (lambda m: m["attempts"][1].update(started_at="2026-02-31T00:00:01Z"), "do not fit its duration"),
                 (lambda m: m["attempts"][1].update(state="failed"), "went on after"), (lambda m: m.update(state="void"), "state does not follow"),
                 (lambda m: m["protocol"].update(quiet_below_load=8.0), "not the one in the protocol"), (lambda m: m["machine"]["host"].update(logical_cpus=None), "not the one in the protocol"),
                 (lambda m: m["attempts"][0]["before"].update(load_average=2.5), "busy machine"), (lambda m: m["source"].update(changed_files=True), "source had changes"),
                 (lambda m: m["attempts"][1].update(exit_status=1), "exit status 1")]
        for n, (edit, pattern) in enumerate(cases):
            home, m = self.build(number=n + 1)
            edit(m)
            self.manifest(home, m)
            self.assertProblem(home, pattern)

    def test_only_a_physical_machine_on_mains_power_counts(self):
        cases = [({"virtual": True}, "virtual machine"), ({"virtual": None}, "not known whether"), ({"container": True}, "container"), ({"shared_ci": True}, "CI machine")]
        for n, (edit, pattern) in enumerate(cases):
            home, m = self.build(number=n + 1)
            m["machine"].update(edit)
            self.manifest(home, m)
            self.assertProblem(home, pattern)


class Conditions(Case):
    """Mains power, load and time, from what a set recorded about every run."""
    def linux(self, number=1, **power):
        """A set from a Linux laptop, on mains power unless `power` says otherwise."""
        home, m = self.build(number=number)
        state = dict(MAC, power_source="ac", linux_power=dict(LINUX, **power))
        state["power_mode"] = v.linux_mode(state["linux_power"])
        self.seen(home, m, state)
        return home, m

    def seen(self, home, m, state):
        """Every reading of the set is `state`, and so is what Redline and its doctor say."""
        m["machine"]["host"].update(os="linux", power_source=state["power_source"], power_mode=state["power_mode"])
        for a in m["attempts"]:
            a.update(before=copy.deepcopy(state), after=copy.deepcopy(state))
            self.change(home, m, a["number"], lambda r: r["environment"].update(host=dict(m["machine"]["host"])))

    def test_every_run_needs_mains_power_and_no_low_power_mode(self):
        for n, (when, edit, pattern) in enumerate([
            ("before", {"power_source": "battery"}, "attempt 4: before it ran: it is on battery"), ("after", {"power_source": "battery"}, "attempt 4: after it ran: it is on battery"),
            ("before", {"power_source": None}, "before it ran: its power source is unknown"), ("after", {"power_source": None}, "after it ran: its power source is unknown"),
            ("before", {"power_mode": "low_power"}, "before it ran: it is in low power"), ("after", {"power_mode": "low_power"}, "after it ran: it is in low power"),
            ("before", {"power_mode": None}, "before it ran: whether"), ("after", {"power_mode": None}, "after it ran: whether"),
            ("after", {"linux_power": LINUX}, "on another system"),
        ]):
            home, m = self.build(number=n + 1)
            m["attempts"][3][when].update(edit)
            self.manifest(home, m)
            self.assertProblem(home, pattern)

    def test_only_known_power_modes_are_accepted(self):
        number = itertools.count(1)
        for mode in ("turbo", "Normal", "low power", "0", " ", "", "powersave", "performance", "balanced"):
            for when in ("before", "after"):
                home, m = self.build(number=next(number))
                m["attempts"][3][when]["power_mode"] = mode
                # Redline agrees, in a result with a new hash.
                self.change(home, m, 4, lambda r: r["environment"]["host"].update(power_mode=mode))
                self.assertProblem(home, "attempt 4: %s it ran: its power mode is not a known one" % when)
            home, m = self.build(number=next(number))
            m["machine"]["host"]["power_mode"] = mode
            self.manifest(home, m)
            self.assertProblem(home, "not an acceptable machine: its power mode is not a known one")
        home, m = self.build(number=next(number))
        m["machine"]["host"]["power_mode"] = "high_power"
        for a in m["attempts"]:
            a["before"]["power_mode"] = a["after"]["power_mode"] = "high_power"
            self.change(home, m, a["number"], lambda r: r["environment"]["host"].update(power_mode="high_power"))
        self.assertEqual(v.read_set(home)[2], [])

    def test_the_work_must_fit_between_the_results_start_and_the_attempts_end(self):
        def starting(number, before_end):
            """Attempt 3's result starts so many seconds before the attempt ends."""
            home, m = self.build(number=number)
            end = (v.moment(m["attempts"][2]["ended_at"]) - datetime.datetime(2026, 1, 1)).total_seconds()
            self.change(home, m, 3, lambda r: r.update(started_at=stamp(end - before_end)))
            return home
        with open(os.path.join(self.build(number=1)[0], "attempt-03.json")) as f:
            r = json.load(f)
        work = (r["setup"]["fixture_ns"] + sum(i["total_ns"] for i in r["iterations"])) / 1e9
        warmups = sum(i["total_ns"] for i in r["iterations"] if i["warmup"]) / 1e9
        # The slack must not hide what this is about.
        self.assertGreater(work - warmups, v.CLOCK_SLACK_S)
        self.assertGreater(warmups + r["setup"]["fixture_ns"] / 1e9, 0.5)
        pattern = "attempt 3: the attempt ended before the result's work"
        self.assertProblem(starting(2, 0), pattern)
        self.assertProblem(starting(3, work - v.CLOCK_SLACK_S - 0.01), pattern)
        # Enough time for the measured iterations, but not for the fixture and the warmups as well.
        self.assertProblem(starting(4, work - v.CLOCK_SLACK_S - 0.5), pattern)
        self.assertEqual(v.read_set(starting(5, work - v.CLOCK_SLACK_S + 0.01))[2], [])
        self.assertEqual(v.read_set(starting(6, work))[2], [])

    def test_the_operators_word_replaces_only_an_unknown_source_without_a_battery(self):
        def stated(number, battery, source=None):
            home, m = self.linux(number, battery=battery)
            m["machine"]["mains_stated_by_operator"] = True
            self.seen(home, m, dict(m["attempts"][0]["before"], power_source=source))
            return home
        self.assertEqual(v.read_set(stated(1, False))[2], [])
        self.assertProblem(stated(2, True), "power source is unknown")
        self.assertProblem(stated(3, None), "power source is unknown")
        self.assertProblem(stated(4, False, "battery"), "on battery")
        home, m = self.build(number=5)
        m["machine"]["mains_stated_by_operator"] = True
        m["attempts"][0]["before"]["power_source"] = None
        self.manifest(home, m)
        self.assertProblem(home, "power source is unknown")

    def test_a_linux_laptop_on_mains_power_is_accepted(self):
        home, _ = self.linux()
        self.assertEqual(v.read_set(home)[2], [])
        self.assertTrue(v.analyse(home)["repeatable"])

    def test_linux_must_show_what_its_power_mode_comes_from(self):
        home, m = self.linux(1, energy_preference="power")
        self.assertProblem(home, "low power mode")
        # Called normal all the same.
        for a in m["attempts"]:
            a["before"]["power_mode"] = a["after"]["power_mode"] = "normal"
        self.manifest(home, m)
        self.assertProblem(home, "does not follow from Linux's settings")
        self.assertProblem(self.linux(2, energy_preference=None)[0], "whether it is in a low power mode is unknown")
        home, m = self.linux(3)
        m["attempts"][2]["before"]["linux_power"] = None
        self.manifest(home, m)
        self.assertProblem(home, "does not follow from Linux's settings")
        # The first form of a set had no place for these settings.
        home, m = self.linux(4)
        self.older(home, m, v.FIRST_SCHEMA)
        self.assertProblem(home, "does not follow from Linux's settings")

    def test_a_platform_profile_that_could_not_be_read_is_not_a_missing_one(self):
        self.assertProblem(self.linux(1, platform_profile_unreadable=True)[0], "whether it is in a low power mode is unknown")
        # Called normal all the same, by everyone.
        home, m = self.linux(2)
        for a in m["attempts"]:
            a["after"]["linux_power"]["platform_profile_unreadable"] = True
        self.manifest(home, m)
        self.assertProblem(home, "after it ran: the power mode does not follow from Linux's settings")
        # Unreadable, and named.
        home, m = self.linux(3, platform_profile="balanced", platform_profile_unreadable=True)
        self.assertProblem(home, "name a platform profile that could not be read")
        for n, wrong in enumerate((None, 0, "no")):
            home, m = self.linux(4 + n, platform_profile_unreadable=wrong)
            self.assertProblem(home, "platform_profile_unreadable is not an allowed value")
        home, m = self.linux(7)
        del m["attempts"][0]["before"]["linux_power"]["platform_profile_unreadable"]
        self.manifest(home, m)
        self.assertProblem(home, "expected fields")

    def test_a_driver_without_a_real_name_is_no_evidence(self):
        malformed = ("", " ", "@", "-", "...", "1", "intel_pstate acpi-cpufreq", " acpi-cpufreq", "acpi-cpufreq,", "-intel_pstate", "intel_pstate-", "a" * 33)
        for n, driver in enumerate(malformed):
            with self.subTest(driver):
                # Everything agrees that this is fast, by the rule for ordinary drivers.
                home, m = self.linux(n + 1, driver=driver, governor="performance", energy_preference="power")
                self.assertEqual(m["attempts"][0]["before"]["power_mode"], "high_power")
                self.assertProblem(home, "linux_power.driver is not an allowed value")
                # The second schema allowed it, and what was valid stays so.
                self.older(home, m, governor="performance")
                self.assertEqual(v.read_set(home)[2], [])
        for n, driver in enumerate(("acpi-cpufreq", "cppc_cpufreq", "p4-clockmod", "tegra194", "a" * 32)):
            home, _ = self.linux(50 + n, driver=driver, governor="performance", energy_preference="power")
            self.assertEqual(v.read_set(home)[2], [])

    def test_redline_and_its_doctor_must_agree_with_linuxs_settings(self):
        def edited(number, what, attempts=(), mains=False, **power):
            """A sound set, but for what the doctor or Redline says in those attempts."""
            home, m = self.linux(number, battery=not mains)
            m["machine"]["mains_stated_by_operator"] = mains
            if mains:
                self.seen(home, m, dict(m["attempts"][0]["before"], power_source=None))
            self.assertEqual(v.read_set(home)[2], [])
            if what == "doctor":
                m["machine"]["host"].update(power)
                self.manifest(home, m)
            for n in attempts:
                self.change(home, m, n, lambda r: r["environment"]["host"].update(power))
            return home
        number = itertools.count(1)
        # The governor and no source, as Redline used to say, are not taken for the present facts.
        for power, seen, unfit in (({"power_source": None}, "source", "its power source is unknown"), ({"power_source": "battery"}, "source", "it is on battery"), ({"power_mode": "powersave"}, "mode", "its power mode is not a known one"),
                                   ({"power_mode": None}, "mode", "whether it is in a low power mode is unknown"), ({"power_mode": "low_power"}, "mode", "it is in low power mode"), ({"power_mode": "high_power"}, "mode", None)):
            home = edited(next(number), "doctor", **power)
            self.assertProblem(home, "attempt 1: before it ran: `redline doctor` saw another power %s" % seen)
            self.assertEqual([p for p in v.read_set(home)[2] if p.startswith("not an acceptable")], ["not an acceptable machine: " + unfit] if unfit else [])
            for n in (1, 5):
                self.assertProblem(edited(next(number), "Redline", [n], **power), "attempt %d: Redline saw another power %s" % (n, seen))
        # An unknown source is one that all agree about, and never one that somebody did see.
        self.assertProblem(edited(next(number), "doctor", mains=True, power_source="ac"), "`redline doctor` saw another power source")
        self.assertProblem(edited(next(number), "Redline", [3], mains=True, power_source="ac"), "attempt 3: Redline saw another power source")
        home, m = self.linux(next(number))
        m["machine"]["mains_stated_by_operator"] = True
        self.seen(home, m, dict(m["attempts"][0]["before"]))
        self.assertEqual(v.read_set(home)[2], [])
        m["machine"]["host"]["power_source"] = None
        self.manifest(home, m)
        self.assertProblem(home, "`redline doctor` saw another power source")
        # Two known modes: the machine changed before the first run, or the doctor was wrong.
        home, m = self.linux(next(number))
        for a in m["attempts"][1:]:
            for state in (a["before"], a["after"]):
                state["power_mode"], state["linux_power"]["energy_preference"] = "high_power", "performance"
            self.change(home, m, a["number"], lambda r: r["environment"]["host"].update(power_mode="high_power"))
        self.assertEqual(v.read_set(home)[2], [])

    def test_what_linuxs_settings_mean(self):
        def mode(**settings):
            return v.linux_mode(dict({k: None for k in LINUX}, **settings))
        self.assertEqual(v.linux_mode(LINUX), "normal")
        for settings, expected in [
            ({"driver": "intel_pstate", "governor": "powersave", "energy_preference": "power"}, "low_power"), ({"driver": "intel_pstate", "governor": "powersave", "energy_preference": "balance_power"}, "low_power"),
            ({"driver": "intel_pstate", "governor": "performance", "energy_preference": "performance"}, "high_power"), ({"driver": "intel_pstate", "governor": "powersave"}, None),
            ({"driver": "amd-pstate-epp", "governor": "powersave", "energy_preference": "balance_performance"}, "normal"), ({"driver": "acpi-cpufreq", "governor": "powersave"}, "low_power"),
            ({"driver": "acpi-cpufreq", "governor": "schedutil"}, "normal"), ({"driver": "acpi-cpufreq", "governor": "userspace"}, None), ({"governor": "schedutil"}, None), ({}, None),
            (dict(LINUX, platform_profile="low-power"), "low_power"), (dict(LINUX, platform_profile="custom"), None), (dict(LINUX, platform_profile="balanced"), "normal"),
        ]:
            self.assertEqual(mode(**settings), expected, settings)
        self.assertIsNone(v.linux_mode(None))
        self.assertIsNone(v.linux_mode(dict(LINUX, platform_profile_unreadable=True)))

    def test_reading_linuxs_files(self):
        self.assertGreaterEqual(len(POWER["cases"]), 100)
        for n, case in enumerate(POWER["cases"]):
            with self.subTest(case["name"]):
                root = os.path.join(self.tmp.name, "sys-%d" % n)
                lay_out(root, case)
                source, settings = v.linux_power(root)
                self.assertEqual(settings, dict(POWER["evidence"], **case.get("evidence", {})))
                self.assertEqual((source, v.linux_mode(settings)), (case["source"], case["mode"]))
                self.assertIsNone(v.mismatch(settings, v.LINUX_POWER))

    @unittest.skipIf(os.geteuid() == 0, "root can read everything")
    def test_what_may_not_be_read_is_not_missing(self):
        for n, (path, source, settings) in enumerate([
            ("firmware/acpi/platform_profile", "ac", {"platform_profile": None, "platform_profile_unreadable": True}), ("firmware", "ac", {"platform_profile": None, "platform_profile_unreadable": True}),
            ("devices/acpi/BAT0/type", "ac", {"battery": None}), ("devices/acpi/AC", None, {"battery": True}), ("class/power_supply", None, {"battery": None}),
            ("devices/system/cpu", "ac", {"driver": None, "governor": None, "energy_preference": None}),
        ]):
            root = os.path.join(self.tmp.name, "sys-%d" % n)
            lay_out(root, {"files": {"firmware/acpi/platform_profile": "balanced"}})
            at = os.path.join(root, path)
            os.chmod(at, 0)
            found = v.linux_power(root)
            os.chmod(at, 0o755)
            self.assertEqual(found, (source, dict(dict(LINUX, platform_profile="balanced"), **settings)), path)

    def test_the_load_limit_comes_from_the_machine(self):
        home, m = self.build(number=1)
        # A busy machine, with a limit in the manifest that lets it through.
        m["protocol"]["quiet_below_load"] = 100.0
        for a in m["attempts"]:
            a["before"]["load_average"] = 50.0
        self.manifest(home, m)
        self.assertProblem(home, "not the one in the protocol")
        home, m = self.build(number=2)
        m["attempts"][4]["before"]["load_average"] = 2.499
        self.change(home, m, 5, lambda r: r["environment"].update(load_average_before=2.499))
        self.assertEqual(v.read_set(home)[2], [])
        m["attempts"][4]["before"]["load_average"] = 2.5
        self.manifest(home, m)
        self.assertProblem(home, "attempt 5: it started on a busy machine")
        for n, load in enumerate((9.0, None)):
            home, m = self.build(number=3 + n)
            self.change(home, m, 2, lambda r: r["environment"].update(load_average_before=load))
            self.assertProblem(home, "attempt 2: Redline saw a busy machine, or did not see")

    def test_times_that_do_not_fit_each_other(self):
        def wait(m, waited, gap):
            """Run 2 and all after it start `gap` seconds later."""
            m["attempts"][1]["waited_s"] = waited
            for a in m["attempts"][1:]:
                for k in ("started_at", "ended_at"):
                    a[k] = stamp((v.moment(a[k]) - datetime.datetime(2026, 1, 1)).total_seconds() + gap)
        def results_too(home, m, gap):
            for a in m["attempts"][1:]:
                self.change(home, m, a["number"], lambda r: r.update(started_at=stamp((v.moment(r["started_at"]) - datetime.datetime(2026, 1, 1)).total_seconds() + gap)))
        # The longest wait that the protocol allows, and one that is too long.
        for n, (waited, gap, pattern) in enumerate([(600.0, 570, None), (900.0, 870, "waited longer"), (30.0, 3600, "not the time it waited"), (300.0, 0, "not the time it waited")]):
            home, m = self.build(number=n + 1)
            wait(m, waited, gap)
            results_too(home, m, gap)
            if pattern:
                self.assertProblem(home, pattern)
            else:
                self.assertEqual(v.read_set(home)[2], [])
        for n, (edit, pattern) in enumerate([
            (lambda a: a.update(wall_ns=a["wall_ns"] * 3), "do not fit its duration"), (lambda a: a.update(wall_ns=1, cpu_ns=1), "iterations took longer"),
            (lambda a: a.update(cpu_ns=a["wall_ns"] * 11), "more CPU time"),
        ]):
            home, m = self.build(number=n + 5)
            edit(m["attempts"][2])
            self.manifest(home, m)
            self.assertProblem(home, "attempt 3: .*" + pattern)
        home, m = self.build(number=8)
        self.change(home, m, 1, lambda r: r.update(started_at="2025-06-01T00:00:00.000000000Z"))
        self.assertProblem(home, "not started during the attempt")

    def test_redline_and_the_tool_must_have_seen_the_same_power(self):
        for n, edit in enumerate(({"power_source": "battery"}, {"power_source": None}, {"power_mode": "low_power"}, {"power_mode": None})):
            home, m = self.build(number=n + 1)
            self.change(home, m, 5, lambda r: r["environment"]["host"].update(edit))
            self.assertProblem(home, "attempt 5: Redline saw another power")

    def test_a_void_set_must_say_why_and_a_finished_one_cannot_be_called_void(self):
        home, m = self.build(number=1)
        for reason in ("run 5 failed", "power conditions changed during run 5", "the machine did not become quiet before run 6", "too slow"):
            m.update(state="void", void_reason=reason)
            self.manifest(home, m)
            self.assertProblem(home, "does not follow from its attempts")
        # The last run did break a condition, and is kept.
        m["attempts"][4]["after"]["power_source"] = "battery"
        m["void_reason"] = "power conditions changed during run 5"
        self.manifest(home, m)
        self.assertEqual(v.read_set(home)[2], [])
        self.assertIsNone(v.analyse(home)["repeatable"])
        # Nor does a good result become one of another form by being called that.
        m["attempts"][4]["after"]["power_source"], m["void_reason"] = "ac", v.FORMLESS % 5
        self.manifest(home, m)
        self.assertProblem(home, "does not follow from its attempts")
        m["attempts"][4]["after"]["power_source"], m["void_reason"] = "battery", "power conditions changed during run 5"
        # A condition broken earlier is no reason that ended the set.
        m["attempts"][1]["after"]["power_source"] = "battery"
        self.manifest(home, m)
        self.assertProblem(home, "attempt 2: after it ran: it is on battery")
        home, m = self.build(number=2, attempts=2)
        m.update(state="void", void_reason="the machine did not become quiet before run 3")
        self.manifest(home, m)
        self.assertEqual(v.read_set(home)[2], [])

    def test_the_sets_from_before_are_still_read(self):
        for n, schema in enumerate(v.OLD_SCHEMAS):
            home, m = self.build(number=n + 1)
            self.older(home, m, schema)
            self.assertEqual(v.read_set(home)[2], [])
            self.assertTrue(v.analyse(home)["repeatable"])
        # From Linux, Redline named the governor then, and no source. That is still required, and still not enough.
        home, m = self.linux(3)
        self.older(home, m)
        self.assertEqual(v.read_set(home)[2], [])
        for number, power, what in ((4, {"power_mode": "normal"}, "mode"), (5, {"power_source": "battery"}, "source")):
            home, m = self.linux(number)
            self.older(home, m)
            self.change(home, m, 2, lambda r: r["environment"]["host"].update(power))
            self.assertProblem(home, "attempt 2: Redline saw another power %s" % what)
        home, m = self.linux(6, energy_preference="power")
        self.older(home, m)
        self.assertProblem(home, "low power mode")

    def test_no_set_passes_as_one_of_another_schema(self):
        number = itertools.count(1)
        for make in (lambda n: self.build(number=n), self.linux):
            for schema, age in self.ages():
                ours = {v.SCHEMA: RESULT, v.ONE_LIMIT_SCHEMA: ONE_LIMIT_RESULT, v.LIGHT_SCHEMA: ONE_LIMIT_RESULT}.get(schema, OLD_RESULT)
                # A result that calls itself one of another kind, in all runs or in one.
                for other in {OLD_RESULT, ONE_LIMIT_RESULT, RESULT} - {ours}:
                    for runs in (range(1, 6), (4,)):
                        home, m = make(next(number))
                        age(home, m)
                        for n in runs:
                            self.change(home, m, n, lambda r: r.update(schema=other))
                        self.assertProblem(home, "attempt 4.schema is not an allowed value")
                # The same set under another name.
                for other in v.PAST_SCHEMAS + (v.SCHEMA, "redline.validation/6", "redline.validation/", None, [], 3):
                    home, m = make(next(number))
                    age(home, m)
                    m["schema"] = other
                    self.manifest(home, m)
                    if other != schema:
                        self.assertProblem(home, "not an allowed value|expected fields|another fixture")

    def test_an_old_and_a_new_set_are_not_compared(self):
        a, _ = self.build("mix", label="mac-a")
        for n, age in enumerate((self.older, self.light, self.one_limit)):
            b, m = self.build("mix", label="other-%d" % n)
            age(b, m)
            self.assertEqual(v.read_set(b)[2], [])
            for pair in ((a, b), (b, a)):
                with self.assertRaisesRegex(v.Stop, "do not have the same workload$"):
                    v.compare(*pair)

    def test_each_schema_is_about_one_project_and_refuses_every_part_of_the_other(self):
        number = itertools.count(1)
        for schema, age in self.ages():
            ours, other = (LIGHT, PROJECT) if schema in v.LIGHT_SCHEMAS else (PROJECT, LIGHT)
            home, m = self.build(number=next(number))
            age(home, m)
            self.assertEqual((m["schema"], v.read_set(home)[2]), (schema, []))
            row, = v.analyse(home)["selections"]
            self.assertEqual((row["cases"], row["load_edited_module"]), ours.selections[15][:2])
            for part, said in (("commit", "another fixture"), ("packages", "another fixture"), ("selections", "another selection of test files"), ("bundle", "another bundle"), ("one_file", "other tests for the edited module"), (None, "another fixture")):
                home, m = self.build(number=next(number))
                age(home, m)
                self.change(home, m, 2, lambda r: about(r, ours._replace(**{part: getattr(other, part)}) if part else other))
                self.assertProblem(home, "attempt 2: " + said)
            # Every run is of the other project, so the set agrees with itself.
            home, m = self.build(number=next(number))
            age(home, m)
            for n in range(1, 6):
                self.change(home, m, n, lambda r: about(r, other))
            self.assertProblem(home, "attempt 5: another fixture")

    def test_a_set_does_not_change_its_project_with_its_schema(self):
        for n, (age, other) in enumerate(((self.one_limit, v.LIGHT_SCHEMA), (self.light, v.ONE_LIMIT_SCHEMA))):
            home, m = self.build(number=n + 1)
            age(home, m)
            m["schema"] = other
            self.manifest(home, m)
            self.assertProblem(home, "another fixture")


class Limits(Case):
    """How long Redline lets a command run. In a present set and in one of ONE_LIMIT_SCHEMA, every result has
    to say exactly what its number of files requires, whether the run completed or not. Sets of LIGHT_SCHEMAS
    are read as before that: one whole number, whichever it is."""
    # Whatever is no whole number, or no number at all, and a field that is not there.
    WRONG = (None, True, False, "120000", 120000.0, 1800000.0, -1, [], {}, [120000])

    def ends(self, number, files, state, age=None, edit=None):
        """A set of this schema whose first and last run ended as STATE says."""
        home, m = self.build(files=files, number=number, attempts=None if state == "completed" else 1)
        if age:
            age(home, m)
        if state != "completed":
            self.change(home, m, 1, lambda r: r.update(status=state))
            m["attempts"][0].update(state=state, exit_status=130 if state == "interrupted" else 1)
            m.update(state="void", void_reason="run 1 was interrupted" if state == "interrupted" else "run 1 failed")
            self.manifest(home, m)
        if edit:
            self.change(home, m, 1, lambda r: edit(r["configuration"]))
        return home

    def test_each_number_of_files_has_exactly_its_two_limits(self):
        number = itertools.count(1)
        for files, (every, related) in LIMITS.items():
            other = 120000 if related != 120000 else 1800000
            pairs = [(every, other), (related, every) if related != every else (1800000, every), (1800000, 1800000), (every, related + 1), (every - 1, related), (every, 0), (0, related), (0, 0), (120, related // 1000)]
            for state in ("completed", "failed", "interrupted"):
                with self.subTest(files=files, state=state):
                    self.assertEqual(v.read_set(self.ends(next(number), files, state))[2], [])
                    for pair in pairs:
                        home = self.ends(next(number), files, state, edit=lambda c: c.update(command_timeout_ms=pair[0], test_related_timeout_ms=pair[1]))
                        self.assertProblem(home, "attempt 1: other time limits")

    def test_a_limit_is_a_whole_number_and_is_there(self):
        number = itertools.count(1)
        for files, state in ((60, "completed"), (400, "completed"), (400, "failed"), (400, "interrupted")):
            for field in ("command_timeout_ms", "test_related_timeout_ms"):
                for wrong in self.WRONG:
                    self.assertProblem(self.ends(next(number), files, state, edit=lambda c: c.update({field: wrong})), "attempt 1.configuration.%s is not an allowed value" % field)
                self.assertProblem(self.ends(next(number), files, state, edit=lambda c: c.pop(field)), "attempt 1.configuration does not have exactly the expected fields")
            self.assertProblem(self.ends(next(number), files, state, edit=lambda c: c.update(build_timeout_ms=120000)), "attempt 1.configuration does not have exactly the expected fields")

    def test_sets_from_before_have_one_limit(self):
        number = itertools.count(1)
        for schema, age in self.ages()[:-1]:
            for files, state in ((15, "completed"), (400, "completed"), (400, "failed"), (400, "interrupted")):
                with self.subTest(schema=schema, files=files, state=state):
                    self.assertEqual(v.read_set(self.ends(next(number), files, state, age))[2], [])
                    for other in (1800000, 119999, 0):
                        home = self.ends(next(number), files, state, age)
                        with open(os.path.join(home, "manifest.json")) as f:
                            m = json.load(f)
                        for a in m["attempts"]:
                            self.change(home, m, a["number"], lambda r: r["configuration"].update(command_timeout_ms=other))
                        if schema == v.ONE_LIMIT_SCHEMA:
                            self.assertProblem(home, "attempt 1: other time limits")
                        else:
                            self.assertEqual(v.read_set(home)[2], [])
                    for wrong in self.WRONG:
                        self.assertProblem(self.ends(next(number), files, state, age, lambda c: c.update(command_timeout_ms=wrong)), "command_timeout_ms is not an allowed value")
                    # It does not get a second one by saying so.
                    for related in (120000, 1800000):
                        self.assertProblem(self.ends(next(number), files, state, age, lambda c: c.update(test_related_timeout_ms=related)), "configuration does not have exactly the expected fields")

    def test_sets_of_the_first_project_are_still_compared_by_their_one_limit(self):
        for schema, age in self.ages()[:3]:
            with self.subTest(schema=schema):
                sets = []
                for n, limit in enumerate((120000, 120000, 90000)):
                    home, m = self.build("mix", label="%s-%d" % ("abc"[v.LIGHT_SCHEMAS.index(schema)], n))
                    age(home, m)
                    for p in m["plan"]:
                        self.change(home, m, p["number"], lambda r: r["configuration"].update(command_timeout_ms=limit))
                    self.assertEqual(v.read_set(home)[2], [])
                    sets.append(home)
                self.assertIsNotNone(v.compare(*sets[:2])["variation"])
                with self.assertRaisesRegex(v.Stop, "do not have the same workload$"):
                    v.compare(sets[0], sets[2])
                # Within one set, all runs of one size still need the same limit.
                self.change(home, m, 1, lambda r: r["configuration"].update(command_timeout_ms=90001))
                self.assertProblem(home, "not of one workload")

    def test_a_set_gets_no_other_schema_by_changing_only_names(self):
        """Neither an older set as a present one, nor the other way round, also when its results follow."""
        for n, (age, schema, result) in enumerate(((self.one_limit, v.SCHEMA, RESULT), (None, v.ONE_LIMIT_SCHEMA, ONE_LIMIT_RESULT))):
            home, m = self.build(files=400, number=n + 1)
            if age:
                age(home, m)
            m["schema"] = schema
            for number in range(1, 6):
                self.change(home, m, number, lambda r: r.update(schema=result))
            self.assertProblem(home, "attempt 5.configuration does not have exactly the expected fields")

    def test_sets_with_other_limits_are_never_compared(self):
        a, _ = self.build("mix", label="mac-a")
        same, _ = self.build("mix", label="same")
        self.assertIsNotNone(v.compare(a, same)["variation"])
        older, m = self.build("mix", label="older")
        self.one_limit(older, m)
        self.assertEqual(v.read_set(older)[2], [])
        wrong, m = self.build("mix", label="wrong")
        for p in m["plan"]:
            if p["test_files"] == 400:
                self.change(wrong, m, p["number"], lambda r: r["configuration"].update(test_related_timeout_ms=120000))
        for b, said in ((older, "do not have the same workload$"), (wrong, "cannot be used:\n.*other time limits")):
            for pair in ((a, b), (b, a)):
                with self.assertRaisesRegex(v.Stop, said):
                    v.compare(*pair)
        # The schema of the set and its results alone keep them apart, whatever the sources were.
        ours, theirs = (v.identity(*v.read_set(home)[:2]) for home in (a, older))
        self.assertEqual([k for k in ours if ours[k] != theirs[k]], ["workload"])


class Privacy(Case):
    def test_nothing_but_known_fields_and_plain_text_is_accepted(self):
        cases = [
            lambda r: r.update(hostname="x"), lambda r: r["environment"]["git"].update(program="/home/me/git"), lambda r: r["warnings"].append("see /home/me/x"),
            lambda r: r["warnings"].append("see \\\\server\\me"), lambda r: r["environment"]["host"].update(cpu_model="/Users/me"), lambda r: r["tests"]["related"]["paths"].__setitem__(0, "test/../../me.test.ts"),
            lambda r: r["iterations"][0].update(failure={"step": "build", "category": "build", "reason": "x", "detail": "in /srv/acme"}), lambda r: r["environment"]["storage"].update(free_bytes=-1),
        ]
        for n, edit in enumerate(cases):
            home, m = self.build(number=n + 1)
            self.change(home, m, 1, edit)
            self.assertProblem(home, "attempt 1.*(allowed value|expected fields)")
            self.assertFalse(any("me" in p.split() or "acme" in p for p in v.read_set(home)[2]))

    def test_redlines_own_sentences_are_accepted(self):
        for text in REAL["warnings"] + ["load average was 3.10 before the run", "after iteration 0 failed, cleaning up failed too (nonzero_exit): git worktree prune: code(3)"]:
            self.assertIsNone(v.mismatch(text, v.SENTENCE), text)

    def test_import_refuses_names_and_rehearsals(self):
        home, m = self.build()
        m["machine"]["note"] = "the desk of Zaphod"
        self.manifest(home, m)
        with mock.patch.object(v, "private_words", lambda: {"zaphod"}), self.assertRaisesRegex(v.Stop, "name"):
            v.import_set(home)
        with self.assertRaisesRegex(v.Stop, "it is a rehearsal"):
            v.import_set(self.rehearsal(home, m))

    def test_published_sets_must_include_the_earlier_ones(self):
        first, _ = self.build(number=1)
        second, _ = self.build(number=2)
        with mock.patch.object(v, "private_words", set), mock.patch("builtins.print"):
            v.import_set(second)
            self.assertTrue(v.check_published())
            v.import_set(first)
            self.assertFalse(v.check_published())

    def test_every_published_set_is_sound(self):
        mock.patch.stopall()
        with mock.patch("builtins.print"):
            self.assertFalse(v.check_published())


class Mix(Case):
    def times(self, factor):
        """`factor(files)` scales the related tests, which take 10 ms for each file."""
        return lambda p, s, i: int(p["test_files"] * BASE // 10 * factor(p["test_files"])) if s == "test-related" else BASE

    def test_shares_and_the_sixty_percent_limit(self):
        home, _ = self.build("mix", duration=self.times(lambda n: 1))
        a = v.analyse(home)
        self.assertEqual([(s["test_files"], s["runs"]) for s in a["selections"]], [(n, 5) for n in v.SIZES])
        # The 12 other steps take 1.2 s. With 400 files the tests take 4 s of 5.2 s.
        self.assertEqual([(o["test_files"], o["step"]) for o in a["over_share_limit"]], [(400, "test-related")])
        for s in a["selections"]:
            self.assertAlmostEqual(sum(m["share_of_total"] for m in s["measures"][:-1]), 1, places=4)
        self.assertIn("Over 60%", v.set_markdown(a))

    def test_exactly_sixty_percent_is_not_over(self):
        for number, (extra, over) in enumerate(((0, []), (1, [60]))):
            home, _ = self.build("mix", duration=lambda p, s, i: 1_800_000_000 + extra if s == "test-related" and p["test_files"] == 60 else BASE, number=number + 1)
            self.assertEqual([o["test_files"] for o in v.analyse(home)["over_share_limit"]], over)

    def test_how_the_ratio_between_two_machines_moves(self):
        a, _ = self.build("mix", duration=self.times(lambda n: 1), label="mac-a")
        for label, factor, within, reverses in (("same-ratio", lambda n: 1, True, False), ("slower-tests", lambda n: 2, False, False), ("crossing", lambda n: 0.5 if n == 1 else 2, False, True),
                                                ("close-crossing", lambda n: 0.6 if n == 1 else 1.03, True, True)):
            b, _ = self.build("mix", duration=self.times(factor), label=label)
            there, back = v.compare(a, b), v.compare(b, a)
            self.assertAlmostEqual(there["variation"], back["variation"], places=5)
            for c in (there, back):
                self.assertEqual((c["sensitivity_within_limit"], c["order_reverses"]), (within, reverses))
                text = v.compare_markdown(c)
                self.assertEqual(("within the limit" in text, "ABOVE THE LIMIT" in text, "must not be used to rank" in text), (within, not within, not within))
                # A reversal is reported on its own, and also when the variation is small.
                self.assertEqual(("Reversal: YES" in text, "Reversal: none" in text), (reverses, not reverses))
                # Meeting the limit is never put as permission to rank.
                self.assertEqual("does not show that ranking machines by the total is valid" in text, within)
                self.assertNotRegex(text, r"\b(may|can) be used")
            self.assertFalse([k for k in there if "rank" in k])

    def test_the_sensitivity_limit_is_exact(self):
        def total(ns):
            return lambda p, s, i: (ns if p["test_files"] == 400 else 100 * BASE) if s == "build" else BASE
        a, _ = self.build("mix", duration=total(100 * BASE), label="mac-a")
        # Totals of 11.2 s, and 12.32 s with 400 files: 10% apart.
        for n, (extra, within) in enumerate(((0, True), (100_000, False))):
            b, _ = self.build("mix", duration=total(11_120_000_000 + extra), label="mac-%d" % n)
            self.assertIs(v.compare(a, b)["sensitivity_within_limit"], within)

    def test_what_may_not_be_compared(self):
        a, _ = self.build("mix", label="mac-a")
        def other(edit, label, kind="mix"):
            home, m = self.build(kind, label=label)
            edit(m)
            self.manifest(home, m)
            return home
        void, m = self.build("mix", label="four", attempts=24)
        m.update(state="void", void_reason="interrupted while waiting for run 25")
        self.manifest(void, m)
        cut, m = self.build("mix", label="five", attempts=24)
        m.update(state="in_progress")
        self.manifest(cut, m)
        cases = [(other(lambda m: m["source"].update(source_tree="d" * 40), "one"), "same source$"), (other(lambda m: m["source"].update(compiler="blood 0.0.23"), "two"), "same compiler$"),
                 (other(lambda m: None, "three", "repeat"), "not a complete mix"), (void, "not a complete mix"), (cut, "not a complete mix"), (a, "the same runs"),
                 (self.build("mix", label="mac-a", number=2)[0], "same machine"), (other(lambda m: m["machine"].update(model="Mac16,10"), "six"), "nothing shows")]
        for b, pattern in cases:
            for pair in ((a, b), (b, a)):
                with self.assertRaisesRegex(v.Stop, pattern):
                    v.compare(*pair)

    def test_rehearsals_rank_nothing(self):
        a, b = (self.rehearsal(*self.build("mix", label=label)) for label in ("mac-a", "other"))
        with self.assertRaisesRegex(v.Stop, "is a rehearsal"):
            v.compare(a, b)
        with self.assertRaisesRegex(v.Stop, "is a rehearsal"):
            v.compare(self.build("mix", label="mac-a")[0], b)
        # A rehearsal that is only called something else.
        home, m = self.build("mix", label="third")
        m["protocol"].update(v.MIX, warmup=1, iterations=1, quiet_wait_s=0)
        del m["protocol"]["rounds"]
        self.manifest(home, m)
        self.assertProblem(home, "not the one in the protocol")

    def copy(self, home, label, edit=lambda r: None, extra=b""):
        """The same runs as a set from another machine, which is what a relabelled copy looks like."""
        with open(os.path.join(home, "manifest.json")) as f:
            m = json.load(f)
        name = m["set"].replace(m["machine"]["label"], label)
        target = os.path.join(self.tmp.name, name)
        os.mkdir(target)
        m["machine"].update(label=label, model=label)
        m["set"] = name
        for a in m["attempts"]:
            with open(os.path.join(home, a["file"]), "rb") as f:
                r = json.loads(f.read())
            edit(r)
            self.put(target, m, a["number"], json.dumps(r).encode() + extra)
        self.manifest(target, m)
        self.assertEqual(v.read_set(target)[2], [])
        return target

    def test_a_copy_of_a_set_is_no_second_machine(self):
        a, _ = self.build("mix", label="mac-a")

        def later(r):
            r["started_at"] = r["started_at"].replace("Z", "1Z")

        def one_sample(r):
            later(r)
            r["iterations"][3]["steps"][0]["duration_ns"] += 1
            r["iterations"][3]["total_ns"] += 1
            summarize(r)
        copies = [self.copy(a, "copy"), self.copy(a, "spaced", extra=b"\n"), self.copy(a, "later", later), self.copy(a, "edited", one_sample)]
        for b in copies:
            for pair in ((a, b), (b, a)):
                with self.assertRaisesRegex(v.Stop, "the same runs"):
                    v.compare(*pair)
        # Nor can it be published beside the first.
        with mock.patch.object(v, "private_words", set), mock.patch("builtins.print"):
            self.assertTrue(v.check([a, copies[0]])[0])
            v.import_set(a)
            with self.assertRaisesRegex(v.Stop, "the same runs"):
                v.import_set(copies[3])
            with self.assertRaisesRegex(v.Stop, "there already"):
                v.import_set(a)
            shutil.copytree(copies[2], os.path.join(v.PUBLISHED, os.path.basename(copies[2])))
            self.assertTrue(v.check_published())

    def test_another_workload_tool_or_protocol_is_not_compared(self):
        a, _ = self.build("mix", label="mac-a")
        b, m = self.build("mix", label="other")

        def version(r):
            r["redline_version"] = "9.9.9"
        self.change(b, m, 1, version)
        self.assertProblem(b, "not of one workload")
        for n in range(2, 26):
            self.change(b, m, n, version)
        self.assertEqual(v.read_set(b)[2], [])
        with self.assertRaisesRegex(v.Stop, "do not have the same workload$"):
            v.compare(a, b)
        # Machines with other numbers of CPUs have other load limits, and can be compared.
        c, m = self.build("mix", label="small")
        m["machine"]["host"]["logical_cpus"], m["protocol"]["quiet_below_load"] = 8, 2.0
        for n in range(1, 26):
            self.change(c, m, n, lambda r: r["environment"]["host"].update(logical_cpus=8))
        self.assertIsNotNone(v.compare(a, c)["variation"])


class Running(Case):
    """These run a program in Redline's place."""
    def fake(self, body):
        path = os.path.join(self.tmp.name, "redline")
        with open(path, "w") as f:
            f.write("#!/bin/sh\n" + body)
        os.chmod(path, 0o755)
        patch = mock.patch.object(v, "BINARY", path)
        patch.start()
        self.addCleanup(patch.stop)

    def run_fake(self, body, kind="repeat", files=1, rehearsal=False, load=(0.1, 0, 0), conditions=None, **host):
        """Runs a set whose Redline is `body`, on the usual machine but for HOST."""
        self.fake(body)
        machine = {"label": "mac-a", "host": dict(copy.deepcopy(REAL["environment"]["host"]), **host), "model": None, "virtual": False, "container": False, "shared_ci": False, "mains_stated_by_operator": False, "note": None}
        source = {"commit": "a" * 40, "source_tree": "b" * 40, "changed_files": False, "compiler": "blood 0.0.22", "binary_sha256": "c" * 64}
        with mock.patch.object(v, "machine_facts", lambda *a: machine), mock.patch.object(v, "source_facts", lambda strict: source), mock.patch.object(v, "ROOT", self.tmp.name), \
                mock.patch("os.getloadavg", lambda: load), mock.patch("builtins.print"), \
                mock.patch.object(v, "conditions", conditions or (lambda: dict(MAC, load_average=load[0]))):
            return v.run_set(kind, files, "mac-a", None, False, rehearsal)

    def test_a_failed_run_voids_the_set_and_the_next_set_names_it(self):
        home, m = self.run_fake("echo problem >&2; exit 1\n")
        self.assertEqual((m["state"], m["void_reason"], len(m["attempts"])), ("void", "run 1 failed", 1))
        self.assertEqual(v.read_set(home)[2], [])
        _, again = self.run_fake("exit 1\n")
        self.assertEqual(again["earlier_sets"], [m["set"]])
        self.assertTrue(again["set"].endswith("-2"))

    def test_an_interrupt_reaches_redline_and_voids_the_set(self):
        threading.Timer(0.5, lambda: os.kill(os.getpid(), signal.SIGINT)).start()
        started = time.monotonic()
        home, m = self.run_fake("trap 'exit 130' INT; while :; do sleep 0.05; done\n")
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual((m["state"], m["attempts"][0]["state"], m["attempts"][0]["exit_status"]), ("void", "interrupted", 130))
        self.assertEqual(v.read_set(home)[2], [])

    def test_the_child_gets_only_the_fixed_environment(self):
        with mock.patch.dict(os.environ, {"GIT_DIR": "/x", "NODE_OPTIONS": "--x", "REDLINE_DEV_TEST_FILES": "400"}):
            _, m = self.run_fake("env; exit 1\n", files=5)
        with open(os.path.join(v.LOCAL, m["set"], "attempt-01.json")) as f:
            names = {line.split("=")[0] for line in f if "=" in line}
        self.assertLessEqual(names, {"PATH", "HOME", "LC_ALL", "TMPDIR", "REDLINE_DEV_TEST_FILES", "PWD", "SHLVL", "_", "OLDPWD"})

    def test_a_busy_machine_voids_the_set_after_the_wait(self):
        with mock.patch.object(v, "wait_until_quiet", lambda *a: None):
            _, m = self.run_fake("exit 0\n", load=(9.0, 0, 0))
        self.assertEqual((m["state"], m["attempts"]), ("void", []))

    def test_a_run_that_breaks_a_condition_ends_the_set_which_can_still_be_published(self):
        # Mains power until the first run has ended. The first reading is made before the set starts.
        readings = iter([dict(MAC), dict(MAC), dict(MAC, power_source="battery")])
        home, m = self.run_fake("exit 0\n", conditions=lambda: next(readings))
        self.assertEqual((m["state"], m["void_reason"], len(m["attempts"])), ("void", "power conditions changed during run 1", 1))
        with self.assertRaisesRegex(v.Stop, "on battery"):
            self.run_fake("exit 0\n", conditions=lambda: dict(MAC, power_source="battery"))
        # The clock jumps by an hour during the first run.
        times = iter(["2026-01-01T00:00:00.0Z"] * 2 + ["2026-01-01T01:00:00.0Z"] * 9)
        with mock.patch.object(v, "now", lambda: next(times)):
            home, m = self.run_fake("exit 0\n")
        self.assertEqual((m["state"], m["void_reason"], len(m["attempts"])), ("void", "run 1 did not keep to the conditions", 1))

    def test_the_doctor_must_have_seen_the_power_that_the_tool_sees(self):
        linux = dict(MAC, linux_power=dict(LINUX))
        fast = dict(linux, power_mode="high_power", linux_power=dict(LINUX, energy_preference="performance"))
        for host, why in (({"power_mode": "high_power"}, "saw another power mode"), ({"power_mode": "powersave"}, "saw another power mode"), ({"power_source": None}, "saw another power source"), ({"power_source": "battery"}, "saw another power source")):
            with self.assertRaisesRegex(v.Stop, why):
                self.run_fake("exit 1\n", conditions=lambda: copy.deepcopy(linux), **dict({"os": "linux"}, **host))
        self.assertFalse(os.path.exists(v.LOCAL))
        # The mode changes while the tool waits for the first run. Both are fine, but not that it changed.
        readings = iter([linux, fast, fast])
        home, m = self.run_fake("exit 0\n", conditions=lambda: copy.deepcopy(next(readings)), os="linux")
        self.assertEqual((m["state"], m["void_reason"], len(m["attempts"])), ("void", "run 1 did not keep to the conditions", 1))
        self.assertIn("before it ran: `redline doctor` saw another power mode", v.condition_problems(m, m["attempts"][0], None))

    def test_another_doctor_is_not_asked(self):
        good = {"schema": v.DOCTOR, "host": REAL["environment"]["host"], "tools": []}
        for report, works in ((good, True), (dict(good, schema="redline.doctor/1"), False), ({k: good[k] for k in ("host", "tools")}, False), ([], False)):
            self.fake("echo '%s'\n" % json.dumps(report))
            if works:
                self.assertEqual(v.machine_facts("mac-a", None, False)["host"], good["host"])
            else:
                with self.assertRaisesRegex(v.Stop, "its report is not redline.doctor/2"):
                    v.machine_facts("mac-a", None, False)

    def test_waiting(self):
        clock = [0.0]
        def sleep(s):
            clock[0] += s
        loads = iter([4, 3, 2])
        self.assertEqual(v.wait_until_quiet(2.5, 600, lambda: next(loads), sleep, lambda: clock[0]), 10)
        clock[0] = 0.0
        self.assertIsNone(v.wait_until_quiet(2.5, 600, lambda: 2.5, sleep, lambda: clock[0]))
        self.assertEqual(clock[0], 600)
        # The machine slept through the wait, and is quiet only long after the ten minutes.
        clock[0], loads = 0.0, iter([4, 1])
        self.assertIsNone(v.wait_until_quiet(2.5, 600, lambda: next(loads), lambda s: sleep(4000), lambda: clock[0]))

    def test_other_work_is_what_is_left(self):
        with mock.patch("os.cpu_count", lambda: 10):
            self.assertEqual(v.other_work((0, 0), (500, 1000), 4 * 10**9, 10**9), 10.0)
            self.assertEqual(v.other_work((0, 0), (100, 1000), 4 * 10**9, 10**9), 0.0)
        self.assertIsNone(v.other_work(None, (1, 1), 1, 1))


# --- The real commands, in a small repository of their own ---------------------------------------------
# Committed there as part of its validate.py: a machine that is always idle and on mains power. The
# program itself has no such switch. A script in PLACE named after a moment runs at that moment.
START = '\nif __name__ == "__main__":\n    try:\n'
SIMULATED = """

def moment_of_test(name):
    script = os.path.join(%(place)r, name)
    if os.path.exists(script):
        subprocess.run(["/bin/sh", script], cwd=ROOT, check=True)


def idle(count=[0]):
    count[0] += 1
    moment_of_test("wait-%%d" %% count[0])
    return 0.1, 0, 0


os.getloadavg = idle
# The results that are replayed are published ones, so this program's own project is theirs.
SELECTIONS, COMMIT, PACKAGES, BUNDLE, ONE_FILE = LIGHT
private_words = set  # CI's user is called "runner", which is no secret.
virtual_and_container = lambda: (False, False)


def conditions(count=[0]):
    count[0] += 1
    if count[0] %% 2 == 0:  # The first reading is made before the set, and two more for every run.
        moment_of_test("ready-%%d" %% (count[0] // 2))
    return dict(%(mac)r, **({"power_source": "battery"} if os.path.exists(os.path.join(%(place)r, "battery")) else {}))
"""
# In Redline's place: it gives the next prepared result, as if it had just been measured.
REDLINE = """#!%(python)s -I
import datetime, os, subprocess, sys
place = %(place)r
if sys.argv[1] == "doctor":
    open(os.path.join(place, "doctored"), "w").close()
    sys.stdout.write(open(os.path.join(place, "doctor")).read())
    sys.exit(0)
started = datetime.datetime.now(datetime.timezone.utc).strftime("%%Y-%%m-%%dT%%H:%%M:%%S.%%fZ")
with open(os.path.join(place, "runs"), "a") as f:
    f.write("run\\n")
number = os.path.getsize(os.path.join(place, "runs")) // 4
script = os.path.join(place, "run-%%d" %% number)
status = subprocess.run(["/bin/sh", script], cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))).returncode if os.path.exists(script) else 0
if status == 0:
    sys.stdout.write(open(os.path.join(place, "result-%%d" %% number)).read().replace("STARTED", started))
sys.exit(status)
"""
# In the compiler's place: `blood build MODULE -o PATH`.
BLOOD = """#!/bin/sh
[ "$1" = build ] && cp "%(place)s/redline" "$4" && chmod 755 "$4"
"""
# Changes a source file so that `git status` stays silent.
HIDDEN = "git update-index --assume-unchanged src/main.blood && echo more >>src/main.blood"
# Every published set as it was when this was written: the digest of its files' names and digests.
PUBLISHED = {
    "2026-12-26-mac-m4-mix-1": "c7b43dfc4523317a4403d8b325b3a954e3ae828651cdc7bf427fc614a7a47677",
    "2026-12-26-mac-m4-repeat-1": "eb1e9662794b19e418be7f0b94e983408dce2453ba12a31ea932af2324679494",
    "2026-12-26-mac-m4-repeat-2": "4fa22bd23a9b7bc98db35f18e1856d619e2bbf63d91d23ef77f792ebe15efdf4",
}


def replayed():
    """{number of test files: a published result}, for the real selections."""
    home, out = os.path.join(v.HERE, "results", "2026-12-26-mac-m4-mix-1"), {}
    for p in v.mix_plan(1):
        with open(os.path.join(home, "attempt-%02d.json" % p["number"]), "rb") as f:
            out[p["test_files"]] = v.parse(f.read())
        renew(out[p["test_files"]], p["test_files"])
    return out


class Source(unittest.TestCase):
    """What is on disk must be what the commit holds. Nothing is measured here."""

    @classmethod
    def setUpClass(cls):
        cls.results = replayed()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = os.path.realpath(tmp.name)
        self.fresh()

    def fresh(self, name="redline", state=MAC, **host):
        """A committed checkout with its built program, and a place beside it for everything simulated: a
        machine that is always as STATE says, and which Redline sees as the usual one but for HOST."""
        self.root, self.place = os.path.join(self.home, name), os.path.join(self.home, name + ".place")
        os.mkdir(self.place)
        names = {"place": self.place, "python": sys.executable, "mac": state}
        with open(os.path.join(v.HERE, "validate.py"), encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(text.count(START), 1)
        self.write("validation/validate.py", text.replace(START, SIMULATED % names + START))
        for path in ("Makefile", "package.blood"):
            shutil.copy(os.path.join(v.ROOT, path), self.at(path))
        for path, text in ((".gitignore", "/build/\n/results/\n.DS_Store\n"), ("README.md", "x\n"), ("src/main.blood", "x\n"), ("src/deep/er.blood", "x\n"), ("scripts/a.sh", "x\n")):
            self.write(path, text)
        os.chmod(self.at("scripts/a.sh"), 0o755)
        self.write(os.path.join(self.place, "redline"), REDLINE % names)
        self.write(os.path.join(self.place, "blood"), BLOOD % names)
        os.chmod(os.path.join(self.place, "blood"), 0o755)
        self.host = dict(self.results[1]["environment"]["host"], **host)
        self.write(os.path.join(self.place, "doctor"), json.dumps({"schema": v.DOCTOR, "host": self.host, "tools": [{"name": n, "state": "ready"} for n in v.TOOLS]}))
        self.write("build/redline", REDLINE % names)
        os.chmod(self.at("build/redline"), 0o755)
        self.sh("git init -q && git add -A && git commit -qm all")

    def at(self, path):
        return os.path.join(self.root, path)

    def write(self, path, text, mode="w"):
        os.makedirs(os.path.dirname(self.at(path)), exist_ok=True)
        with open(self.at(path), mode, encoding="utf-8") as f:
            f.write(text)

    def when(self, moment, script):
        self.write(os.path.join(self.place, moment), script + "\n")

    def sh(self, script):
        env = {"PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "HOME": "/nonexistent"}
        env.update({"GIT_%s_%s" % (who, what): "t@example.invalid" for who in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")})
        subprocess.run(["/bin/sh", "-ec", script], cwd=self.root, env=env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def prepare(self, plan, protocol):
        """The results that the stand-in gives, one for every run of the plan. Every step takes about
        10 us, so that they fit in the time that the stand-in really takes."""
        for p in plan:
            r = copy.deepcopy(self.results[p["test_files"]])
            r["started_at"] = "STARTED"
            r["setup"]["fixture_ns"] = 1
            r["environment"]["host"] = self.host
            r["configuration"].update(iterations=protocol["iterations"], warmup_iterations=protocol["warmup"])
            r["environment"]["load_average_before"] = 1.0
            r["iterations"] = []
            for i in range(protocol["warmup"] + protocol["iterations"]):
                steps = [{"step": s, "category": c, "duration_ns": 10_000} for s, c in v.STEPS]
                steps[0]["duration_ns"] += next(UNIQUE)
                r["iterations"].append({"index": i, "warmup": i < protocol["warmup"], "status": "completed", "steps": steps, "total_ns": sum(s["duration_ns"] for s in steps), "failure": None})
            summarize(r)
            self.write(os.path.join(self.place, "result-%d" % p["number"]), json.dumps(r))
        if os.path.exists(os.path.join(self.place, "runs")):
            os.remove(os.path.join(self.place, "runs"))

    def start(self, args, **env):
        done = subprocess.run(args, cwd=self.root, env=dict({"PATH": os.environ["PATH"], "HOME": "/nonexistent"}, **env), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=120)
        return done.returncode, done.stdout + done.stderr

    def validate(self, *args, **env):
        return self.start([sys.executable, "-B", env.pop("program", "validation/validate.py")] + list(args), **env)

    def make(self, *args, **env):
        return self.start(["make", "BLOOD=" + os.path.join(self.place, "blood")] + list(args), **env)

    def repeat(self, **env):
        self.prepare(v.repeat_plan(1, 5), v.REPEAT)
        return self.validate("run", "repeat", "--files", "1", "--machine", "mac-a", **env)

    def runs(self):
        path = os.path.join(self.place, "runs")
        return os.path.getsize(path) // 4 if os.path.exists(path) else 0

    def set(self, number=1, kind="repeat"):
        """The local set of that number, and its manifest."""
        local = self.at("results/validation")
        name = next(n for n in os.listdir(local) if n.endswith("-mac-a-%s-%d" % (kind, number)))
        with open(os.path.join(local, name, "manifest.json")) as f:
            return os.path.join("results", "validation", name), json.load(f)

    def assertNothingStarted(self, said, status, why):
        self.assertEqual(status, 1, said)
        self.assertRegex(said, why)
        self.assertNotIn("Traceback", said)
        self.assertFalse(os.path.exists(self.at("results")))
        self.assertEqual(self.runs(), 0)

    def assertUnusable(self, home):
        for command in ("check", "import", "report"):
            status, said = self.validate(command, home)
            self.assertEqual(status, 1, said)
            self.assertIn("the source had changes", said)
        self.assertFalse(os.path.exists(self.at("validation/results")))

    def test_whole_sets_through_make_and_every_command(self):
        # None of this is a source of a set, and none of Git's variables may reach Git.
        self.write("README.md", "more\n", "a")
        self.write("docs/note.md", "x\n")
        self.write("validation/note.txt", "x\n")
        self.sh("git add docs")
        hostile = {"GIT_DIR": "/nonexistent", "GIT_WORK_TREE": self.place, "GIT_INDEX_FILE": "/nonexistent/index", "GIT_OBJECT_DIRECTORY": "/nonexistent", "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.worktree",
                   "GIT_CONFIG_VALUE_0": self.place, "GIT_NAMESPACE": "x", "GIT_CEILING_DIRECTORIES": self.root, "GIT_LITERAL_PATHSPECS": "0"}
        for kind, plan, protocol, args in (("repeat", v.repeat_plan(1, 5), v.REPEAT, ["validate-repeat", "FILES=1"]), ("mix", v.mix_plan(5), v.MIX, ["validate-mix"])):
            self.prepare(plan, protocol)
            status, said = self.make("MACHINE=mac-a", *args, **hostile)
            self.assertEqual((status, self.runs()), (0, len(plan)), said)
            home, m = self.set(kind=kind)
            self.assertEqual((m["schema"], m["state"], m["void_reason"], m["source"]["changed_files"]), (v.SCHEMA, "complete", None, False))
            self.assertRegex(self.validate("check", home)[1], "ok, complete")
            self.assertEqual(self.validate("import", home), (0, "imported %s\n" % m["set"]))
        # Later the checkout may be anything: a set is judged by what it holds.
        self.sh(HIDDEN + " && mv .git gone && rm -r build")
        self.assertEqual(self.make("check-validation")[0], 0)
        status, said = self.validate("report", "validation/results/" + m["set"], home)
        self.assertEqual((status, said.count("Complete.")), (0, 2))

    def test_whole_sets_from_linux(self):
        laptop = dict(MAC, linux_power=LINUX)
        desktop = dict(laptop, power_source=None, linux_power=dict(LINUX, battery=False))
        for n, (state, options, refused) in enumerate([
            (laptop, [], None), (desktop, ["--mains"], None), (desktop, [], "unknown: pass --mains if it is on mains power"),
            # The operator's word does not count beside a battery, nor where nobody knows of one.
            (dict(desktop, linux_power=LINUX), ["--mains"], "its power source is unknown"), (dict(desktop, linux_power=dict(LINUX, battery=None)), ["--mains"], "its power source is unknown"),
            (dict(laptop, power_mode=None, linux_power=dict(LINUX, platform_profile_unreadable=True)), [], "whether it is in a low power mode is unknown"),
        ]):
            with self.subTest(n):
                self.fresh("linux-%d" % n, state, os="linux", power_source=state["power_source"], power_mode=state["power_mode"])
                self.prepare(v.repeat_plan(1, 5), v.REPEAT)
                status, said = self.validate("run", "repeat", "--files", "1", "--machine", "mac-a", *options)
                if refused:
                    self.assertNothingStarted(said, status, refused)
                    continue
                self.assertEqual((status, self.runs()), (0, 5), said)
                home, m = self.set()
                self.assertEqual((m["schema"], m["state"], m["machine"]["host"]["power_source"], m["attempts"][0]["before"]["linux_power"]), (v.SCHEMA, "complete", state["power_source"], state["linux_power"]))
                self.assertEqual(self.validate("import", home)[0], 0)

    def test_a_set_that_ends_after_its_first_run_can_be_shown_and_published(self):
        """With one run there is no spread, and so nothing that passes or fails."""
        cases = [(1, {"power_source": "battery"}, None), (1, {"power_mode": "powersave"}, None), (2, {"power_mode": "powersave"}, None), (2, {}, "exit 1")]
        for n, (number, power, script) in enumerate(cases):
            with self.subTest(number=number, power=power, script=script):
                self.fresh("one-%d" % n, dict(MAC, linux_power=LINUX), os="linux", power_source="ac", power_mode="normal")
                self.prepare(v.repeat_plan(1, 5), v.REPEAT)
                path = os.path.join(self.place, "result-%d" % number)
                with open(path) as f:
                    r = json.load(f)
                r["environment"]["host"] = dict(r["environment"]["host"], **power)
                self.write(path, json.dumps(r))
                if script:
                    self.when("run-%d" % number, script)
                status, ran = self.validate("run", "repeat", "--files", "1", "--machine", "mac-a")
                self.assertEqual((status, self.runs()), (1, number), ran)
                home, m = self.set()
                reason = "run %d failed" % number if script else "run %d did not keep to the conditions" % number
                self.assertEqual((m["state"], m["void_reason"], len(m["attempts"])), ("void", reason, number))
                self.assertEqual(self.validate("check", home), (0, "%s: ok, void: %s\n" % (m["set"], reason)))
                status, shown = self.validate("report", home)
                self.assertEqual(status, 0, shown)
                status, data = self.validate("report", "--json", home)
                found, = json.loads(data)
                self.assertEqual((status, found["state"], found["repeatable"]), (0, "void", None))
                one = number == 1 or bool(script)
                self.assertEqual({(x["spread"] is None, x["within_limit"] is None) for x in found["selections"][0]["measures"]}, {(one, one)})
                for said in (ran, shown):
                    self.assertNotIn("Traceback", said)
                    self.assertIn("VOID: %s." % reason, said)
                    self.assertIn("**Repeatable: not decided", said)
                    self.assertEqual(said.count("| one run | not decided |"), len(v.MEASURES) if one else 0)
                    if one:
                        self.assertNotRegex(said, r"\*\*pass\*\*|\*\*FAIL\*\*|short step")
                self.assertEqual(self.validate("import", home), (0, "imported %s\n" % m["set"]))
                self.assertEqual(self.validate("check")[0], 0)

    def test_a_result_of_another_form_ends_the_set_for_good(self):
        laptop = dict(MAC, linux_power=LINUX)

        def older(r):
            """As the Redline before this one made it, on Linux."""
            one_limit(r, OLD_RESULT)
            r["environment"]["host"] = dict(r["environment"]["host"], power_mode="powersave", power_source=None)

        def without_source(r):
            r["environment"]["host"] = {k: x for k, x in r["environment"]["host"].items() if k != "power_source"}
        cases = [(number, change, why) for number in (1, 3, 5) for change, why in ((older, "schema is not an allowed value"), (one_limit, "schema is not an allowed value"), (without_source, "host does not have exactly the expected fields"), (None, "not a JSON document"))]
        for n, (number, change, why) in enumerate(cases):
            with self.subTest(number=number, why=why):
                self.fresh("form-%d" % n, laptop, os="linux", power_source="ac", power_mode="normal")
                self.prepare(v.repeat_plan(1, 5), v.REPEAT)
                path = os.path.join(self.place, "result-%d" % number)
                with open(path) as f:
                    r = json.load(f)
                if change:
                    change(r)
                self.write(path, json.dumps(r) if change else "{")
                status, said = self.validate("run", "repeat", "--files", "1", "--machine", "mac-a")
                self.assertEqual((status, self.runs()), (1, number), said)
                self.assertNotIn("Traceback", said)
                self.assertRegex(said, "the set is not usable:\n  attempt %d.*%s\n$" % (number, why))
                home, m = self.set()
                self.assertEqual((m["state"], m["void_reason"], len(m["attempts"]), m["attempts"][-1]["state"]), ("void", "run %d gave no result of the form that this set needs" % number, number, "completed"))
                for a in m["attempts"]:
                    with open(self.at(os.path.join(home, a["file"])), "rb") as f:
                        self.assertEqual(hashlib.sha256(f.read()).hexdigest(), a["sha256"])
                for command in ("check", "import", "report"):
                    status, said = self.validate(command, home)
                    self.assertEqual((status, bool(re.search(why, said))), (1, True), said)
                self.assertFalse(os.path.exists(self.at("validation/results")))

    def test_a_source_that_is_not_the_commits_starts_nothing(self):
        same = "cp src/main.blood kept && %s && mv kept src/main.blood"
        flag = "git update-index --%s src/main.blood && "
        # Where the file system tells letters apart, there is no Makefile to read at all.
        renamed = "a file is missing" if os.path.exists(self.at("MAKEFILE")) else "the Makefile or the checkout cannot be read"
        for n, (script, why) in enumerate([
            ("echo more >>src/main.blood", "contents or mode"), ("echo more >>src/main.blood && git add src", "contents or mode"),
            (same % "echo more >>src/main.blood && git add src", "changes that are not committed$"),
            ("git rm -q --cached src/main.blood", "changes that are not committed$"),
            (HIDDEN, "contents or mode"), (flag % "skip-worktree" + "echo more >>src/main.blood", "contents or mode"),
            (flag % "skip-worktree" + "rm src/main.blood", "a file is missing"), ("rm src/main.blood", "a file is missing"),
            ("git update-index --assume-unchanged validation/validate.py && echo '# more' >>validation/validate.py", "contents or mode"),
            ("git update-index --assume-unchanged Makefile && echo '# more' >>Makefile", "contents or mode"),
            ("git config core.fileMode false && chmod -x scripts/a.sh", "contents or mode"), ("git config core.fileMode false && chmod +x src/main.blood", "contents or mode"),
            ("echo 'src/* filter=same' >.git/info/attributes && git config filter.same.clean 'echo x; :' && echo more >>src/main.blood && git add src", "contents or mode"),
            ("cp README.md src/secretname.blood", "commit does not have"), ("echo secretname >.git/info/exclude && touch scripts/secretname", "commit does not have"), ("touch src/deep/.DS_Store", "commit does not have"),
            ("printf x >\"src/a$(printf '\\nb')\"", "commit does not have"), ("git mv src/main.blood src/m && git commit -qm x && mv src/m src/M", "commit does not have"),
            ("git config core.ignoreCase true && git mv Makefile m && git commit -qm x && mv m makefile", renamed),
            ("ln -s ../README.md src/secretname.blood", "a link or special file"), (flag % "assume-unchanged" + "mv src/main.blood kept && ln -s ../kept src/main.blood", "a link or special file"),
            ("rm src/main.blood && ln -s deep/er.blood src/main.blood && git add src && git commit -qm x", "a link or special file"),
            ("mv src elsewhere && ln -s elsewhere src", "a link or special file"), ("mv src/deep elsewhere && ln -s ../elsewhere src/deep", "a link or special file"),
            ("mv validation elsewhere && ln -s elsewhere validation", "a link or special file"),
            ("mkfifo src/pipe", "a link or special file"), ("git init -q src/deep", "commit does not have"),
            # Git would show the other commit's files as this one's.
            ("echo more >>src/main.blood && git commit -qam other && other=$(git rev-parse HEAD) && git reset -q --hard HEAD~1 && git replace HEAD $other && git reset -q --hard", "contents or mode"),
            ("git config core.worktree ../redline-0", "must run in a Git checkout"), ("rm -rf .git", "must run in a Git checkout"), ("rm -rf .git && cd .. && git init -q", "must run in a Git checkout"),
            ("git update-ref -d HEAD", "must run in a Git checkout"),
        ]):
            with self.subTest(script):
                self.fresh("redline-%d" % n)
                self.sh(script)
                status, said = self.repeat()
                self.assertNothingStarted(said, status, "(?m)" + why)
                self.assertNotIn("secretname", said)
                shutil.rmtree(os.path.join(self.home, ".git"), ignore_errors=True)
        # Through `make` it is the same.
        self.fresh("last")
        self.sh(HIDDEN)
        for args in (["validate-mix"], ["validate-repeat", "FILES=1"]):
            status, said = self.make("MACHINE=mac-a", *args)
            self.assertNotEqual(status, 0)
            self.assertNothingStarted(said, 1, "contents or mode")

    def test_a_program_or_makefile_that_is_no_file_of_its_own_is_neither_read_nor_started(self):
        """Reading a pipe would wait for ever, and what a link leads to could change unseen."""
        for n, (script, why) in enumerate([
            ("rm Makefile && mkfifo Makefile", "Makefile is not a regular file"), ("git update-index --skip-worktree Makefile && rm Makefile && mkfifo Makefile", "Makefile is not a regular file"),
            ("mv Makefile kept && ln -s kept Makefile", "Makefile is a link"), ("rm Makefile && mkfifo kept && ln -s kept Makefile", "Makefile is a link"),
            ("rm build/redline && mkfifo build/redline", "build/redline is not a regular file"), ("mv build/redline build/other && ln -s other build/redline", "build/redline is a link"),
            ("mv build other && ln -s other build", "build/redline is a link, or is reached through one"), ("rm build/redline && mkdir build/redline", "cannot be read"), ("rm build/redline", "cannot be read"),
        ]):
            with self.subTest(script):
                self.fresh("redline-%d" % n)
                self.sh(script)
                status, said = self.repeat()
                self.assertNothingStarted(said, status, why)
                self.assertFalse(os.path.exists(os.path.join(self.place, "doctored")))
                # A rehearsal may use a link, but does not wait for a pipe either.
                self.prepare(v.mix_plan(1)[:2], v.REHEARSAL)
                status, said = self.validate("run", "mix", "--machine", "mac-a", "--rehearsal")
                works = "ln -s" in script and "mkfifo" not in script
                self.assertEqual((status, self.runs(), "Traceback" in said), (0, 2, False) if works else (1, 0, False), said)

    @unittest.skipIf(os.geteuid() == 0, "root can read everything")
    def test_a_source_that_cannot_be_read_starts_nothing(self):
        for path in ("src/main.blood", "src/deep"):
            self.sh("git update-index --assume-unchanged src/main.blood src/deep/er.blood")
            os.chmod(self.at(path), 0)
            status, said = self.repeat()
            os.chmod(self.at(path), 0o755 if path == "src/deep" else 0o644)
            self.assertNothingStarted(said, status, "cannot all be read")

    def test_only_the_committed_program_runs(self):
        for name in ("json", "platform"):
            self.write("validation/%s.py" % name, "raise SystemExit('a stand-in ran')\n")
            self.write("%s.py" % name, "raise SystemExit('a stand-in ran')\n")
        shutil.copy(self.at("validation/validate.py"), self.at("validation/copy.py"))
        self.prepare(v.repeat_plan(1, 5), v.REPEAT)
        status, said = self.validate("run", "repeat", "--files", "1", "--machine", "mac-a", program="validation/copy.py")
        self.assertEqual((status, "the program that runs is not validation/validate.py" in said, os.path.exists(self.at("results"))), (1, True, False), said)
        status, said = self.repeat(PYTHONPATH=self.at("validation"))
        self.assertEqual(status, 0, said)

    def test_a_change_during_a_set_ends_it_for_good(self):
        save, back = "cp -Rp . ../saved", "find . -mindepth 1 -maxdepth 1 ! -name results -exec rm -rf {} + && cp -Rp ../saved/. ."
        pipe = "rm %s && mkfifo %s"
        other = "cp build/redline build/new && echo '# more' >>build/new && mv build/new build/redline"
        for n, (moment, script, attempts, what) in enumerate([
            ("wait-1", HIDDEN, 0, "changed_files"), ("wait-3", HIDDEN, 2, "changed_files"), ("run-2", HIDDEN, 2, "changed_files"), ("run-5", HIDDEN, 5, "changed_files"),
            ("run-5", "touch src/.DS_Store", 5, "changed_files"), ("run-3", "echo '# more' >>validation/validate.py", 3, "changed_files"),
            ("wait-2", other, 1, "binary_sha256"), ("run-5", other, 5, "binary_sha256"), ("run-1", "rm build/redline", 1, "cannot be read"), ("ready-3", "rm build/redline", 2, "cannot be read"),
            ("run-1", pipe % (("build/redline",) * 2), 1, "not a regular file"), ("ready-2", pipe % (("build/redline",) * 2), 1, "not a regular file"), ("run-5", pipe % (("Makefile",) * 2), 5, "not a regular file"),
            ("run-1", "mv build/redline build/other && ln -s other build/redline", 1, "is a link"), ("run-5", "mv build/redline build/other && ln -s other build/redline", 5, "is a link"),
            ("wait-2", "mv build other && ln -s other build", 1, "reached through one"), ("wait-3", "mv Makefile kept && ln -s kept Makefile", 2, "is a link"),
            ("wait-5", "git commit -q --allow-empty -m next", 4, "commit"), ("run-5", "git commit -q --allow-empty -m next", 5, "commit"), ("run-4", "mv .git gone", 4, "must run in a Git checkout"),
            # Also when the run failed: that alone would be an ordinary void set.
            ("run-2", HIDDEN + "; exit 1", 2, "changed_files"),
        ]):
            with self.subTest(moment=moment, script=script):
                shutil.rmtree(os.path.join(self.home, "saved"), ignore_errors=True)
                self.fresh("redline-%d" % n)
                self.sh(save)
                self.when(moment, "export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t\n" + script)
                status, said = self.repeat()
                self.assertEqual((status, self.runs()), (1, attempts), said)
                self.assertRegex(said, "can never be used or imported: .*" + what)
                self.assertNotIn("Traceback", said)
                self.sh(back)
                home, m = self.set()
                self.assertEqual((m["state"], len(m["attempts"]), m["source"]["changed_files"]), ("void", attempts, True))
                self.assertEqual(m["void_reason"], "the source or the program was not the recorded one %s run %s" % ("after" if moment.startswith("run") else "before", moment[-1]))
                for a in m["attempts"]:
                    with open(self.at(os.path.join(home, a["file"])), "rb") as f:
                        self.assertEqual(hashlib.sha256(f.read()).hexdigest(), a["sha256"])
                self.assertUnusable(home)
        # It is not forgotten: the next set names it, and cannot be published as if it had been the first.
        os.remove(os.path.join(self.place, moment))
        self.assertEqual(self.repeat()[0], 0)
        again, second = self.set(2)
        self.assertEqual(second["earlier_sets"], [m["set"]])
        self.assertEqual(self.validate("import", again)[0], 0)
        status, said = self.validate("check")
        self.assertEqual((status, "the earlier set %s is not published" % m["set"] in said), (1, True))

    def test_an_ordinary_void_set_is_still_published(self):
        for number, (moment, script, reason, attempts) in enumerate([
            ("run-2", "exit 1", "run 2 failed", 2), ("run-3", "touch %s/battery" % self.place, "power conditions changed during run 3", 3), ("wait-4", "kill -INT $PPID", "interrupted while waiting for run 4", 3),
        ]):
            self.when(moment, script)
            status, said = self.repeat()
            home, m = self.set(number + 1)
            self.assertEqual((status, m["state"], m["void_reason"], len(m["attempts"]), m["source"]["changed_files"]), (1, "void", reason, attempts, False), said)
            self.assertNotIn("Traceback", said)
            self.assertEqual(self.validate("import", home)[0], 0)
            for name in (moment, "battery"):
                if os.path.exists(os.path.join(self.place, name)):
                    os.remove(os.path.join(self.place, name))
        self.assertEqual(self.validate("check")[0], 0)

    def test_a_rehearsal_runs_with_any_source_and_says_so(self):
        for script, changed in (("true", False), (HIDDEN, True)):
            self.sh(script)
            self.prepare(v.mix_plan(1)[:2], v.REHEARSAL)
            self.when("run-1", "echo more >>src/deep/er.blood")
            status, said = self.make("validate-rehearsal")
            self.assertEqual((status, self.runs()), (0, 2), said)
            local = self.at("results/validation")
            name, = os.listdir(local)
            with open(os.path.join(local, name, "manifest.json")) as f:
                m = json.load(f)
            self.assertEqual((m["purpose"], m["state"], m["source"]["changed_files"]), ("rehearsal", "complete", changed))
            self.sh("git checkout -q src/deep")
            self.assertRegex(self.validate("import", os.path.join(local, name))[1], "it is a rehearsal")


class Published(unittest.TestCase):
    def test_the_first_sets_are_unchanged(self):
        for name, digest in PUBLISHED.items():
            lines = []
            for file in sorted(os.listdir(os.path.join(v.HERE, "results", name))):
                with open(os.path.join(v.HERE, "results", name, file), "rb") as f:
                    lines.append("%s  %s\n" % (hashlib.sha256(f.read()).hexdigest(), file))
            self.assertEqual(hashlib.sha256("".join(lines).encode()).hexdigest(), digest, name)


if __name__ == "__main__":
    unittest.main()
