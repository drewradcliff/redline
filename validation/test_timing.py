"""Tests for timing.py. The real program and Make recipe run in a small repository in which every tool is a
stand-in, as in calibration/test_provenance.py. **No real test is timed, and no time from here means anything.**
The pinned Node.js must be installed (`make tools`), for three tests of how a process is started."""
import concurrent.futures
import contextlib
import copy
import hashlib
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "calibration"))
import test_provenance as t

c = t.c
m = c.program("validation/timing.py")
v = m.v

# Committed in the small repository as part of its validate.py: a machine that is idle, physical and on mains
# power. The program itself has no such switch. A script in PLACE that is named after a moment runs then.
START = '\nif __name__ == "__main__":\n    try:\n'
SIMULATED = """

PLACE = os.path.dirname(ROOT)
with open(os.path.join(PLACE, "pid"), "w") as f:
    f.write(str(os.getpid()))


def moment_of_test(name):
    script = os.path.join(PLACE, name)
    if os.path.exists(script):
        subprocess.run(["/bin/sh", "-e", script], cwd=ROOT, check=True)


def idle(count=[0]):
    count[0] += 1
    moment_of_test("wait-%%d" %% count[0])
    return 0.1, 0, 0


os.getloadavg = idle
private_words = lambda: {"secretname"}
virtual_and_container = lambda: (os.path.exists(os.path.join(PLACE, "virtual")), False)
really_wait = wait_until_quiet


def wait_until_quiet(limit, wait_s):
    waited = really_wait(limit, wait_s)
    return None if os.path.exists(os.path.join(PLACE, "busy")) else waited


def conditions():
    if os.path.exists(os.path.join(PLACE, "lost")):
        raise OSError("nothing can be read")
    return dict(%r, power_source="battery" if os.path.exists(os.path.join(PLACE, "battery")) else "ac")


"""
LINUX = {"driver": "intel_pstate", "governor": "powersave", "energy_preference": "balance_performance", "platform_profile": None, "platform_profile_unreadable": False, "battery": True}
CONDITIONS = {"load_average": 0.1, "power_source": "ac", "power_mode": "normal", "speed_limit_percent": None, "throttle_events": None, "linux_power": LINUX if t.HOST["os"] == "linux" else None}
MACHINE = {"role": "decides", "os": t.HOST["os"], "architecture": t.HOST["architecture"], "cpu_model": t.HOST["cpu_model"], "logical_cpus": 4, "memory_bytes": 1}
PINS = """    Pin {
        name: "%s",
        version: "%s",
        %s: "%s",
    },
"""


# What the stand-in generator installs, by the definition and not by its word.
PACKAGES = t.digest_of({"dep/index.d.ts": "export {};\n"})


def replace(path, *pairs):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    for old, new in pairs:
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def git_blob(text):
    return hashlib.sha1(b"blob %d\0" % len(text) + text.encode()).hexdigest()


def build_template(place):
    t.build_template(place)
    at = t.Checkout(place)
    with open(at.at("calibration/expected/scripts.json")) as f:
        recorded = {(s["project"], s["chosen"]): s for s in json.load(f)["selections"]}["generated", "workload"]
    of = lambda n: m.h.paths_sha256([f["path"] for f in recorded["files"][:n]])
    validate = at.at("validation/validate.py")
    replace(validate, (START, SIMULATED % (CONDITIONS,) + START), ('\nCOMMIT = "%s"' % v.COMMIT, '\nCOMMIT = "%s"' % recorded["commit"]), ('\nPACKAGES = "%s"' % v.PACKAGES, '\nPACKAGES = "%s"' % PACKAGES),
            *[("\n    %d: (%d, %d, \"%s\")" % (n, v.SELECTIONS[n][0], v.SELECTIONS[n][1], of(n) if n == 60 else v.SELECTIONS[n][2]), "\n    %d: (%d, %d, \"%s\")" % (n, n, n, of(n))) for n in m.SIZES])
    shutil.copy(os.path.join(HERE, "timing.py"), at.at("validation/timing.py"))
    edited = "export function costOfImportedAlbum(item: ImportedAlbum, depth = 1, tagWeight = 1): number {\n  let cost = item.tags.length * tagWeight + depth;\n  return cost;\n}\n"
    replace(at.at("validation/timing.py"), ("MACHINES = {\n", "MACHINES = {\n    \"stand-in\": %r,\n" % MACHINE), (m.EDITED_BLOB, git_blob(edited)))
    tools = {"typescript": "typescript-7.1.2", "node": "node-24.24.0"}
    platform_ = "%s_%s" % (t.HOST["os"], t.HOST["architecture"])
    t.write(at.at("src/toolchain.blood"), "".join(PINS % (name, home.split("-", 1)[1], platform_, t.p.digest(t.p.tree(at.at(".toolchain/" + home), name))) for name, home in tools.items()))
    done = at.start(["make", "noted-build"])
    assert done.returncode == 0, done.stderr
    at.commit()


def setUpModule():
    global DONE, SAID
    # A shell starts what runs in the background with SIGINT ignored, and then so would every session.
    for s in m.SIGNALS:
        signal.signal(s, signal.default_int_handler)
    tmp = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(tmp.cleanup)
    t.TEMPLATE = os.path.join(os.path.realpath(tmp.name), "template")
    build_template(t.TEMPLATE)
    # One complete session, which several tests look at.
    DONE = os.path.join(os.path.realpath(tmp.name), "done")
    shutil.copytree(t.TEMPLATE, DONE, symlinks=True)
    at = Small(DONE)
    at.hook(tests=("each", at.LOOK), build=("each", "[ ! -e results ]"))
    hostile = {"NODE_OPTIONS": "--nonsense", "NODE_V8_COVERAGE": DONE, "GIT_DIR": "/nonexistent", "NODE_COMPILE_CACHE": DONE, "VITEST_X": "1"}
    SAID = at.start(["make", "part-c-session", "MACHINE=stand-in"], **hostile)
    assert SAID.returncode == 0, SAID.stdout + SAID.stderr


class Small(t.Checkout):
    """The small repository, with what these tests ask of it."""

    # What every command finds: where it is, its cache, the edited module, its environment and the session on disk.
    LOOK = """
place=$(cd "$PWD/.." && pwd)
vitest=no; [ -e "$AT/../../pnpm-lock.yaml" ] && vitest=yes
cache=no; [ -e "$AT/../../node_modules/.vitest-cache" ] && cache=yes
edited=no; grep -qs 'tagWeight = 1): number' "$AT/src/shared/album/imported-album.ts" && edited=yes
echo "$vitest $cache $edited $(ls -A "$HOME" | wc -l | tr -d ' ') $(grep -c '"checked_at"' results/part-c/*.json) $(grep -c '"warmup"' results/part-c/*.json)" >> "$place/looks"
env | sed 's/=.*//' | sort | tr '\\n' ' ' >> "$place/names"; echo >> "$place/names"
"""

    def run(self, machine="stand-in", **env):
        return self.python("-I", "validation/timing.py", "run", "--machine", machine, **env)

    def timing(self, *args):
        return self.python("-I", "validation/timing.py", *args)

    def when(self, moment, script):
        t.write(os.path.join(self.place, moment), script + "\n")

    def commands(self):
        """How many commands were started."""
        path = os.path.join(self.place, "count-tests")
        return int(t.known_errors.read(path)) if os.path.exists(path) else 0

    def sessions(self):
        home = self.at("results/part-c")
        return sorted(os.path.join(home, name) for name in os.listdir(home)) if os.path.isdir(home) else []

    def session(self, number=1):
        path = next(p for p in self.sessions() if p.endswith("-part-c-%d.json" % number))
        with open(path, "rb") as f:
            return path, v.parse(f.read())


class Real(t.Real):
    def each(self, cases, check, source=None):
        def one(case):
            with tempfile.TemporaryDirectory() as tmp:
                place = os.path.join(os.path.realpath(tmp), "place")
                shutil.copytree(source or t.TEMPLATE, place, symlinks=True)
                check(Small(place), case)
        with concurrent.futures.ThreadPoolExecutor(min(8, os.cpu_count() or 1)) as pool:
            for case, done in [(case, pool.submit(one, case)) for case in cases]:
                with self.subTest(case=case):
                    done.result()


# --- The protocol ---------------------------------------------------------------------------------------

class Protocol(unittest.TestCase):
    def test_the_order_is_balanced(self):
        plan = m.plan()
        self.assertEqual((len(plan), [p["number"] for p in plan]), (42, list(range(1, 43))))
        rounds = [[(p["project"], p["test_files"]) for p in plan if p["round"] == r] for r in range(7)]
        self.assertEqual([p["warmup"] for p in plan], [True] * 6 + [False] * 36)
        for row in rounds:
            self.assertEqual(sorted(row), sorted(m.COMMANDS))
        for position in range(6):
            self.assertEqual(sorted(row[position] for row in rounds[1:]), sorted(m.COMMANDS))
        pairs = [pair for row in rounds[1:] for pair in zip(row, row[1:])]
        self.assertEqual((len(pairs), len(set(pairs))), (30, 30))
        # Also what comes before the first command of a round, the warmup's last command included.
        self.assertEqual(len({(a[-1], b[0]) for a, b in zip(rounds, rounds[1:])}), 6)

    def test_the_commands_and_limits_are_those_of_the_design(self):
        self.assertEqual(m.COMMANDS, [("element-web", 5), ("element-web", 15), ("element-web", 60), ("generated", 5), ("generated", 15), ("generated", 60)])
        with open(os.path.join(m.ROOT, "docs", "design-test-cost.md"), encoding="utf-8") as f:
            design = f.read()
        for text in ("**Six commands:** 5, 15 and 60 test files, of each project.", "**One warmup round and then six measured rounds,**", "The figure is the median of the six.", "| CPU time of 5, 15 and 60 test files, each | factor of 1.5 |", "The Mac's session decides."):
            self.assertIn(text, design)
        self.assertEqual((m.ROUNDS, m.protocol(10)["quiet_below_load"], m.protocol(10)["quiet_wait_s"], m.protocol(10)["warmup_rounds"]), (6, 2.5, 600, 1))
        self.assertEqual({name: about["role"] for name, about in m.MACHINES.items()}, {"mac-m4": "decides", "thinkpad": "review"})
        self.assertIs(m.scripts.ENFORCED, False)

    def test_the_declared_mac_is_the_one_of_the_published_sets_and_the_edit_is_the_workloads(self):
        home = os.path.join(v.PUBLISHED, "2026-12-26-mac-m4-mix-1")
        with open(os.path.join(home, "manifest.json")) as f:
            self.assertEqual(m.machine_problems("mac-m4", json.load(f)["machine"]), [])
        # What Redline's own test requires of the edits. The published sets edited a module of the light project.
        with open(os.path.join(m.ROOT, "src", "typescript_tests.blood"), encoding="utf-8") as f:
            self.assertEqual(re.findall(r'blob_id\(task\.corrected\) == "([0-9a-f]{40})"', f.read()), [m.EDITED_BLOB])
        with open(os.path.join(home, "attempt-01.json")) as f:
            self.assertNotEqual(json.load(f)["fixture"]["corrected_blob"], m.EDITED_BLOB)
        with open(os.path.join(m.ROOT, "src", "typescript.blood"), encoding="utf-8") as f:
            source = f.read()
        texts = {name: re.search(r'%s: \(str, str\) = \("(.*?)", "(.*?)"\)' % name, source).groups() for name in ("SIGNATURE", "COST", "REPAIR", "CORRECTION")}
        signature = texts["SIGNATURE"][1].replace(*texts["REPAIR"]).replace(*texts["CORRECTION"])
        self.assertEqual(m.EDITS, ((texts["SIGNATURE"][0], signature), texts["COST"]))

    def test_the_recorded_outcomes_are_those_of_every_prefix(self):
        theirs, ours = m.expectations()
        self.assertEqual([[sum(f["passed"] for f in s["files"][:n]) for n in m.SIZES] for s in (theirs, ours)], [[41, 151, 727], [187, 443, 1505]])
        for n, wrong in ((5, (201,) + v.SELECTIONS[5][1:]), (15, v.SELECTIONS[15][:2] + ("0" * 64,))):
            with mock.patch.dict(v.SELECTIONS, {n: wrong}), self.assertRaisesRegex(c.Stop, "not those of the workload's own %d" % n):
                m.expectations()

    def test_only_evidence_changes_the_three_lines_about_cpu_time(self):
        rows = lambda values: {"results": {"commands": [{"project": p, "test_files": n, "cpu_ns": {"median": x}} for (p, n), x in zip(m.COMMANDS, values)]}}
        without = m.judge(None)
        self.assertEqual([row["verdict"] for row in without], ["would fail"] * 4 + ["would pass", "would fail", "would pass"] + ["missing evidence"] * 3)
        # At the factor it is within, on both sides, and one nanosecond further it is not.
        for values, want in (((3, 2, 10**9, 2, 3, 10**9), ["would pass"] * 3), ((3 * 10**10, 2 * 10**10, 1, 2 * 10**10 - 1, 3 * 10**10 + 1, 1), ["would fail", "would fail", "would pass"]), ((3.0, 2.0, 1.5, 1.5, 3.5, 1.0), ["would fail", "would fail", "would pass"])):
            limits = m.judge(rows(values))
            self.assertEqual((limits[:7], [row["verdict"] for row in limits[7:]]), (without[:7], want))
            self.assertEqual([(row["measure"], row["limit"]) for row in limits], [(line[0], line[2]) for line in m.scripts.LINES])
        self.assertEqual(m.scripts.together([row["verdict"] for row in m.judge(rows((1,) * 6))]), "would fail")

    def test_the_median_is_the_mean_of_the_middle_two(self):
        cpu = {command: [k + n for n in (9, 1, 5, 3, 1000, 2)] for k, command in enumerate(m.COMMANDS)}
        attempts = [dict(p, user_cpu_ns=10**6 if p["warmup"] else cpu[p["project"], p["test_files"]][p["round"] - 1], system_cpu_ns=0, wall_ns=1) for p in m.plan()]
        found = m.results({"attempts": attempts})
        self.assertEqual([x["cpu_ns"]["median"] for x in found["commands"]], [k + 4 for k in range(6)])
        self.assertEqual([x["cpu_ns"]["count"] for x in found["commands"]], [6] * 6)
        self.assertEqual([r["cpu"] for r in found["ratios"]], [7 / 4, 8 / 5, 9 / 6])
        self.assertEqual([r["cpu_within_factor"] for r in found["ratios"]], [False, False, True])


# --- Starting one command ---------------------------------------------------------------------------------

class Starting(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = os.path.realpath(tmp.name)
        m.adopt_orphans()
        patch = mock.patch.object(m.Command, "require_declared", lambda *_: None)
        patch.start()
        self.addCleanup(patch.stop)

    def tearDown(self):
        # Another test would find it as its own. Nothing here runs for longer than this.
        self.assertFalse(m.children_left(5))

    def start(self, *args, places=()):
        self.command = m.Command({"project": "generated", "test_files": 5, "exit_status": None, "user_cpu_ns": None, "system_cpu_ns": None}, m.Interrupts(), list(places) or [os.path.realpath(c.NODE)])
        return self.command.start(list(args), self.work, self.work)

    def test_it_is_started_as_for_the_counts(self):
        with mock.patch.dict(os.environ, {"NODE_OPTIONS": "--no-such-option", "VITEST_X": "1"}):
            self.assertEqual(self.start("/usr/bin/env"), m.h.start(["/usr/bin/env"], self.work, self.work))
        self.assertGreater(self.command.attempt["user_cpu_ns"] + self.command.attempt["system_cpu_ns"], 0)
        self.assertEqual(self.start(m.h.NODE, "-e", m.h.CONNECT, "9")[1].strip(), "EPERM")

    def test_the_cpu_time_is_that_of_all_that_was_waited_for(self):
        work = "import resource, sys\nwhile resource.getrusage(resource.RUSAGE_SELF).ru_utime < 0.3: pass\n"
        self.start("/bin/sh", "-c", '"$1" -c "$2" & "$1" -c "$2"; wait', "sh", sys.executable, work)
        self.assertGreaterEqual(self.command.attempt["user_cpu_ns"], 6 * 10**8)

    def test_what_outlives_a_command_leaves_no_cpu_time(self):
        detached = "require('child_process').spawn(process.execPath, ['-e', 'setTimeout(() => {}, 3000)'], { detached: true, stdio: 'ignore' }).unref()"
        cases = [("in its group", ("/bin/sh", "-c", "sleep 30 &")), ("in a group of its own", (m.h.NODE, "-e", detached))]
        if platform.system() == "Linux":
            cases.append(("ended without being waited for", ("/bin/sh", "-c", "(sleep 0.1 &) ; sleep 0.5")))
        for name, args in cases:
            with self.subTest(name), self.assertRaises(m.Failed) as caught:
                self.start(*args)
            self.assertEqual((caught.exception.reason, self.command.attempt["user_cpu_ns"], self.command.attempt["exit_status"]), (m.OUTLIVED, None, 0))
            m.settle([os.path.realpath(c.NODE)], 10)

    def test_what_was_left_before_a_command_is_not_its_own(self):
        """As on Linux, where Git's maintenance after a commit had become a child of the tool, and had ended. A
        child of this process stands for an adopted one, so that this runs on every system."""
        with mock.patch.object(m, "adopts", lambda: True):
            ended = subprocess.Popen(["/bin/sh", "-c", "exit 0"])
            time.sleep(0.3)
            self.assertEqual(self.start("/bin/sh", "-c", "exit 0")[0], 0)
            self.assertIsNotNone(self.command.attempt["user_cpu_ns"])
            # One that still runs would share the machine with the command, which is not started.
            running = subprocess.Popen(["/bin/sleep", "1"])
            with self.assertRaises(m.StillRunning):
                self.start("/bin/sh", "-c", "exit 0")
            self.assertNotIn("started_at", self.command.attempt)
            with self.assertRaises(m.StillRunning):
                m.settle([], 0.1)
            m.settle([], 10)
            self.assertEqual([p.wait() for p in (ended, running)], [0, 0])  # Nothing is left to wait for.

    def test_what_a_command_leaves_shows_whether_it_runs_or_has_ended(self):
        really, left = subprocess.Popen, []

        def leaving(what):
            def popen(*args, **more):
                left.append(really(["/bin/sh", "-c", what]))
                return really(*args, **more)
            return popen
        for what in ("exit 0", "sleep 1"):
            with self.subTest(what), mock.patch.object(m, "adopts", lambda: True), mock.patch.object(m.subprocess, "Popen", leaving(what)), self.assertRaises(m.Failed) as caught:
                self.start("/bin/sleep", "0.3")
            self.assertEqual((caught.exception.reason, self.command.attempt["user_cpu_ns"]), (m.OUTLIVED, None))
        for p in left:
            p.wait()

    def test_a_command_that_hangs_is_ended_with_all_that_it_started(self):
        with mock.patch.object(m, "TIMEOUT_S", 0.5), self.assertRaises(m.Failed) as caught:
            self.start("/bin/sh", "-c", "echo $$ > group; sleep 30 & sleep 30")
        self.assertEqual((caught.exception.reason, self.command.attempt["user_cpu_ns"]), (m.TOO_LONG, None))
        with open(os.path.join(self.work, "group")) as f:
            group = int(f.read())
        for _ in range(100):
            if subprocess.run(["pgrep", "-g", str(group)], stdout=subprocess.DEVNULL).returncode == 1:
                return
            time.sleep(0.05)
        self.fail("something is still running")

    def test_a_command_over_the_limit_is_no_sample_when_the_timer_comes_too_late(self):
        class Late(threading.Thread):
            def __init__(self, *_):
                super().__init__(target=lambda: None)

            def cancel(self):
                pass
        with mock.patch.object(m, "TIMEOUT_S", 0.2), mock.patch.object(m.threading, "Timer", Late), self.assertRaises(m.Failed) as caught:
            self.start("/bin/sleep", "0.4")
        self.assertEqual((caught.exception.reason, self.command.attempt["user_cpu_ns"], self.command.attempt["exit_status"]), (m.TOO_LONG, None, None))

    def test_what_cannot_be_read_afterwards_is_null(self):
        def broken(*_):
            raise OSError
        for name, reason, cpu, load in (("conditions", m.UNREAD, True, True), ("busy_and_all_ticks", None, True, False), ("other_work", None, True, False)):
            with self.subTest(name), mock.patch.object(v, name, broken):
                try:
                    self.start("/bin/sh", "-c", "i=0; while [ $i -lt 20000 ]; do i=$((i+1)); done")
                    found = None
                except m.Failed as e:
                    found = e.reason
                a = self.command.attempt
                self.assertEqual((found, a["user_cpu_ns"] is not None, a["after"] is None, a["exit_status"]), (reason, cpu, name == "conditions", 0))
                self.assertEqual(a["other_cpu_percent"] is None or load, True)
        with mock.patch.object(m, "outlived", broken), self.assertRaises(m.Failed) as caught:
            self.start("/usr/bin/true")
        self.assertEqual((caught.exception.reason, self.command.attempt["user_cpu_ns"]), (m.OUTLIVED, None))

    def test_a_program_that_a_signal_ends(self):
        self.assertEqual(self.start("/bin/sh", "-c", "kill -9 $$")[0], 128 + 9)
        self.assertIsNotNone(self.command.attempt["user_cpu_ns"])

    def test_a_program_that_cannot_be_started_is_written_down(self):
        with self.assertRaises(OSError), mock.patch.object(m.subprocess, "Popen", side_effect=OSError):
            self.start("/usr/bin/true")
        a = self.command.attempt
        self.assertEqual((a["user_cpu_ns"], a["exit_status"], None in (a["started_at"], a["ended_at"], a["after"])), (None, None, False))

    def test_a_list_of_processes_that_cannot_be_read_is_not_an_empty_one(self):
        if platform.system() == "Darwin":
            with mock.patch.object(v, "output", lambda *_: None):
                self.assertTrue(m.outlived(2**22 + 1, [self.work]))

    def test_an_interrupt_is_told_once_and_waits_while_it_is_held(self):
        interrupts, seen = m.Interrupts(), []
        with self.assertRaises(KeyboardInterrupt):
            with interrupts:
                with interrupts:
                    interrupts.notice()
                    seen.append(1)
                seen.append(2)
        interrupts.notice()
        with interrupts:
            interrupts.notice()
        self.assertEqual(seen, [1, 2])

    def test_an_interrupt_comes_where_it_is_let_in(self):
        interrupts, seen = m.Interrupts(), []
        with interrupts:
            interrupts.notice()
            seen.append(1)
            with self.assertRaises(KeyboardInterrupt):
                with interrupts.let_in():
                    seen.append(2)
            interrupts.notice()
            seen.append(3)
        self.assertEqual(seen, [1, 3])


class Declared(unittest.TestCase):
    def test_another_command_than_the_declared_one_is_not_started(self):
        for project, args in (("generated", [m.h.NODE, "--test", "--experimental-test-coverage"]), ("element-web", [m.h.NODE, "node_modules/vitest/vitest.mjs", "run"])):
            command = m.Command({"project": project, "test_files": 5}, m.Interrupts(), [])
            with self.assertRaisesRegex(RuntimeError, "not the declared one"):
                command.start(args + ["a.test.ts"] * 5, "/", "/")


# --- The loop, without programs ------------------------------------------------------------------------------

class Pretend:
    """In place of Inputs. A command is only written down, with figures that mean nothing."""

    def __init__(self, session, **what):
        self.session, self.what, self.ran, self.places = session, what, 0, []

    def do(self, name):
        self.what.get(name, lambda: None)()

    def require_redline(self):
        self.do("before")

    def settle(self):
        self.do("settle")

    def require_all(self):
        self.do("after")

    def finish(self):
        self.do("last")

    def run(self, command):
        self.do("start")
        self.ran += 1
        a = command.attempt
        now = v.now()
        a.update(started_at=now, ended_at=v.now(), wall_ns=10**6 + self.ran, user_cpu_ns=self.ran, system_cpu_ns=0, exit_status=0, after=v.conditions())
        self.do("run")
        return copy.deepcopy(m.expected_rows(self.session, a["project"], a["test_files"]))


class Measuring(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        self.interrupts, self.gone = m.Interrupts(), False
        for patch in (mock.patch.object(m, "ROOT", self.root), mock.patch.object(m, "LOGS", os.path.join(self.root, "results", "part-c-logs")), mock.patch.dict(m.MACHINES, {"stand-in": MACHINE}),
                      mock.patch.object(v, "conditions", lambda: copy.deepcopy(CONDITIONS)), mock.patch.object(v, "wait_until_quiet", lambda *_: 0)):
            patch.start()
            self.addCleanup(patch.stop)

    def measure(self, **what):
        _, session = Small(DONE).session()
        created = v.now()
        session.update(attempts=[], state="in_progress", results=None, finished_at=None, final_sha256=None, created_at=created, session=created[:10] + "-stand-in-part-c-1", protocol=m.protocol(4))
        self.path = os.path.join(self.root, "results", "part-c", session["session"] + ".json")
        m.save(self.path, session, new=True)
        self.inputs = Pretend(session, **what)
        with open(os.devnull, "r" if self.gone else "w") as null, contextlib.redirect_stdout(null), contextlib.redirect_stderr(null):
            m.measure(session, self.path, self.inputs, self.interrupts)
        found, wrong = m.read(self.path)
        self.assertIsNone(wrong)
        return found["state"], found["void_reason"], len(found["attempts"])

    def at(self, number, what):
        """WHAT, at this call only."""
        count = [0]

        def call():
            count[0] += 1
            if count[0] == number:
                what()
        return call

    def fail(self, kind):
        def raise_():
            raise kind
        return raise_

    def test_a_complete_one(self):
        self.assertEqual(self.measure(), ("complete", None, 42))

    def test_a_terminal_that_is_gone_changes_nothing(self):
        self.gone = True
        self.assertEqual(self.measure(), ("complete", None, 42))
        os.remove(self.path)
        self.assertEqual(self.measure(after=self.at(2, self.fail(OSError("x")))), ("void", "command 2 failed", 2))

    def test_what_does_not_end_between_two_commands_ends_the_session(self):
        self.assertEqual(self.measure(settle=self.at(2, self.fail(m.StillRunning()))), ("void", m.LEFT % "before command 2", 1))

    def test_looking_at_the_files_counts_as_waiting(self):
        with mock.patch.object(v, "QUIET_WAIT_S", 0.2):
            self.assertEqual(self.measure(before=self.at(2, lambda: time.sleep(0.3))), ("void", m.BUSY % "before command 2", 1))
        self.assertEqual(self.inputs.ran, 1)

    def test_what_fails_before_a_command_leaves_no_attempt(self):
        for kind, reason in ((c.Stop("x"), m.CHANGED), (OSError("x"), m.BROKE), (RuntimeError("x"), m.BROKE), (m.StillRunning(), m.LEFT)):
            with self.subTest(kind):
                self.assertEqual(self.measure(start=self.at(3, self.fail(kind))), ("void", reason % "before command 3", 2))
                os.remove(self.path)

    def test_what_fails_after_a_command_is_its_failure(self):
        for name, kind, failure in (("run", c.Stop("x"), m.TESTS), ("run", OSError("x"), m.TOOL), ("after", c.Stop("x"), m.INPUTS), ("after", OSError("x"), m.TOOL)):
            with self.subTest(name, kind=kind):
                self.assertEqual(self.measure(**{name: self.at(3, self.fail(kind))}), ("void", "command 3 failed", 3))
                self.assertEqual(m.read(self.path)[0]["attempts"][-1]["failure"], failure)
                shutil.rmtree(os.path.join(self.root, "results"))

    def test_the_last_look(self):
        for kind, reason in ((c.Stop("x"), m.CHANGED), (OSError("x"), m.BROKE)):
            self.assertEqual(self.measure(last=self.fail(kind)), ("void", reason % "after the last command", 42))
            os.remove(self.path)
        self.assertEqual(self.measure(last=lambda: self.interrupts.notice()), ("void", m.INTERRUPTED % "after the last command", 42))

    def test_an_interrupt_at_any_moment_leaves_a_sound_void_session(self):
        really = m.save
        for number, want in ((2, ("void", m.INTERRUPTED % "before command 2", 1)), (3, ("void", m.INTERRUPTED % "before command 3", 2))):
            # While it is written: the first time is the plan's.
            asked = self.at(number, lambda: self.interrupts.notice())
            with self.subTest(number), mock.patch.object(m, "save", lambda *args, **more: (asked(), really(*args, **more))[1]):
                self.interrupts = m.Interrupts()
                self.assertEqual(self.measure(), want)
                os.remove(self.path)
        self.interrupts = m.Interrupts()
        self.assertEqual(self.measure(after=self.at(2, lambda: self.interrupts.notice())), ("void", "command 2 was interrupted", 2))

    def test_a_file_that_cannot_be_written_never_ends_as_complete(self):
        really = m.save
        for number, want in ((3, ("void", m.BROKE % "before command 3", 2)), (44, ("void", m.BROKE % "after the last command", 42))):
            broken = self.at(number, self.fail(OSError("disk full")))
            with self.subTest(number), mock.patch.object(m, "save", lambda *args, **more: (broken(), really(*args, **more))[1]):
                self.assertEqual(self.measure(), want)
                shutil.rmtree(os.path.join(self.root, "results"))

    def test_after_the_session_also_what_is_above_the_copies(self):
        inputs, order = m.Inputs.__new__(m.Inputs), []
        inputs.work, inputs.record = os.path.join(self.root, "w"), mock.Mock(finish=lambda: order.append("record"))
        os.mkdir(inputs.work)
        with mock.patch.object(m.scripts, "require_alone", lambda place: order.append(os.path.relpath(place, self.root))):
            inputs.finish()
        self.assertEqual(order, ["record", os.path.join("w", "element-web")])


class Writing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.realpath(tmp.name)
        self.victim, self.home = os.path.join(self.root, "victim"), os.path.join(self.root, "results", "part-c")
        t.write(self.victim, "mine")
        os.makedirs(self.home)
        for patch in (mock.patch.object(m, "ROOT", self.root), mock.patch.object(m, "LOGS", os.path.join(self.root, "results", "part-c-logs"))):
            patch.start()
            self.addCleanup(patch.stop)

    def tearDown(self):
        self.assertEqual(t.known_errors.read(self.victim), "mine")

    def test_nothing_is_written_through_a_link(self):
        path = os.path.join(self.home, "a.json")
        for at in (path, path + ".new"):
            os.symlink(self.victim, at)
        with self.assertRaisesRegex(c.Stop, "a is there already"):
            m.save(path, {}, new=True)
        self.assertTrue(os.path.islink(path))
        m.save(path, {})
        self.assertEqual((os.path.islink(path), os.stat(path).st_mode & 0o777, sorted(os.listdir(self.home))), (False, 0o644, ["a.json", "a.json.new"]))
        with self.assertRaisesRegex(c.Stop, "a is there already"):
            m.save(path, {"another": 1}, new=True)
        self.assertEqual(t.known_errors.read(path), "{}\n")

    def test_a_directory_that_is_a_link_is_refused(self):
        elsewhere = os.path.join(self.root, "elsewhere")
        os.mkdir(elsewhere)
        for at in ("results/part-c", "results"):
            shutil.rmtree(os.path.join(self.root, at))
            os.symlink(elsewhere, os.path.join(self.root, at))
            with self.subTest(at), self.assertRaisesRegex(c.Stop, "^%s is not a directory of its own" % at):
                m.save(os.path.join(self.home, "a.json"), {})
            os.remove(os.path.join(self.root, at))
            os.makedirs(self.home)
        self.assertEqual(os.listdir(elsewhere), [])

    def test_a_log_replaces_nothing(self):
        os.makedirs(m.LOGS)
        os.symlink(self.victim, os.path.join(m.LOGS, "x-01.log"))
        with open(os.devnull, "w") as null, contextlib.redirect_stderr(null):
            m.log({"session": "x"}, 1, "text")
        m.log({"session": "x"}, 2, "text")
        self.assertEqual(t.known_errors.read(os.path.join(m.LOGS, "x-02.log")), "text")

    def test_only_a_regular_file_is_read(self):
        path = os.path.join(self.home, "a.json")
        os.mkfifo(path)
        self.assertEqual(m.read(path), (None, "it is not a regular file"))
        os.remove(path)
        os.symlink(self.victim, path)
        self.assertEqual(m.read(path), (None, "it cannot be read: OSError"))
        os.remove(path)
        os.mkdir(path)
        self.assertIsNone(m.read(path)[0])


# --- Whole sessions -----------------------------------------------------------------------------------------

class Whole(Real):
    def test_a_complete_session(self):
        at = Small(DONE)
        path, session = at.session()
        self.assertEqual((session["state"], session["void_reason"], len(session["attempts"]), session["earlier_sessions"]), ("complete", None, 42, []))
        self.assertEqual(at.commands(), 42)
        looks = [line.split() for line in t.known_errors.read(os.path.join(at.place, "looks")).splitlines()]
        for n, (p, (vitest, cache, edited, home, done, planned)) in enumerate(zip(m.plan(), looks)):
            theirs = "yes" if p["project"] == "element-web" else "no"
            # No cache and an empty home for each. The whole plan was on disk before the first one, and then every attempt.
            self.assertEqual((vitest, cache, edited, home, int(done), int(planned)), (theirs, "no", "no" if theirs == "yes" else "yes", "0", n, 42 + n))
        names = set(t.known_errors.read(os.path.join(at.place, "names")).split())
        self.assertLessEqual(names, {"AT", "CI", "HOME", "LC_ALL", "NO_COLOR", "PATH", "REDLINE_OUTCOMES", "TMPDIR", "TZ", "PWD", "OLDPWD", "SHLVL", "_", "__CF_USER_TEXT_ENCODING", "LC_CTYPE", "CPATH", "LIBRARY_PATH", "MANPATH", "SDKROOT"})
        for a in session["attempts"]:
            self.assertEqual((a["state"], a["exit_status"], len(a["outcomes"])), ("completed", 0, a["test_files"]))
            self.assertGreater(a["user_cpu_ns"] + a["system_cpu_ns"], 0)
        self.assertNotIn(at.place, json.dumps(session))
        self.assertNotIn("/var/tmp", json.dumps(session))
        for name, sha256 in session["provenance"]["files"].items():
            self.assertEqual(t.sha256(at.at(name)), sha256)
        # While it ran, no time was shown.
        progress = SAID.stdout[SAID.stdout.index("42 commands."):SAID.stdout.index("### ")]
        self.assertEqual((progress.count(", done"), "CPU" in progress), (42, False))
        self.assertFalse([n for n in os.listdir("/var/tmp") if n.startswith("redline") and os.path.exists(os.path.join("/var/tmp", n, "generated", "worktrees")) and at.place in n])

    def test_it_can_be_checked_shown_published_and_evaluated_and_is_not_repeated(self):
        def check(at, _):
            path, session = at.session()
            for args, why in ((("check", path), "ok, complete\n$"), (("check",), "no session is published"), (("import", path), "(?m)^imported "), (("check",), "ok, complete\n$")):
                done = at.timing(*args)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertRegex(done.stdout, why)
                self.assertNotIn("says nothing", done.stdout)
            self.assertIn("is there already", at.timing("import", path).stderr)
            shown = at.timing("report", path).stdout
            self.assertIn("Whether it may decide is what `evaluate` says.", shown)
            self.assertEqual((shown.count("| completed |"), shown.count("| warmup |")), (42, 6))
            done = at.timing("evaluate", path)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn("**in evaluation mode**. This enforces nothing", done.stdout)
            self.assertNotIn("missing evidence", done.stdout)
            self.assertEqual(done.stdout.count("| CPU time of "), 3)
            # A calibration still has no evidence, whatever is published.
            at.hook()
            done = at.python("calibration/calibrate.py", "count")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(done.stdout.count("**missing evidence**"), 3)
            # Not even when the local file is gone: the published one counts too.
            os.remove(path)
            at.commit()
            at.hook()
            done = at.run()
            self.assertEqual((done.returncode, at.commands(), at.sessions()), (1, 0, []))
            self.assertIn("a complete session is not repeated", done.stderr)
        self.each([None], check, DONE)

    def test_a_change_that_only_the_last_look_finds(self):
        def check(at, _):
            # The installed packages that the copy was made from.
            at.hook(tests=(1, "echo x >> .toolchain/calibration/element-web/node_modules/.pnpm/dep@1/node_modules/dep/unread.js"))
            done = at.run()
            path, session = at.session()
            self.assertEqual((done.returncode, session["state"], session["void_reason"], len(session["attempts"]), session["results"]), (1, "void", "something that the commands use had changed after the last command", 42, None))
            self.assertEqual(at.timing("check", path).returncode, 0)
            self.assertIn("not evidence: the session is void", at.timing("evaluate", path).stderr)
        self.each([None], check)


class Void(Real):
    """What goes wrong during a session. What ran is kept, nothing is made up, and the next one names it."""

    KILL = 'kill -%s $(cat "$PWD/../pid"); sleep 5'
    WRONG = "printf '%s' > ../other-tests"

    def test_every_way_to_end_early(self):
        copy_ = t.Counting.COPY
        failed, interrupted = "command 2 failed", "command 2 was interrupted"
        cases = [
            # (when, what happens, the reason, attempts, the last one's failure, whether its CPU time is known)
            ("command", self.WRONG % "a failed test", failed, 2, m.TESTS, True), ("command", self.WRONG % "another test of the same number", failed, 2, m.OUTCOMES, True),
            ("command", "kill -9 $PPID; sleep 5", failed, 2, m.OUTLIVED, False), ("command", "sleep 30 >/dev/null 2>&1 &", failed, 2, m.OUTLIVED, False),
            ("command", copy_ + "echo x >> node_modules/.pnpm/dep@1/node_modules/dep/unread.js", failed, 2, m.INPUTS, True),
            ("command", copy_ + "echo x >> generated/worktrees/w/src/b.ts", failed, 2, m.INPUTS, True),
            ("command", "echo x >> src/main.blood", failed, 2, m.INPUTS, True), ("command", "echo '# x' >> validation/timing.py", failed, 2, m.INPUTS, True),
            ("command", "echo '# x' >> build/generate-project", failed, 2, m.INPUTS, True), ("command", "echo x > .toolchain/node-24.24.0/more", failed, 2, m.INPUTS, True),
            ("command", copy_ + "echo '{}' > package.json", failed, 2, m.INPUTS, True), ("command", "touch ../lost", failed, 2, m.UNREAD, True), ("wait", "touch ../lost", "the tool failed before command 2", 1, None, True),
            ("command", "touch ../battery", "command 2 did not keep to the conditions", 2, None, True),
            ("command", self.KILL % "INT", interrupted, 2, None, False), ("command", self.KILL % "TERM", interrupted, 2, None, False), ("command", self.KILL % "HUP", interrupted, 2, None, False),
            ("wait", 'kill -TERM $(cat ../pid); sleep 1', "interrupted before command 2", 1, None, True), ("wait", "touch ../battery", "power conditions changed before command 2", 1, None, True),
            ("wait", "touch ../busy", "the machine did not become quiet before command 2", 1, None, True), ("wait", "echo x >> src/main.blood", "something that the commands use had changed before command 2", 1, None, True),
            ("wait", "git -c user.name=t -c user.email=t@example.invalid commit -q --allow-empty -m next", "something that the commands use had changed before command 2", 1, None, True),
        ]

        def check(at, case):
            when, what, reason, attempts, failure, cpu = case
            if when == "wait":
                at.when("wait-2", what)
                at.hook()
            else:
                # element-web's copy is known by its lockfile, and the generated project is beside it.
                at.hook(tests=(2, what.replace("while ! [ -e pnpm-lock.yaml ]", "while ! [ -e element-web ] || ! [ -e generated ]").replace("done; echo x >> node_modules", "done; echo x >> element-web/node_modules")))
            done = at.run()
            self.assertEqual(done.returncode, 130 if "interrupted" in reason else 1, done.stdout + done.stderr)
            self.assertNotIn("Traceback", done.stderr)
            path, session = at.session()
            self.assertEqual((session["state"], session["void_reason"], len(session["attempts"]), session["results"], at.commands()), ("void", reason, attempts, None, attempts), done.stdout + done.stderr)
            last = session["attempts"][-1]
            self.assertEqual((last["failure"], last["user_cpu_ns"] is not None), (failure, cpu))
            self.assertEqual(len(session["plan"]), 42)
            self.assertNotIn(at.place, json.dumps(session))
            # Sound, shown without a figure, no evidence, and published as void.
            checked = at.timing("check", path)
            self.assertEqual((checked.returncode, "ok, void: " + reason in checked.stdout), (0, True), checked.stdout)
            shown = at.timing("report", path).stdout
            self.assertEqual(("VOID: %s." % reason in shown, "Medians" in shown, "**It decides nothing.**" in shown, "`evaluate`" in shown), (True, False, True, False))
            refused = at.timing("evaluate", path)
            self.assertEqual((refused.returncode, "not evidence: the session is void: " + reason in refused.stderr), (1, True))
            self.assertEqual(at.timing("import", path).returncode, 0)
        self.each(cases, check)

    def test_what_is_left_before_a_command_is_waited_for_and_not_blamed_on_it(self):
        """On Linux it becomes a child of the tool, by the preparation or between two commands."""
        def check(at, _):
            leave = "(sleep 0.4 >/dev/null 2>&1 &)"
            at.when("wait-2", leave)
            at.hook(generate=(1, leave), build=(3, leave), tests=(3, self.WRONG % "a failed test"))
            self.assertEqual(at.run().returncode, 1)
            _, session = at.session()
            self.assertEqual([(a["state"], a["failure"]) for a in session["attempts"]], [("completed", None)] * 2 + [("failed", m.TESTS)])
        self.each([None], check)

    def test_the_next_session_names_the_ones_before_and_none_can_be_left_out(self):
        def check(at, _):
            for number, what in ((1, self.KILL % "KILL"), (2, self.WRONG % "a failed test")):
                at.hook(tests=(2, what))
                self.assertNotEqual(at.run().returncode, 0)
            first, cut_off = at.session(1)
            # The tool itself was killed, so nobody could say more.
            self.assertEqual((cut_off["state"], len(cut_off["attempts"]), cut_off["finished_at"]), ("in_progress", 1, None))
            self.assertIn("ok, in_progress", at.timing("check", first).stdout)
            self.assertIn("not evidence: the session is incomplete", at.timing("evaluate", first).stderr)
            path, second = at.session(2)
            self.assertEqual(second["earlier_sessions"], [cut_off["session"]])
            self.assertEqual(at.timing("import", path).returncode, 0)
            missing = at.timing("check")
            self.assertEqual((missing.returncode, "the earlier session %s is not published" % cut_off["session"] in missing.stdout), (1, True))
            self.assertEqual(at.timing("import", first).returncode, 0)
            self.assertEqual(at.start(["make", "check-part-c"]).returncode, 0)
            # A file that nobody can read could be a complete session.
            t.write(first, "{")
            os.remove(os.path.join(at.place, "hook.json"))
            t.write(os.path.join(at.place, "other-tests"), "")
            at.commit()
            at.hook()
            refused = at.run()
            self.assertEqual((refused.returncode, at.commands()), (1, 0))
            self.assertIn("is not sound, so whether it is a complete session is not known", refused.stderr)
        self.each([None], check)


class LinuxPower(unittest.TestCase):
    """What Redline's doctor says about power counts here as in a validation set, without an operator's word."""
    HOST = dict(t.HOST, os="linux", architecture="x86_64", cpu_model="Intel(R) Core(TM) i5-6200U CPU @ 2.30GHz", power_source="ac", power_mode="normal")
    STATE = dict(CONDITIONS, linux_power=LINUX)

    def machine(self, **power):
        return {"label": "thinkpad", "host": dict(self.HOST, **power), "model": None, "virtual": False, "container": False, "shared_ci": False, "mains_stated_by_operator": False, "note": None}

    def test_the_machine(self):
        self.assertEqual(m.machine_problems("thinkpad", self.machine()), [])
        for power, why in (({"power_source": None}, "its power source is unknown"), ({"power_source": "battery"}, "it is on battery"), ({"power_mode": None}, "whether it is in a low power mode is unknown"),
                           ({"power_mode": "low_power"}, "it is in low power mode"), ({"power_mode": "powersave"}, "its power mode is not a known one")):
            self.assertEqual(m.machine_problems("thinkpad", self.machine(**power)), [why])

    def test_the_first_command(self):
        a = {"number": 1, "waited_s": 0.0, "started_at": "2026-01-01T00:00:00.0Z", "ended_at": "2026-01-01T00:00:01.0Z", "checked_at": "2026-01-01T00:00:01.0Z", "wall_ns": 10**9, "user_cpu_ns": 1, "system_cpu_ns": 1, "before": self.STATE, "after": self.STATE}

        def found(attempt, **power):
            return m.condition_problems({"machine": self.machine(**power), "protocol": m.protocol(4), "created_at": "2026-01-01T00:00:00.0Z", "attempts": [attempt]}, attempt)
        self.assertEqual(found(a), [])
        self.assertEqual(found(a, power_mode="high_power"), ["before it ran: `redline doctor` saw another power mode"])
        self.assertEqual(found(a, power_source=None), ["before it ran: `redline doctor` saw another power source"])
        unreadable = dict(self.STATE, linux_power=dict(LINUX, platform_profile_unreadable=True))
        self.assertEqual(found(dict(a, after=unreadable)), ["after it ran: the power mode does not follow from Linux's settings"])


class Refused(Real):
    def test_nothing_starts_where_no_session_can_come_from(self):
        cases = [
            ("echo x >> src/main.blood", {}, "changes that are not committed"), ("git update-index --assume-unchanged src/main.blood; echo x >> src/main.blood", {}, "changes that are not committed"),
            ("echo x > src/hidden.blood", {}, "changes that are not committed"), ("git update-index --assume-unchanged calibration/held_out.py; echo '# x' >> calibration/held_out.py", {}, "not the commit's"),
            ("echo '# x' >> validation/timing.py", {}, "not the commit's"), ("rm build/built-from.json", {}, "use `make part-c-session`"), ("make -s build BLOOD=.toolchain/blood-0.0.22/blood", {}, "use `make part-c-session`"),
            ("true", {"CI": "1"}, "it is a CI machine"), ("true", {"machine": "mac-m4"}, "it is not mac-m4: other "), ("true", {"machine": "thinkpad"}, "it is not thinkpad: other "),
            ("touch ../virtual", {}, "it is a virtual machine"), ("touch ../battery", {}, "it is on battery"),
            # There each has its own reader of the power.
            *[("touch ../battery", {}, "`redline doctor` saw another power source")] * (t.HOST["os"] == "linux"),
            ("echo x >> .toolchain/calibration/element-web/node_modules/.pnpm/dep@1/node_modules/dep/unread.js", {}, "not the pinned ones"), ("rm -r .toolchain/calibration/element-web*", {}, "element-web is not installed"),
        ]

        def check(at, case):
            command, more, why = case
            at.hook()
            at.shell(command)
            done = at.run(**more)
            self.assertEqual((done.returncode, at.commands(), at.sessions()), (1, 0, []), done.stdout)
            self.assertIn(why, done.stderr)
            self.assertNotIn("Traceback", done.stderr)
        self.each(cases, check)

    def test_a_project_that_changes_while_it_is_prepared_starts_nothing(self):
        work = '"$AT/../../../%s"'
        ours, theirs = "the generated project", "the copy of element-web is not what was verified"
        cases = [
            # When element-web's last package is built, both projects are there.
            ({"build": (3, "echo changed >> " + work % "generated/worktrees/w/src/b.ts")}, ours), ({"build": (3, "echo changed >> " + work % "generated/repo/src/b.ts")}, ours),
            ({"build": (3, "echo '{}' > " + work % "generated/worktrees/package.json")}, ours), ({"build": (3, "echo x > " + work % "generated/node_modules/dep/more.js")}, ours),
            ({"build": (3, "ln -s /tmp " + work % "generated/worktrees/w/more")}, ours), ({"build": (3, "echo '{}' > " + work % "package.json")}, "package.json, which could change what the tests load"),
            ({"build": (3, "echo changed >> " + work % "element-web/node_modules/.pnpm/dep@1/node_modules/dep/unread.js")}, theirs), ({"build": (3, "echo changed >> " + work % "element-web/apps/web/src/a.ts")}, theirs),
            # The generator's word is not enough.
            ({"generate": (1, 'mkdir -p "$AT/generated/node_modules/more"; echo x > "$AT/generated/node_modules/more/index.js"')}, "the generated project's packages are not the pinned ones"),
            ({"generate": (1, 'mkdir -p "$AT/generated"; echo "{}" > "$AT/generated/package.json"')}, "not what its commit and the workload's edit make: package.json"),
            ({"generate": (1, 'mkdir -p "$AT/generated"; ln -s /tmp "$AT/generated/gitconfig"')}, "not what its commit and the workload's edit make: gitconfig"),
        ]

        def check(at, case):
            hooks, why = case
            at.hook(**hooks)
            done = at.run()
            self.assertEqual((done.returncode, at.commands(), at.sessions()), (1, 0, []), done.stdout)
            self.assertIn(why, done.stderr)
            self.assertNotIn("Traceback", done.stderr)
        self.each(cases, check)

    def test_pins_that_are_not_what_is_here_start_nothing(self):
        change = lambda old, new, path: "sed -i.bak 's/%s/%s/' %s && rm %s.bak" % (old, new, path, path)
        cases = [
            (change('^PACKAGES = "[0-9a-f]*"', 'PACKAGES = "%s"' % ("2" * 64), "validation/validate.py"), "the generated project or its packages are not the pinned ones"),
            (change('^COMMIT = "[0-9a-f]*"', 'COMMIT = "%s"' % ("2" * 40), "validation/validate.py"), "the generated project or its packages are not the pinned ones"),
            (change("[0-9a-f]\\{64\\}", "0" * 64, "src/toolchain.blood"), "the tools are not the ones that are pinned"), ("sed -i.bak 's/macos_/other_/; s/linux_/other_/' src/toolchain.blood && rm src/toolchain.blood.bak", "does not pin the tools for this system"),
        ]

        def check(at, case):
            command, why = case
            at.shell(command)
            self.assertEqual(at.start(["make", "noted-build"]).returncode, 0)
            at.commit()
            at.hook()
            done = at.run()
            self.assertEqual((done.returncode, at.commands(), at.sessions(), os.path.exists(os.path.join(at.place, "count-build"))), (1, 0, [], False), done.stdout)
            self.assertIn(why, done.stderr)
        self.each(cases, check)

    def test_a_place_for_the_result_that_leads_elsewhere(self):
        def check(at, name):
            at.shell("mkdir -p results validation ../elsewhere && ln -s \"$PWD/../elsewhere\" " + name)
            if name.startswith("validation"):  # Git ignores results.
                at.commit()
            at.hook()
            done = at.run()
            self.assertEqual((done.returncode, at.commands(), os.listdir(os.path.join(at.place, "elsewhere"))), (1, 0, []))
            self.assertIn("%s is not a directory of its own" % name, done.stderr)
        self.each(["results/part-c", "results/part-c-logs", "validation/part-c"], check)

    def test_outcomes_that_are_not_the_workloads_start_nothing(self):
        def check(at, case):
            path, old, new, why = case
            with open(at.at(path)) as f:
                text = f.read()
            self.assertIn(old, text)
            t.write(at.at(path), text.replace(old, new))
            at.commit()
            at.hook()
            done = at.run()
            self.assertEqual((done.returncode, at.commands(), at.sessions()), (1, 0, []), done.stdout)
            self.assertIn(why, done.stderr)
        self.each([("validation/validate.py", "    15: (15, 15", "    15: (16, 15", "not those of the workload's own 15 test files"), ("validation/timing.py", "tagWeight + ", "tagWeight  + ", "the edited module is not the workload's")], check)


# --- Reading a session ----------------------------------------------------------------------------------------

def sealed(session):
    """With digests that fit again, as whoever changes a session on purpose would leave it."""
    for a, sha256 in zip(session["attempts"], m.digests(session)):
        a["sha256"] = sha256
    session["final_sha256"] = m.final_digest(session) if session["state"] != "in_progress" else None
    return session


def moved(stamp, seconds):
    return (v.moment(stamp) + v.datetime.timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def next_one(session, **changes):
    """Another session of the same, after it, and sound by itself."""
    again, days = copy.deepcopy(session), 86400
    for a in again["attempts"]:
        a.update({k: moved(a[k], days) for k in ("started_at", "ended_at", "checked_at")}, wall_ns=a["wall_ns"] + 1)
    created = moved(session["created_at"], days)
    again.update(created_at=created, finished_at=moved(session["finished_at"], days), earlier_sessions=session["earlier_sessions"] + [session["session"]], session="%s-stand-in-part-c-%d" % (created[:10], m.number_of(session["session"]) + 1), results=m.results(again))
    again.update(changes)
    return sealed(again)


def shifted(session, number, seconds):
    """Every time from the start of a command on, later by so much."""
    later = lambda stamp: moved(stamp, seconds)
    for a in session["attempts"][number - 1:]:
        a.update({k: later(a[k]) for k in ("started_at", "ended_at", "checked_at")})
    session["finished_at"] = later(session["finished_at"])


class Tampered(Real):
    def test_a_session_that_does_not_hold_together(self):
        at = Small(DONE)
        path, whole = at.session()

        def attempt(n, **changes):
            return lambda s: s["attempts"][n - 1].update(changes)

        def results(s):
            s["results"] = m.results(s)

        def faster(s):
            for a in s["attempts"]:
                if a["project"] == "element-web":
                    a["user_cpu_ns"] += 1000
        def longer(s):
            last = s["attempts"][-1]
            last.update(wall_ns=last["wall_ns"] + 601 * 10**9, ended_at=moved(last["ended_at"], 601), checked_at=moved(last["checked_at"], 601))
            s.update(finished_at=moved(s["finished_at"], 601), results=m.results(s))
        roots = lambda *names: lambda s: s["provenance"]["projects"][0]["installed"].update(roots=list(names))
        ended, unknown = "how it ended is not what was recorded", "does not say how it ended"
        edited = [  # Without new digests.
            (lambda s: s.update(state="void", void_reason="interrupted after the last command", results=None), ended), (lambda s: s.update(state="void", void_reason="interrupted after the last command", results=None, final_sha256=None), ended),
            (lambda s: s.update(state="in_progress", finished_at=None, results=None), unknown), (lambda s: s.update(state="in_progress", finished_at=None, results=None, final_sha256=None), unknown),
            (lambda s: s.update(finished_at=moved(s["finished_at"], 1)), ended), (lambda s: s.update(final_sha256=None), ended), (lambda s: (s["attempts"].pop(), s.update(state="in_progress", finished_at=None, results=None)), ended),
            (attempt(9, user_cpu_ns=1), "not what was recorded"), (lambda s: s["provenance"]["source"].update(commit="0" * 40), "not what was recorded"), (faster, "not what was recorded"),
            (lambda s: s["inputs"]["element-web"].update(sha256="0" * 64), "not what was recorded"),
        ]
        forged = [  # With them.
            (longer, "command 42: it did not finish within the time limit"), (attempt(9, after=None), "did not complete"), (lambda s: s.update(state="in_progress", finished_at=None, results=None), unknown),
            (lambda s: (attempt(42, state="failed", failure=m.TOO_LONG, user_cpu_ns=None, system_cpu_ns=None, exit_status=None, outcomes=None)(s), s.update(state="void", void_reason="command 42 failed", results=None)), "does not follow from what it recorded"),
            (roots("packages/a/node_modules", "node_modules"), "installed contradicts itself"), (roots("node_modules", "node_modules"), "installed contradicts itself"), (roots("a/node_modules/b/node_modules", "node_modules"), "installed contradicts itself"), (roots("a", "node_modules"), "installed contradicts itself"),
            (faster, "results do not follow from its samples"), (lambda s: s["results"]["ratios"][0].update(cpu=1.0, cpu_within_factor=True), "results do not follow"), (lambda s: s["results"]["commands"][0]["cpu_ns"].update(count=6.0), "results do not follow"),
            (lambda s: s.update(results=None), "results do not follow"), (lambda s: s["attempts"].pop(), "state does not follow from its commands"), (lambda s: s["attempts"].pop(3), "did not follow the plan"),
            (lambda s: s["attempts"].insert(3, s["attempts"][4]), "did not follow the plan"), (lambda s: s["plan"].reverse(), "not the one in the protocol"), (lambda s: s["plan"][0].update(warmup=1), "not an allowed value"),
            (lambda s: s["protocol"].update(quiet_below_load=99), "not the one in the protocol"), (lambda s: s["protocol"].update(measured_rounds=5), "not the one in the protocol"), (lambda s: s["protocol"]["commands"][0]["arguments"].append("--coverage"), "not the one in the protocol"),
            (attempt(9, user_cpu_ns=None, system_cpu_ns=None), "did not complete"), (attempt(9, system_cpu_ns=None), "times are incomplete"), (attempt(9, user_cpu_ns=0, system_cpu_ns=0), "did not complete"), (attempt(9, exit_status=1), "did not complete"),
            (attempt(9, wall_ns=0), "times are incomplete"), (attempt(9, user_cpu_ns=10**15), "more CPU time than there was"), (attempt(9, wall_ns=10**11), "do not fit its duration"),
            (attempt(9, outcomes=None), "did not do what is recorded"), (lambda s: s["attempts"][8]["outcomes"][0].update(outcomes_sha256="0" * 64), "did not do what is recorded"),
            (lambda s: s["attempts"][8]["outcomes"][0].update(passed=2), "did not do what is recorded"), (lambda s: s["attempts"][8]["outcomes"].reverse(), "ran other test files"),
            (lambda s: s["attempts"][8]["before"].update(load_average=1.0), "started on a busy machine"), (lambda s: s["attempts"][8]["before"].update(power_source="battery"), "on battery"), (lambda s: s["attempts"][8]["after"].update(power_mode="low_power"), "low power mode"),
            (lambda s: s["attempts"][8]["after"].update(power_source=None), "power source is unknown"), (lambda s: s["attempts"][8]["after"].update(power_mode="eco"), "not a known one"),
            (attempt(9, waited_s=601.5), "waited longer"), (lambda s: shifted(s, 9, 60), "is not the time it waited"), (attempt(9, started_at=whole["attempts"][7]["started_at"]), "one after another"), (attempt(9, checked_at="2026-02-30T00:00:00.0Z"), "one after another"),
            (lambda s: s["attempts"][8].update({k: s["attempts"][7][k] for k in ("wall_ns", "user_cpu_ns", "system_cpu_ns")}), "exactly the same times"),
            (attempt(9, state="failed", failure=m.TESTS), "went on after"), (attempt(42, state="failed", failure=m.TESTS), "does not follow from what it recorded"), (attempt(42, state="failed", failure="x"), "not an allowed value"),
            (lambda s: s.update(state="void", void_reason="command 42 failed", results=None), "void does not follow"), (lambda s: s.update(state="void", void_reason="the machine did not become quiet after the last command", results=None), "void does not follow"),
            (lambda s: s.update(state="in_progress", results=None), "state contradicts itself"), (lambda s: s.update(void_reason="x"), "state contradicts itself"),
            (lambda s: s["machine"].update(label="mac-m4"), "not an acceptable machine"), (lambda s: s["machine"].update(virtual=True), "it is a virtual machine"), (lambda s: s["machine"].update(virtual=None), "not known whether it is a virtual"), (lambda s: s["machine"].update(shared_ci=True), "CI machine"),
            (lambda s: s["machine"]["host"].update(logical_cpus=8), "other logical_cpus"), (lambda s: s["machine"].update(note="mine"), "not from a declared machine"), (lambda s: s["machine"].update(mains_stated_by_operator=True), "not from a declared machine"),
            (lambda s: s["provenance"]["source"].update(changed_files=True), "changes that are not in the recorded commit"), (lambda s: s["provenance"]["build"]["compiler"].update(overridden=True), "compiler that it pins"),
            (lambda s: s["provenance"].update(build=None), "expected fields"), (lambda s: s["provenance"]["files"].pop("validation/timing.py"), "expected fields"), (lambda s: s["provenance"]["tools"]["node"].update(version="25.0.0"), "not the pinned ones"),
            (lambda s: s["provenance"]["projects"][0].update(installed=None), "about a project is incomplete"), (lambda s: s["provenance"]["projects"][0]["installed"].update(basis="observed"), "not an allowed value"),
            (lambda s: s["provenance"]["projects"][0]["installed"].update(platform=next(name for name in c.PLATFORMS if name != t.HERE)), "another platform"), (lambda s: s["provenance"]["projects"].reverse(), "intended ones in their order"),
            (lambda s: s["selections"][1].update(commit="0" * 40), "about another commit"), (lambda s: s["selections"][0]["files"].reverse(), "not the selected ones"), (lambda s: s["selections"][0]["paths_sha256"].update({"5": "0" * 64}), "not the selected ones"),
            (lambda s: s["earlier_sessions"].append(s["session"]), "does not name every earlier one"), (lambda s: s.update(created_at="2026-01-01T00:00:00Z"), "name does not follow"), (lambda s: s.update(more=1), "expected fields"), (lambda s: s.update(schema="redline.part-c-times/2"), "the schema is not"),
            (lambda s: s["provenance"]["projects"][1]["config"][0].update(path="/Users/x"), "not an allowed value"),
        ]
        self.assertEqual(sealed(copy.deepcopy(whole)), whole)
        with tempfile.TemporaryDirectory() as tmp:
            paths, name = [], os.path.basename(path)
            for n, (change, _) in enumerate(edited + forged):
                session = copy.deepcopy(whole)
                change(session)
                paths.append(os.path.join(tmp, str(n), name))
                t.write(paths[-1], json.dumps(session if n < len(edited) else sealed(session)))
            other = {"half": t.known_errors.read(path)[:-9], "twice": t.known_errors.read(path).replace("{", '{"state": "void",', 1), "list": "[]", "deep": "[" * 10**5}
            for key, text in other.items():
                paths.append(os.path.join(tmp, key, name))
                t.write(paths[-1], text)
            paths.append(os.path.join(tmp, "renamed", name.replace("-part-c-1", "-part-c-2")))
            t.write(paths[-1], t.known_errors.read(path))
            for number in ("9999", "999999999"):
                huge = dict(copy.deepcopy(whole), session=whole["session"][:-1] + number)
                paths.append(os.path.join(tmp, huge["session"] + ".json"))
                t.write(paths[-1], json.dumps(sealed(huge)))
            done = at.timing("check", *paths)
            said = [line for line in done.stdout.splitlines() if not line.startswith("  ")]
            self.assertEqual((done.returncode, len(said)), (1, len(paths)), done.stderr)
            whys = [why for _, why in edited + forged] + ["cannot be read"] * 2 + ["the schema is not", "cannot be read", "does not have the session's name", "does not name every earlier one", "not an allowed value"]
            for n, (line, why) in enumerate(zip(said, whys)):
                with self.subTest(n=n, why=why):
                    self.assertRegex(line, "NOT USABLE: .*" + why)
            for place in paths[:6]:
                refused = [at.timing(command, place) for command in ("report", "evaluate", "import")]
                self.assertEqual([(x.returncode, x.stdout) for x in refused], [(1, "")] * 3)

    def test_only_one_complete_session_of_this_checkout_may_decide(self):
        def check(at, case):
            what, change, why = case
            path, session = at.session()
            if callable(change):
                # A second one, that is sound by itself.
                again = next_one(session)
                t.write(os.path.join(os.path.dirname(path), again["session"] + ".json"), json.dumps(again))
            else:
                at.shell(change)
                at.commit()
            checked, refused = at.timing("check", path), at.timing("evaluate", path)
            # It stays what it was: sound, and shown as before.
            self.assertEqual((checked.returncode, "ok, complete" in checked.stdout), (0, True), checked.stdout + checked.stderr)
            self.assertEqual("It says nothing about this checkout" in checked.stdout, what == "older", checked.stdout)
            shown = at.timing("report", path)
            self.assertEqual((shown.returncode, "**It decides nothing here:** " in shown.stdout, "**For review only:**" in shown.stdout), (0, what == "older", what == "review"))
            self.assertEqual((refused.returncode, refused.stdout), (1, ""))
            self.assertRegex(refused.stderr, why)
        change_in = lambda path, old, new: "sed -i.bak 's/%s/%s/' %s && rm %s.bak" % (old, new, path, path)
        with open(os.path.join(DONE, "redline", "calibration", "references.json")) as f:
            ref = json.load(f)["references"][0]
        self.each([
            ("again", lambda s: None, "are complete sessions of the same, and only one may decide"),
            ("review", change_in("validation/timing.py", ".role.: .decides.", '"role": "review"'), "only brought to review"),
            ("older", change_in("validation/validate.py", '^COMMIT = "[0-9a-f]*"', 'COMMIT = "%s"' % ("0" * 40)), "the generated project or its edit is not the one that is pinned now"),
            ("older", change_in("calibration/references.json", ref["installed_sha256"][t.HERE], "0" * 64), "element-web or its packages are not the ones that are pinned now"),
            ("older", change_in("calibration/references.json", ref["commit"], "0" * 40), "element-web or its packages are not the ones that are pinned now"),
            ("older", change_in("calibration/expected/scripts.json", '"path": "apps', '"path": "x') + "; python3 -c \"import json; p='calibration/expected/scripts.json'; d=json.load(open(p)); d['selections'][0]['files'][0]['outcomes_sha256']='0'*64; json.dump(d, open(p,'w'))\"", "recorded outcomes are not the ones that are recorded now"),
            ("older", change_in("src/toolchain.blood", '[0-9a-f]\\{64\\}', "0" * 64), "the tools are not the ones that are pinned now"),
            ("older", "git checkout -q --orphan other", "its commit is not in the history of this checkout"),
        ], check, DONE)

    def test_what_the_commit_itself_contradicts_is_never_used(self):
        """Also with digests that fit. The commit is here, so what it holds is known."""
        def outcomes(s):
            for files in [s["selections"][1]["files"]] + [a["outcomes"] for a in s["attempts"] if a["project"] == "generated"]:
                files[0]["outcomes_sha256"] = "0" * 64
        theirs = lambda s: s["provenance"]["projects"][0]
        cases = [
            (lambda s: s["provenance"]["build"]["compiler"].update(version="unknown"), "the compiler is not the one that is pinned in its commit"), (lambda s: s["provenance"]["build"].update(sources_sha256="0" * 64), "was not built from the files of its commit"),
            (lambda s: s["provenance"]["files"].update({"validation/timing.py": "0" * 64}), "validation/timing.py was not the one of its commit"), (lambda s: s["provenance"]["source"].update(source_tree="0" * 40), "its source was not the one of its commit"),
            (lambda s: s["provenance"]["tools"]["node"].update(sha256="0" * 64), "the tools are not the ones that are pinned in its commit"), (lambda s: theirs(s)["installed"].update(sha256="0" * 64), "its packages are not the ones that are pinned in its commit"),
            (lambda s: theirs(s).update(lockfile_sha256="0" * 64), "its packages are not the ones that are pinned in its commit"), (lambda s: theirs(s)["config"][0].update(sha256="0" * 64), "configuration is not Redline's in its commit"),
            (lambda s: s["provenance"]["projects"][1].update(packages_sha256="0" * 64), "is not the one that is pinned in its commit"), (lambda s: s["inputs"]["generated"].update(edited_blob="0" * 40), "is not the one that is pinned in its commit"),
            (outcomes, "are not the ones that are recorded in its commit"), (lambda s: s["provenance"]["source"].update(commit="0" * 40), "its commit is not in this checkout"),
        ]

        def check(at, case):
            change, why = case
            path, session = at.session()
            change(session)
            t.write(path, json.dumps(sealed(session)))
            for command in ("check", "evaluate", "import"):
                done = at.timing(command, path)
                self.assertEqual((done.returncode, why in done.stdout + done.stderr, "Traceback" in done.stderr), (1, True, False), done.stdout + done.stderr)
            self.assertFalse(os.path.exists(at.at("validation/part-c")))
        self.each(cases, check, DONE)

    def test_a_checkout_without_the_history_vouches_for_nothing(self):
        def check(at, _):
            path, _ = at.session()
            self.assertEqual(at.timing("import", path).returncode, 0)
            at.commit()
            at.shell("echo y >> src/other.blood")
            at.commit()
            for args, code, why in ((["--depth", "1"], 1, "NOT USABLE: its commit is not in this checkout.*: fetch the whole history"), ([], 0, "ok, complete")):
                clone = os.path.join(at.place, "clone%d" % code)
                subprocess.run(["git", "clone", "-q"] + args + ["file://" + at.root, clone], check=True)
                done = subprocess.run([sys.executable, "-I", "-B", "validation/timing.py", "check"], cwd=clone, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
                self.assertEqual(done.returncode, code, done.stdout + done.stderr)
                self.assertRegex(done.stdout, why)
        self.each([None], check, DONE)

    def test_no_history_that_contradicts_itself_is_used(self):
        def changed(session):
            other = copy.deepcopy(session)
            other["attempts"][8]["user_cpu_ns"] += 1000
            return sealed(dict(other, results=m.results(other)))

        def void(session):
            return sealed(dict(copy.deepcopy(session), state="void", void_reason="interrupted after the last command", results=None))

        def copies(at, change):
            path, session = at.session()
            other = os.path.join(at.place, "elsewhere", os.path.basename(path))
            t.write(other, json.dumps(change(session)))
            self.assertEqual(at.timing("check", path).returncode, 0)
            for place in (path, other):
                # Which of the two is right nobody can say. The first is refused once the other one is published.
                if place == path:
                    t.write(at.at("validation/part-c/" + os.path.basename(path)), t.known_errors.read(other))
                done = at.timing("check", place)
                self.assertEqual((done.returncode, "another file of this name is not the same" in done.stdout), (1, True), done.stdout)
                self.assertNotEqual(at.timing("evaluate", place).returncode, 0)
                shutil.rmtree(at.at("validation/part-c"), ignore_errors=True)
            self.assertRegex(at.timing("evaluate", other).stderr, "two different sessions are called|the session is void")
            self.assertIn("two different sessions are called", at.timing("import", other).stderr)

        def repeated(at, _):
            path, session = at.session()
            again = next_one(session)
            other = os.path.join(os.path.dirname(path), again["session"] + ".json")
            t.write(other, json.dumps(again))
            both = "%s and %s are complete sessions of the same" % (session["session"], again["session"])
            self.assertIn(both, at.timing("import", other).stderr)
            for source in (path, other):
                t.write(at.at("validation/part-c/" + os.path.basename(source)), t.known_errors.read(source))
            done = at.timing("check")
            self.assertEqual((done.returncode, "NOT USABLE together: " + both in done.stdout), (1, True), done.stdout)

        def missing(at, _):
            path, session = at.session()
            again = next_one(session)
            os.remove(path)
            other = os.path.join(os.path.dirname(path), again["session"] + ".json")
            t.write(other, json.dumps(again))
            self.assertEqual(at.timing("check", other).returncode, 0)
            self.assertIn("the earlier session %s is not here" % session["session"], at.timing("evaluate", other).stderr)
            # With the earlier one there and void, the later one may decide, but not if it began too early.
            t.write(path, json.dumps(void(session)))
            self.assertEqual(at.timing("evaluate", other).returncode, 0)
            t.write(path, json.dumps(sealed(dict(void(session), finished_at=moved(again["created_at"], 60)))))
            self.assertIn("began before", at.timing("evaluate", other).stderr)

        def unfinished(at, _):
            path, session = at.session()
            t.write(path, json.dumps(sealed(dict(session, state="in_progress", finished_at=None, results=None))))
            at.hook()
            done = at.run()
            self.assertEqual((done.returncode, at.commands(), len(at.sessions())), (1, 0, 1))
            self.assertIn("so whether it is a complete session is not known", done.stderr)
        self.each([(copies, changed), (copies, void), (repeated, None), (missing, None), (unfinished, None)], lambda at, case: case[0](at, case[1]), DONE)

    def test_a_session_of_stand_ins_is_nothing_here(self):
        """The real program, in this checkout."""
        path, _ = Small(DONE).session()
        for command in ("check", "report", "evaluate", "import"):
            done = subprocess.run([sys.executable, "-I", "-B", os.path.join(HERE, "timing.py"), command, path], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
            self.assertEqual(done.returncode, 1, done.stdout)
            self.assertIn("not from a declared machine", done.stdout)
        self.assertFalse(os.path.exists(os.path.join(HERE, "part-c")) and any("stand-in" in n for n in os.listdir(os.path.join(HERE, "part-c"))))

    def test_import_refuses_what_names_somebody(self):
        def check(at, _):
            path, session = at.session()
            session["machine"]["host"]["os_version"] = "1.2 of Secretname"
            t.write(path, json.dumps(sealed(session)))
            self.assertEqual(at.timing("check", path).returncode, 0)
            done = at.timing("import", path)
            self.assertEqual((done.returncode, "machine's or user's name" in done.stderr, os.path.exists(at.at("validation/part-c"))), (1, True, False))
        self.each([None], check, DONE)


if __name__ == "__main__":
    unittest.main()
