#!/usr/bin/env python3
"""Tests of validate.py. Most build a set on disk, damage it in one way, and require that way to be
named. The results are a real one from a rehearsal, with other times."""
import copy
import hashlib
import json
import os
import re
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


def summarize(r):
    r["summary"] = []
    for name, category in v.STEPS + [("total", None)]:
        s = v.samples_of(r, name)
        r["summary"].append({"step": name, "category": category, "statistics": {"samples": len(s), "median_ns": int(v.median(s)), "min_ns": min(s), "max_ns": max(s), "mad_ns": int(v.mad(s))}})


def result(files, warmup, iterations, duration, second):
    """Every step takes `duration(step, i)` in iteration i."""
    r = copy.deepcopy(REAL)
    r["started_at"] = "2026-01-01T00:%02d:%02d.500000Z" % divmod(second, 60)
    r["configuration"].update(iterations=iterations, warmup_iterations=warmup)
    r["tests"]["related"] = {"files": files, "loading_edited_module": FAKE[files][1], "cases": FAKE[files][0], "sha256": FAKE[files][2], "paths": PATHS[:files]}
    r["iterations"] = []
    for i in range(warmup + iterations):
        steps = [{"step": s, "category": c, "duration_ns": duration(s, i)} for s, c in v.STEPS]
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
        condition = {"load_average": 1.0, "power_source": "ac", "power_mode": "normal", "speed_limit_percent": None, "throttle_events": None}
        manifest = {"schema": v.SCHEMA, "set": name, "kind": kind, "purpose": "acceptance", "created_at": "2026-01-01T00:00:00Z", "earlier_sets": [],
                    "protocol": {"warmup": settings["warmup"], "iterations": settings["iterations"], "quiet_below_load": 2.5, "quiet_wait_s": 600},
                    "source": {"commit": "a" * 40, "source_tree": "b" * 40, "changed_files": False, "compiler": "blood 0.0.22", "binary_sha256": "c" * 64},
                    "machine": {"label": label, "host": copy.deepcopy(REAL["environment"]["host"]), "model": "Mac16,10", "virtual": False, "container": False, "shared_ci": False, "mains_stated_by_operator": False, "note": None},
                    "plan": plan, "attempts": [], "state": "complete", "void_reason": None}
        for p in plan[:attempts]:
            r = result(p["test_files"], settings["warmup"], settings["iterations"], lambda s, i: duration(p, s, i), 2 * p["number"])
            stamp = "2026-01-01T00:%02d:%02d" % divmod(2 * p["number"], 60)
            manifest["attempts"].append(dict(p, state="completed", file="attempt-%02d.json" % p["number"], sha256="", exit_status=0, waited_s=1.0, started_at=stamp + ".100000Z", ended_at=stamp + ".900000Z",
                                             wall_ns=10, cpu_ns=10, other_cpu_percent=1.5, before=dict(condition), after=dict(condition)))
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
                 (lambda m: m["protocol"].update(quiet_wait_s=6000), "not the one in the protocol"), (lambda m: m["attempts"][1].update(started_at="2026-01-01T00:00:01Z"), "one after another"),
                 (lambda m: m["attempts"][1].update(state="failed"), "went on after"), (lambda m: m.update(state="void"), "state does not follow"),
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
        host = {"power_source": None, "power_mode": "performance"}
        self.assertEqual(len(v.power_problems(host, False)), 1)
        self.assertEqual(v.power_problems(host, True), [])
        self.assertEqual(len(v.power_problems({"power_source": "battery", "power_mode": "low_power"}, True)), 2)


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
        m["purpose"] = "rehearsal"
        self.manifest(home, m)
        with self.assertRaisesRegex(v.Stop, "rehearsal"):
            v.import_set(home)

    def test_published_sets_must_include_the_earlier_ones(self):
        first, _ = self.build(number=1)
        second, m = self.build(number=2)
        m["earlier_sets"] = [os.path.basename(first)]
        self.manifest(second, m)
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
        for label, factor, rank, reverses in (("same-ratio", lambda n: 1, True, False), ("slower-tests", lambda n: 2, False, False), ("crossing", lambda n: 0.5 if n == 1 else 2, False, True)):
            b, _ = self.build("mix", duration=self.times(factor), label=label)
            there, back = v.compare(a, b), v.compare(b, a)
            self.assertAlmostEqual(there["variation"], back["variation"], places=5)
            self.assertEqual((there["may_rank_by_total"], there["order_reverses"]), (rank, reverses))
            self.assertEqual("must not" in v.compare_markdown(there), not rank)

    def test_the_sensitivity_limit_is_exact(self):
        def total(ns):
            return lambda p, s, i: (ns if p["test_files"] == 400 else 100 * BASE) if s == "build" else BASE
        a, _ = self.build("mix", duration=total(100 * BASE), label="mac-a")
        # Totals of 11.2 s, and 12.32 s with 400 files: 10% apart.
        for n, (extra, rank) in enumerate(((0, True), (100_000, False))):
            b, _ = self.build("mix", duration=total(11_120_000_000 + extra), label="mac-%d" % n)
            self.assertIs(v.compare(a, b)["may_rank_by_total"], rank)

    def test_what_may_not_be_compared(self):
        a, _ = self.build("mix", label="mac-a")
        def other(edit, label, kind="mix"):
            home, m = self.build(kind, label=label)
            edit(m)
            self.manifest(home, m)
            return home
        cases = [(other(lambda m: m["source"].update(source_tree="d" * 40), "one"), "same source"), (other(lambda m: m["source"].update(compiler="blood 0.0.23"), "two"), "same source"),
                 (other(lambda m: None, "three", "repeat"), "not a complete mix"), (a, "same machine")]
        for b, pattern in cases:
            with self.assertRaisesRegex(v.Stop, pattern):
                v.compare(a, b)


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

    def run_fake(self, body, kind="repeat", files=1, rehearsal=False, load=(0.1, 0, 0)):
        """Runs a set whose Redline is `body`."""
        self.fake(body)
        machine = {"label": "mac-a", "host": copy.deepcopy(REAL["environment"]["host"]), "model": None, "virtual": False, "container": False, "shared_ci": False, "mains_stated_by_operator": False, "note": None}
        source = {"commit": "a" * 40, "source_tree": "b" * 40, "changed_files": False, "compiler": "blood 0.0.22", "binary_sha256": "c" * 64}
        with mock.patch.object(v, "machine_facts", lambda *a: machine), mock.patch.object(v, "source_facts", lambda: source), mock.patch.object(v, "ROOT", self.tmp.name), \
                mock.patch("os.getloadavg", lambda: load), mock.patch("builtins.print"), \
                mock.patch.object(v, "conditions", lambda: {"load_average": load[0], "power_source": "ac", "power_mode": "normal", "speed_limit_percent": None, "throttle_events": None}):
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

    def test_waiting(self):
        clock = [0.0]
        def sleep(s):
            clock[0] += s
        loads = iter([4, 3, 2])
        self.assertEqual(v.wait_until_quiet(2.5, 600, lambda: next(loads), sleep, lambda: clock[0]), 10)
        clock[0] = 0.0
        self.assertIsNone(v.wait_until_quiet(2.5, 600, lambda: 2.5, sleep, lambda: clock[0]))
        self.assertEqual(clock[0], 600)

    def test_other_work_is_what_is_left(self):
        with mock.patch("os.cpu_count", lambda: 10):
            self.assertEqual(v.other_work((0, 0), (500, 1000), 4 * 10**9, 10**9), 10.0)
            self.assertEqual(v.other_work((0, 0), (100, 1000), 4 * 10**9, 10**9), 0.0)
        self.assertIsNone(v.other_work(None, (1, 1), 1, 1))


if __name__ == "__main__":
    unittest.main()
