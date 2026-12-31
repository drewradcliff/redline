"""Tests for timing.py. The real program and Make recipe run in a small repository in which every tool is a
stand-in, as in calibration/test_provenance.py. **No real test is timed, and no time from here means anything.**
The pinned Node.js must be installed (`make tools`), for three tests of how a process is started."""
import concurrent.futures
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
    return dict(%r, power_source="battery" if os.path.exists(os.path.join(PLACE, "battery")) else "ac")


"""
LINUX = {"driver": "intel_pstate", "governor": "powersave", "energy_preference": "balance_performance", "platform_profile": None, "battery": True}
CONDITIONS = {"load_average": 0.1, "power_source": "ac", "power_mode": "normal", "speed_limit_percent": None, "throttle_events": None, "linux_power": LINUX if t.HOST["os"] == "linux" else None}
MACHINE = {"role": "decides", "os": t.HOST["os"], "architecture": t.HOST["architecture"], "cpu_model": t.HOST["cpu_model"], "logical_cpus": 4, "memory_bytes": 1}
PINS = """    Pin {
        name: "%s",
        version: "1",
        %s: "%s",
    },
"""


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
    replace(validate, (START, SIMULATED % (CONDITIONS,) + START), (v.COMMIT, recorded["commit"]), (v.PACKAGES, "1" * 64),
            *[("%d: (%d, %d, \"%s\")" % (n, v.SELECTIONS[n][0], v.SELECTIONS[n][1], of(n) if n == 60 else v.SELECTIONS[n][2]), "%d: (%d, %d, \"%s\")" % (n, n, n, of(n))) for n in m.SIZES])
    shutil.copy(os.path.join(HERE, "timing.py"), at.at("validation/timing.py"))
    edited = "export function costOfImportedAlbum(item: ImportedAlbum, depth = 1, tagWeight = 1): number {\n  let cost = item.tags.length * tagWeight + depth;\n  return cost;\n}\n"
    replace(at.at("validation/timing.py"), ("MACHINES = {\n", "MACHINES = {\n    \"stand-in\": %r,\n" % MACHINE), (m.EDITED_BLOB, git_blob(edited)))
    tools = {"typescript": "typescript-7.1.2", "node": "node-24.24.0"}
    platform_ = "%s_%s" % (t.HOST["os"], t.HOST["architecture"])
    t.write(at.at("src/toolchain.blood"), "".join(PINS % (name, platform_, t.p.digest(t.p.tree(at.at(".toolchain/" + home), name))) for name, home in tools.items()))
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
        with open(os.path.join(home, "attempt-01.json")) as f:
            self.assertEqual(json.load(f)["fixture"]["corrected_blob"], m.EDITED_BLOB)
        with open(os.path.join(m.ROOT, "src", "typescript.blood"), encoding="utf-8") as f:
            source = f.read()
        texts = {name: re.search(r'%s: \(str, str\) = \("(.*?)", "(.*?)"\)' % name, source).groups() for name in ("SIGNATURE", "COST", "REPAIR", "CORRECTION")}
        signature = texts["SIGNATURE"][1].replace(*texts["REPAIR"]).replace(*texts["CORRECTION"])
        self.assertEqual(m.EDITS, ((texts["SIGNATURE"][0], signature), texts["COST"]))

    def test_the_recorded_outcomes_are_those_of_every_prefix(self):
        theirs, ours = m.expectations()
        self.assertEqual([[sum(f["passed"] for f in s["files"][:n]) for n in m.SIZES] for s in (theirs, ours)], [[41, 151, 727], [159, 473, 1434]])
        for n, wrong in ((5, (158,) + v.SELECTIONS[5][1:]), (15, v.SELECTIONS[15][:2] + ("0" * 64,))):
            with mock.patch.dict(v.SELECTIONS, {n: wrong}), self.assertRaisesRegex(c.Stop, "not those of the workload's own %d" % n):
                m.expectations()

    def test_only_evidence_changes_the_three_lines_about_cpu_time(self):
        rows = lambda values: {"results": {"commands": [{"project": p, "test_files": n, "cpu_ns": {"median": x}} for (p, n), x in zip(m.COMMANDS, values)]}}
        without = m.judge(None)
        self.assertEqual([row["verdict"] for row in without], ["would fail"] * 7 + ["missing evidence"] * 3)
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
            time.sleep(3.5 if "own" in name else 0)
            while platform.system() == "Linux":
                try:
                    os.waitpid(-1, 0)
                except ChildProcessError:
                    break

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


class Declared(unittest.TestCase):
    def test_another_command_than_the_declared_one_is_not_started(self):
        for project, args in (("generated", [m.h.NODE, "--test", "--experimental-test-coverage"]), ("element-web", [m.h.NODE, "node_modules/vitest/vitest.mjs", "run"])):
            command = m.Command({"project": project, "test_files": 5}, m.Interrupts(), [])
            with self.assertRaisesRegex(RuntimeError, "not the declared one"):
                command.start(args + ["a.test.ts"] * 5, "/", "/")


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
            ("command", "kill -9 $PPID", failed, 2, m.TESTS, True), ("command", "sleep 30 >/dev/null 2>&1 &", failed, 2, m.OUTLIVED, False),
            ("command", copy_ + "echo x >> node_modules/.pnpm/dep@1/node_modules/dep/unread.js", failed, 2, m.INPUTS, True),
            ("command", copy_ + "echo x >> generated/worktrees/w/src/b.ts", failed, 2, m.INPUTS, True),
            ("command", "echo x >> src/main.blood", failed, 2, m.INPUTS, True), ("command", "echo '# x' >> validation/timing.py", failed, 2, m.INPUTS, True),
            ("command", "echo '# x' >> build/generate-project", failed, 2, m.INPUTS, True), ("command", "echo x > .toolchain/node-24.24.0/more", failed, 2, m.INPUTS, True),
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
            self.assertEqual(("VOID: %s." % reason in shown, "Medians" in shown), (True, False))
            refused = at.timing("evaluate", path)
            self.assertEqual((refused.returncode, "not evidence: the session is void: " + reason in refused.stderr), (1, True))
            self.assertEqual(at.timing("import", path).returncode, 0)
        self.each(cases, check)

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


class Refused(Real):
    def test_nothing_starts_where_no_session_can_come_from(self):
        cases = [
            ("echo x >> src/main.blood", {}, "changes that are not committed"), ("git update-index --assume-unchanged src/main.blood; echo x >> src/main.blood", {}, "changes that are not committed"),
            ("echo x > src/hidden.blood", {}, "changes that are not committed"), ("git update-index --assume-unchanged calibration/held_out.py; echo '# x' >> calibration/held_out.py", {}, "not the commit's"),
            ("echo '# x' >> validation/timing.py", {}, "not the commit's"), ("rm build/built-from.json", {}, "use `make part-c-session`"), ("make -s build BLOOD=.toolchain/blood-0.0.22/blood", {}, "use `make part-c-session`"),
            ("true", {"CI": "1"}, "it is a CI machine"), ("true", {"machine": "mac-m4"}, "it is not mac-m4: other "), ("true", {"machine": "thinkpad"}, "it is not thinkpad: other "),
            ("touch ../virtual", {}, "it is a virtual machine"), ("touch ../battery", {}, "it is on battery"),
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
    return session


def shifted(session, number, seconds):
    """Every time from the start of a command on, later by so much."""
    def later(stamp):
        return (v.moment(stamp) + v.datetime.timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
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
        edited = [  # Without new digests.
            (attempt(9, user_cpu_ns=1), "not what was recorded"), (lambda s: s["provenance"]["source"].update(commit="0" * 40), "not what was recorded"), (faster, "not what was recorded"),
            (lambda s: s["inputs"]["element-web"].update(sha256="0" * 64), "not what was recorded"),
        ]
        forged = [  # With them.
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
            done = at.timing("check", *paths)
            said = [line for line in done.stdout.splitlines() if not line.startswith("  ")]
            self.assertEqual((done.returncode, len(said)), (1, len(paths)), done.stderr)
            whys = [why for _, why in edited + forged] + ["cannot be read"] * 2 + ["the schema is not", "cannot be read", "does not have the session's name"]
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
                again = copy.deepcopy(session)
                change(again)
                for a in again["attempts"]:
                    a["wall_ns"] += 1
                again.update(session=session["session"][:-1] + "2", earlier_sessions=[session["session"]], results=m.results(again))
                t.write(os.path.join(os.path.dirname(path), again["session"] + ".json"), json.dumps(sealed(again)))
            else:
                at.shell(change)
                at.commit()
            checked, refused = at.timing("check", path), at.timing("evaluate", path)
            # It stays what it was: sound, and shown as before.
            self.assertEqual((checked.returncode, "ok, complete" in checked.stdout), (0, True), checked.stdout + checked.stderr)
            self.assertEqual("It says nothing about this checkout" in checked.stdout, what == "older", checked.stdout)
            self.assertEqual(at.timing("report", path).returncode, 0)
            self.assertEqual((refused.returncode, refused.stdout), (1, ""))
            self.assertRegex(refused.stderr, why)
        change_in = lambda path, old, new: "sed -i.bak 's/%s/%s/' %s && rm %s.bak" % (old, new, path, path)
        with open(os.path.join(DONE, "redline", "calibration", "references.json")) as f:
            ref = json.load(f)["references"][0]
        self.each([
            ("again", lambda s: None, "is a complete session of the same, and only one may decide"),
            ("review", change_in("validation/timing.py", ".role.: .decides.", '"role": "review"'), "only brought to review"),
            ("older", change_in("validation/validate.py", '^COMMIT = "[0-9a-f]*"', 'COMMIT = "%s"' % ("0" * 40)), "the generated project or its edit is not the present one"),
            ("older", change_in("calibration/references.json", ref["installed_sha256"][t.HERE], "0" * 64), "element-web or its packages are not the ones that are pinned now"),
            ("older", change_in("calibration/references.json", ref["commit"], "0" * 40), "element-web or its packages are not the ones that are pinned now"),
            ("older", change_in("calibration/expected/scripts.json", '"path": "apps', '"path": "x') + "; python3 -c \"import json; p='calibration/expected/scripts.json'; d=json.load(open(p)); d['selections'][0]['files'][0]['outcomes_sha256']='0'*64; json.dump(d, open(p,'w'))\"", "recorded outcomes are not the present ones"),
            ("older", change_in("src/toolchain.blood", '[0-9a-f]\\{64\\}', "0" * 64), "the tools are not the ones that are pinned now"),
            ("older", "git checkout -q --orphan other", "its commit is not in the history of this checkout"),
        ], check, DONE)

    def test_programs_that_were_not_the_commits(self):
        def check(at, _):
            path, session = at.session()
            session["provenance"]["files"]["validation/timing.py"] = "0" * 64
            t.write(path, json.dumps(sealed(session)))
            self.assertIn("not evidence for this checkout: validation/timing.py was not the one of its commit", at.timing("evaluate", path).stderr)
        self.each([None], check, DONE)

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
