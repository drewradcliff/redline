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
PATHS = ["test/a/t-%03d.test.ts" % n for n in range(400)]
FAKE = {n: (n * 10, min(n, 85), hashlib.sha256("".join(p + "\n" for p in PATHS[:n]).encode()).hexdigest()) for n in v.SIZES}
BASE = 100_000_000
MAC = {"load_average": 1.0, "power_source": "ac", "power_mode": "normal", "speed_limit_percent": None, "throttle_events": None, "linux_power": None}
UNIQUE = itertools.count(1)
# What a ThinkPad with Ubuntu 24.04 says on mains power.
LINUX = {"driver": "intel_pstate", "governor": "powersave", "energy_preference": "balance_performance", "platform_profile": None, "battery": True}


def stamp(second):
    return (datetime.datetime(2026, 1, 1) + datetime.timedelta(seconds=second)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def summarize(r):
    r["summary"] = []
    for name, category in v.STEPS + [("total", None)]:
        s = v.samples_of(r, name)
        r["summary"].append({"step": name, "category": category, "statistics": {"samples": len(s), "median_ns": int(v.median(s)), "min_ns": min(s), "max_ns": max(s), "mad_ns": int(v.mad(s))}})


def result(files, warmup, iterations, duration):
    """Every step takes `duration(step, i)` in iteration i. Two short edits differ by a few nanoseconds
    that cancel out, so that no two iterations are alike, as in real runs, and every total is exact."""
    r = copy.deepcopy(REAL)
    r["environment"]["load_average_before"] = 1.0
    r["configuration"].update(iterations=iterations, warmup_iterations=warmup)
    r["tests"]["related"] = {"files": files, "loading_edited_module": FAKE[files][1], "cases": FAKE[files][0], "sha256": FAKE[files][2], "paths": PATHS[:files]}
    r["iterations"] = []
    for i in range(warmup + iterations):
        steps = [{"step": s, "category": c, "duration_ns": duration(s, i)} for s, c in v.STEPS]
        n = next(UNIQUE)
        steps[2]["duration_ns"] += n
        steps[4]["duration_ns"] -= n
        r["iterations"].append({"index": i, "warmup": i < warmup, "status": "completed", "steps": steps, "total_ns": sum(s["duration_ns"] for s in steps), "failure": None})
    summarize(r)
    return r


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for patch in (mock.patch.object(v, "SELECTIONS", FAKE), mock.patch.object(v, "LOCAL", os.path.join(self.tmp.name, "local")), mock.patch.object(v, "PUBLISHED", os.path.join(self.tmp.name, "published"))):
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
        self.assertEqual(REAL["tests"]["related"]["sha256"], v.SELECTIONS[1][2])
        self.assertEqual(v.result_problems(REAL, 1, v.REHEARSAL), [])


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
        m["machine"]["host"].update(os="linux", power_source=None, power_mode=state["linux_power"]["governor"])
        for a in m["attempts"]:
            a.update(before=copy.deepcopy(state), after=copy.deepcopy(state))
            self.change(home, m, a["number"], lambda r: r["environment"].update(host=dict(m["machine"]["host"])))
        return home, m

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
            for a in m["attempts"]:
                a["before"]["power_source"] = a["after"]["power_source"] = source
            self.manifest(home, m)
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
        m["schema"] = v.FIRST_SCHEMA
        for a in m["attempts"]:
            del a["before"]["linux_power"], a["after"]["linux_power"]
        self.manifest(home, m)
        self.assertProblem(home, "does not follow from Linux's settings")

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

    def test_reading_linuxs_files(self):
        def tree(name, supplies, preferences=("balance_performance",) * 2):
            root = os.path.join(self.tmp.name, name)
            files = {"class/power_supply/%s/%s" % (s, f): t for s, facts in supplies.items() for f, t in facts.items()}
            for n, p in enumerate(preferences):
                files.update({"devices/system/cpu/cpu%d/cpufreq/%s" % (n, f): t for f, t in (("scaling_driver", "intel_pstate"), ("scaling_governor", "powersave"), ("energy_performance_preference", p))})
            files["class/power_supply/.keep"] = ""
            for path, text in files.items():
                os.makedirs(os.path.dirname(os.path.join(root, path)), exist_ok=True)
                with open(os.path.join(root, path), "w") as f:
                    f.write(text + "\n")
            os.remove(os.path.join(root, "class/power_supply/.keep"))
            return v.linux_power(root)
        plugged, battery, mouse = {"type": "Mains", "online": "1"}, {"type": "Battery", "status": "Full"}, {"type": "Battery", "scope": "Device"}
        self.assertEqual(tree("a", {"AC": plugged, "BAT0": battery}), ("ac", LINUX))
        self.assertEqual(tree("b", {"AC": dict(plugged, online="0"), "BAT0": battery})[0], "battery")
        # The adapter's own entry decides, not a USB port that also says it is online.
        self.assertEqual(tree("c", {"AC": dict(plugged, online="0"), "BAT0": battery, "usb": {"type": "USB", "online": "1"}})[0], "battery")
        source, settings = tree("d", {"mouse": mouse})
        self.assertEqual((source, settings["battery"]), (None, False))
        source, settings = tree("e", {"BAT0": battery})
        self.assertEqual((source, settings["battery"]), (None, True))
        self.assertIsNone(tree("f", {"AC": plugged}, ("balance_performance", "power"))[1]["energy_preference"])
        self.assertEqual(v.linux_power(os.path.join(self.tmp.name, "none")), (None, {k: None for k in LINUX}))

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
        # A condition broken earlier is no reason that ended the set.
        m["attempts"][1]["after"]["power_source"] = "battery"
        self.manifest(home, m)
        self.assertProblem(home, "attempt 2: after it ran: it is on battery")
        home, m = self.build(number=2, attempts=2)
        m.update(state="void", void_reason="the machine did not become quiet before run 3")
        self.manifest(home, m)
        self.assertEqual(v.read_set(home)[2], [])

    def test_the_sets_from_before_are_still_read(self):
        home, m = self.build()
        m["schema"] = v.FIRST_SCHEMA
        for a in m["attempts"]:
            del a["before"]["linux_power"], a["after"]["linux_power"]
        self.manifest(home, m)
        self.assertEqual(v.read_set(home)[2], [])
        m["schema"] = v.SCHEMA
        self.manifest(home, m)
        self.assertProblem(home, "expected fields")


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

    def run_fake(self, body, kind="repeat", files=1, rehearsal=False, load=(0.1, 0, 0), conditions=None):
        """Runs a set whose Redline is `body`."""
        self.fake(body)
        machine = {"label": "mac-a", "host": copy.deepcopy(REAL["environment"]["host"]), "model": None, "virtual": False, "container": False, "shared_ci": False, "mains_stated_by_operator": False, "note": None}
        source = {"commit": "a" * 40, "source_tree": "b" * 40, "changed_files": False, "compiler": "blood 0.0.22", "binary_sha256": "c" * 64}
        with mock.patch.object(v, "machine_facts", lambda *a: machine), mock.patch.object(v, "source_facts", lambda: source), mock.patch.object(v, "ROOT", self.tmp.name), \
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


if __name__ == "__main__":
    unittest.main()
