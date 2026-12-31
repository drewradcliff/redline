#!/usr/bin/env python3
"""The CPU time of the generated tests and of element-web's, for part C of docs/design-test-cost.md.

usage: timing.py run --machine NAME   one whole session on a declared, idle, physical machine
       timing.py check [SESSION...]   is each session sound? Without one: is every published one?
       timing.py report SESSION...    every sample as Markdown, and the medians of a complete session
       timing.py evaluate SESSION     the ten lines of part C, with the times of a deciding session
       timing.py import SESSION       check a session, then copy it to validation/part-c

NAME is mac-m4, whose session decides, or thinkpad, whose session is only brought to review. A session
runs 42 commands, and may wait up to ten minutes before each. Start one only after it was approved, and use
`make part-c-session MACHINE=NAME`, which notes what the build is made from. docs/calibration.md
explains the protocol, and what a session cannot show.

No part of a calibration, a benchmark or CI ever runs a session.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if __name__ == "__main__":
    # Python looks beside the program first, so a file here could replace one of its own modules.
    sys.path[:] = [p for p in sys.path if os.path.realpath(p) not in {os.path.realpath(d) for d in (HERE, ROOT, os.path.join(ROOT, "calibration"))}]
import argparse
import ctypes
import functools
import hashlib
import json
import platform
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import types
import urllib.parse


def first_program(path):
    """As `calibrate.program`, for calibrate.py itself."""
    at = os.path.join(ROOT, path)
    with open(at, "rb") as f:
        data = f.read()
    module = types.ModuleType(os.path.basename(path)[:-len(".py")])
    module.__file__, module.RAN_SHA256 = at, hashlib.sha256(data).hexdigest()
    sys.modules[module.__name__] = module
    exec(compile(data, at, "exec", dont_inherit=True), module.__dict__)
    return module


c = sys.modules.get("calibrate") or first_program("calibration/calibrate.py")
provenance = sys.modules.get("provenance") or c.program("calibration/provenance.py")
scripts = sys.modules.get("loaded_scripts") or c.program("calibration/loaded_scripts.py")
v, h = provenance.v, scripts.h

KIND = "part-c-times"
# Another protocol needs another schema: sessions with different ones are never compared.
SCHEMA = "redline.part-c-times/1"
PUBLISHED = os.path.join(HERE, "part-c")
LOCAL = os.path.join(ROOT, "results", "part-c")
LOGS = os.path.join(ROOT, "results", "part-c-logs")
# The machines that the design names. MODEL and MEMORY_BYTES of the ThinkPad are not recorded anywhere yet.
MACHINES = {
    "mac-m4": {"role": "decides", "os": "macos", "architecture": "arm64", "cpu_model": "Apple M4", "logical_cpus": 10, "memory_bytes": 17179869184, "model": "Mac16,10"},
    "thinkpad": {"role": "review", "os": "linux", "architecture": "x86_64", "cpu_model": re.compile(r".*\bi5-6200U\b.*"), "logical_cpus": 4},
}

# --- The protocol: docs/design-test-cost.md, "How the times are measured" -----------------------------

SIZES = (5, 15, 60)
# (project, how its test files are chosen), as in loaded_scripts.py. The first is what the second is judged against.
CHOSEN = (("element-web", "sha256"), ("generated", "workload"))
COMMANDS = [(project, n) for project, _ in CHOSEN for n in SIZES]
ROUNDS = 6
# A Williams square, for an even number of commands: moved on by one in each round, every command is once in
# every position and follows every other one once within a round.
FIRST_ROUND = (0, 1, 5, 2, 4, 3)
TIMEOUT_S = 600
# What is started, before the test files. REPORTER and REPORT stand for two files whose place varies.
ARGUMENTS = {
    "element-web": ["node", "node_modules/vitest/vitest.mjs", "run", "--no-cache", "--project", "*unit*", "--reporter=REPORTER"],
    "generated": ["node", "--test", "--test-reporter=file://REPORTER", "--test-reporter-destination=REPORT"],
}


def protocol(cpus):
    return {"commands": [{"project": project, "test_files": n, "arguments": ARGUMENTS[project]} for project, n in COMMANDS], "warmup_rounds": 1, "measured_rounds": ROUNDS,
            "quiet_below_load": cpus / 4, "quiet_wait_s": v.QUIET_WAIT_S, "timeout_s": TIMEOUT_S, "network": "refused", "kept_between_commands": "nothing", "instruments": "none"}


def plan():
    """Every command that a session runs, in order. Round 0 is the warmup. It has the order of the last
    round, so that what comes before the first command of a round follows one rule in all six."""
    out = []
    for r in range(1 + ROUNDS):
        for k in FIRST_ROUND:
            project, n = COMMANDS[(k + r - 1) % len(COMMANDS)]
            out.append({"number": len(out) + 1, "round": r, "warmup": r == 0, "project": project, "test_files": n})
    return out


# Why a command failed. What a program printed is never published.
TOO_LONG, OUTLIVED, TESTS, OUTCOMES, INPUTS, TOOL = FAILURES = (
    "it did not finish within the time limit", "a process outlived it, so its CPU time is not known", "its tests did not all run and pass", "its tests did not do what is recorded",
    "something that the commands use had changed after it", "the tool failed")
# Why a session is void, but for what a command itself shows. The first %s says where.
INTERRUPTED, BUSY, POWER, CHANGED, BROKE = ("interrupted %s", "the machine did not become quiet %s", "power conditions changed %s", "something that the commands use had changed %s", "the tool failed %s")
BEFORE, AFTER = (INTERRUPTED, BUSY, POWER, CHANGED, BROKE), (INTERRUPTED, CHANGED, BROKE)


class Failed(c.Stop):
    """REASON is one of FAILURES, and what else is said goes only to the local log."""

    def __init__(self, reason, said=""):
        super().__init__("%s: %s" % (reason, said) if said else reason)
        self.reason = reason


def require(ok, what):
    if not ok:
        raise c.Stop(what)


# --- What the tests have to do ------------------------------------------------------------------------

ROW = ("path", "passed", "not_run", "outcomes_sha256")


def expectations():
    """The test files of both projects in their order, and what each has to do: from the counts, which
    every calibration has to find again."""
    recorded, out = {(s["project"], s["chosen"]): s for s in c.load("expected", "scripts.json")["selections"]}, []
    for project, chosen in CHOSEN:
        s = recorded[project, chosen]
        files = [{k: f[k] for k in ROW} for f in s["files"]]
        out.append({"project": project, "chosen": chosen, "commit": s["commit"], "paths_sha256": prefixes(files), "files": files})
    ours = out[1]
    for n in SIZES:
        cases, _, digest = v.SELECTIONS[n]
        require((ours["paths_sha256"][str(n)], sum(f["passed"] for f in ours["files"][:n])) == (digest, cases), "the recorded outcomes are not those of the workload's own %d test files" % n)
    return out


def prefixes(files):
    return {str(n): h.paths_sha256([f["path"] for f in files[:n]]) for n in SIZES}


def expected_rows(session, project, n):
    return next(s for s in session["selections"] if s["project"] == project)["files"][:n]


# --- Running one command --------------------------------------------------------------------------------

SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


class Interrupts:
    """Any of SIGNALS raises KeyboardInterrupt, once. Later ones are ignored, so that what ran can be kept and
    the copies removed. Within `with` it waits until the end of the block."""

    def __init__(self):
        self.asked, self.told, self.held = False, False, 0

    def install(self):
        for s in SIGNALS:
            # One that is ignored stays that, as under `nohup`.
            if signal.getsignal(s) != signal.SIG_IGN:
                signal.signal(s, self.notice)

    def notice(self, *_):
        self.asked = True
        self.tell()

    def tell(self):
        if self.asked and not self.told and not self.held:
            self.told = True
            raise KeyboardInterrupt

    def __enter__(self):
        self.held += 1

    def __exit__(self, kind, *_):
        self.held -= 1
        if kind is None:
            self.tell()


def adopt_orphans():
    """On Linux, whatever a command leaves behind then becomes a child of this process, which can see it."""
    if platform.system() == "Linux":
        libc = ctypes.CDLL(None, use_errno=True)
        require(libc.prctl(36, 1, 0, 0, 0) == 0, "cannot follow the processes that a command leaves behind")


def end_group(pid):
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass  # None is left. macOS says the second when there are only zombies.


def outlived(pid, places):
    """Whether a command that has ended left a process that nobody waited for: the system never added its CPU
    time to the command's. PLACES are the directories of the programs that a command may start."""
    try:
        os.killpg(pid, 0)
        return True
    except ProcessLookupError:
        pass
    except PermissionError:
        return True
    if platform.system() == "Linux":
        try:
            os.waitpid(-1, os.WNOHANG)
            return True  # One that runs or one that ended, in whatever group.
        except ChildProcessError:
            return False
    # One that left the group shows here for as long as it runs.
    listed = v.output("ps", "-axww", "-o", "comm=")
    return listed is None or any(line.startswith(tuple(place + os.sep for place in places)) for line in listed.splitlines())


class Command:
    """One command of the plan. START takes the place of `held_out.start`, in the same environment and also
    without a network, and writes what it sees into ATTEMPT. Nothing but the command itself is timed, and no
    instrument runs meanwhile."""

    def __init__(self, attempt, interrupts, places):
        self.attempt, self.interrupts, self.places, self.text = attempt, interrupts, places, ""

    def start(self, args, cwd, work, extra=None):
        self.require_declared(args, work)
        args, env, before = h.isolated(args, work, extra=extra)
        attempt, child, timer, usage, late, lost = self.attempt, None, None, None, threading.Event(), None
        with tempfile.TemporaryFile() as out:
            ticks = v.busy_and_all_ticks()
            attempt["started_at"], begin = v.now(), time.monotonic_ns()
            try:
                with self.interrupts:
                    child = subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True, preexec_fn=before)

                def stop():
                    late.set()
                    end_group(child.pid)
                timer = threading.Timer(TIMEOUT_S, stop)
                timer.start()
                _, status, usage = os.wait4(child.pid, 0)
            finally:
                wall = time.monotonic_ns() - begin
                if timer:
                    timer.cancel()
                    timer.join()
                if child:
                    lost = outlived(child.pid, self.places) if usage is not None else None
                    end_group(child.pid)
                    if usage is None:
                        try:
                            os.wait4(child.pid, 0)
                        except ChildProcessError:
                            pass  # The interrupt came just after it had ended.
                    child.returncode = 0
                attempt.update(ended_at=v.now(), wall_ns=wall)
                if usage is not None and not lost and not late.is_set():
                    # That of every process which it, or one that it waited for, waited for.
                    user, system = round(usage.ru_utime * 1e9), round(usage.ru_stime * 1e9)
                    attempt.update(user_cpu_ns=user, system_cpu_ns=system, other_cpu_percent=v.other_work(ticks, v.busy_and_all_ticks(), user + system, wall))
                attempt["after"] = v.conditions()
            out.seek(0)
            self.text = out.read().decode("utf-8", "replace")
        if late.is_set():
            raise Failed(TOO_LONG)
        attempt["exit_status"] = os.WEXITSTATUS(status) if os.WIFEXITED(status) else 128 + os.WTERMSIG(status)
        if lost:
            raise Failed(OUTLIVED)
        return attempt["exit_status"], self.text

    def require_declared(self, args, work):
        """That this is the command of the protocol, whatever another program of this repository made of it."""
        names = ((h.NODE, "node"), (os.path.join(work, "outcomes.json"), "REPORT"), (h.REPORTER, "REPORTER"), (urllib.parse.quote(scripts.NODE_REPORTER), "REPORTER"))
        shown = [functools.reduce(lambda text, name: text.replace(*name), names, arg) for arg in args]
        if shown[:len(shown) - self.attempt["test_files"]] != ARGUMENTS[self.attempt["project"]]:
            raise RuntimeError("the command is not the declared one: %s" % shown)


# --- What the commands use ------------------------------------------------------------------------------

EDITS = (("(item: ImportedAlbum, depth = 1): number {", "(item: ImportedAlbum, depth = 1, tagWeight = 1): number {"), ("let cost = item.tags.length + ", "let cost = item.tags.length * tagWeight + "))
# The edited module as the workload leaves it, as Git names it. Every published result has it too.
EDITED_BLOB = "fd79abd99bc2bdc92f5252bf211fe1ebf3d6e87c"
GENERATED_GIT = os.path.join("repo", ".git")


def finished_edit(repo, tree, commit):
    """A worktree where Redline puts its own, as `test-related` finds it: the project's commit, and the
    module after the last of the workload's edits."""
    c.command(["git", "-C", repo, "worktree", "add", "-q", "--detach", tree, commit], repo)
    require(not c.unlike_commit(tree, commit), "the worktree does not hold the project's commit")
    path = os.path.join(tree, scripts.EDITED)
    with open(path, encoding="utf-8", newline="") as f:
        text = f.read()
    for old, new in EDITS:
        require(text.count(old) == 1, "the module to edit is not the expected one")
        text = text.replace(old, new)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    require(c.on_disk(path) == ("100644", EDITED_BLOB), "the edited module is not the workload's")
    texts = {}
    for name in c.committed(tree, commit):
        with open(os.path.join(tree, name), encoding="utf-8") as f:
            texts[name] = f.read()
    return scripts.related(texts)


class Inputs:
    """Both projects in copies of their own, ready for the commands. Everything there has to stay as it is now,
    and so do Redline's files, its programs and Node.js."""

    def __init__(self, work, record, selections):
        self.record, self.work = record, work
        ref = provenance.references_of(KIND, c.load("references.json"))[0]
        verified = lambda: record.known("everything")[ref["name"]]
        tracked = c.committed(os.path.join(c.STATE, ref["name"]), ref["commit"], ref["directory"] + "/src")
        tests = [os.path.relpath(p, ref["directory"]) for p in tracked if re.search(r"\.test\.tsx?$", p)]
        chosen = {ref["name"]: scripts.sample(ref["name"], tests)}

        self.home = os.path.join(work, "generated")
        status, text = h.start([os.path.join(c.ROOT, "build", "generate-project"), self.home], work, work)
        require(status == 0, "the generated project is not the recorded one: run build/generate-project on a new directory to see why")
        report = json.loads(text)
        record.note_generated(self.home, report)
        self.tree = os.path.join(self.home, "worktrees", "w")
        chosen["generated"] = finished_edit(os.path.join(self.home, "repo"), self.tree, report["commit"])

        self.paths, commits = {s["project"]: [f["path"] for f in s["files"]] for s in selections}, {ref["name"]: ref["commit"], "generated": report["commit"]}
        for s in selections:
            require(s["commit"] == commits[s["project"]] and self.paths[s["project"]] == chosen[s["project"]], "%s: the test files are not those whose outcomes are recorded" % s["project"])

        self.held = scripts.ReferenceCopy(ref, work, verified)
        self.app = os.path.join(self.held.home, ref["directory"])
        self.generated = provenance.tree(self.home, "the generated project", skip=GENERATED_GIT)
        count = lambda found: {"files": len(found), "sha256": provenance.digest(found)}
        self.facts = {"element-web": dict(provenance.apart(lambda: count(verified())), built_sha256=provenance.digest(self.held.built)), "generated": dict(count(self.generated), edited_blob=EDITED_BLOB)}
        self.redline = self.look()
        require(self.redline["source"] == record.facts["source"] and all(self.redline["files"][path][1] == sha256 for path, sha256 in record.facts["files"].items()), "Redline's files changed while the projects were prepared")
        self.places = [os.path.realpath(work), os.path.realpath(c.NODE)]
        self.jobs = {ref["name"]: lambda files, new, start: scripts.run_vitest(ref, self.held.home, files, new, {}, start=start)[0], "generated": lambda files, new, start: scripts.run_node(self.tree, files, new, {}, start=start)[0]}

    def look(self):
        own = provenance.own_files(self.record.measuring + provenance.REDLINE)
        return {"source": provenance.source(self.record.measuring, own), "files": own, "programs": {path: provenance.executable(path) for path in provenance.BINARIES}, "node": provenance.tree(c.NODE, "Node.js")}

    def require_redline(self):
        require(self.look() == self.redline, "Redline's files, its commit, its programs or Node.js changed")

    def require_all(self):
        """After every command all of it, whichever it was, so that the same work comes before each of them. And
        nothing stays that Vitest kept, which the next command would use instead of making it again."""
        self.require_redline()
        self.held.require_unchanged()
        provenance.require_same("the generated project", self.generated, provenance.tree(self.home, "the generated project", skip=GENERATED_GIT))
        shutil.rmtree(os.path.join(self.held.home, scripts.TRANSFORMED), ignore_errors=True)
        require(not os.path.lexists(os.path.join(self.held.home, scripts.TRANSFORMED)), "what Vitest kept cannot be removed")

    def run(self, command):
        """The outcomes of the command's test files, in their order. It starts with an empty home and an empty
        directory for temporary files."""
        project, files = command.attempt["project"], self.paths[command.attempt["project"]][:command.attempt["test_files"]]
        require(not os.path.lexists(os.path.join(self.held.home, scripts.TRANSFORMED)), "something is left of another command")
        new = os.path.join(self.work, "run")
        os.mkdir(new)
        try:
            found = self.jobs[project](files, new, command.start)
        finally:
            shutil.rmtree(new, ignore_errors=True)
        require(not os.path.lexists(new), "the temporary files of a command cannot be removed")
        return [dict(path=path, **found[path]) for path in files]


# --- A session ------------------------------------------------------------------------------------------

HEAD = ("schema", "session", "created_at", "earlier_sessions", "protocol", "machine", "python", "provenance", "inputs", "selections", "plan")


def text_of(session):
    """JSON with each test file on a line of its own."""
    short = lambda m: re.sub(r"\s+", " ", m.group(0)).replace("{ ", "{").replace(" }", "}")
    return re.sub(r'\{\s*"path":[^{}]*\}', short, json.dumps(session, indent=1)) + "\n"


def save(path, session):
    """Replaces the file in one step, so that a crash leaves the last whole one."""
    with open(path + ".new", "w", encoding="utf-8") as f:
        f.write(text_of(session))
        f.flush()
        os.fsync(f.fileno())
    os.replace(path + ".new", path)


def chained(before, value):
    return hashlib.sha256(json.dumps([before, value], sort_keys=True).encode()).hexdigest()


def digests(session):
    """The digest that each attempt has to have. Each covers all that comes before it. This finds accidents and
    careless edits. It is no signature."""
    out, last = [], chained("", {k: session[k] for k in HEAD})
    for a in session["attempts"]:
        last = chained(last, {k: x for k, x in a.items() if k != "sha256"})
        out.append(last)
    return out


def measured(session, project, n):
    return [a for a in session["attempts"] if (a["project"], a["test_files"]) == (project, n) and not a["warmup"]]


def results(session):
    """The median of the six samples of each command, which is the mean of the middle two, and what the design
    judges: the ratio of the two medians."""
    commands = [{"project": project, "test_files": n, "cpu_ns": c.statistics([a["user_cpu_ns"] + a["system_cpu_ns"] for a in measured(session, project, n)]), "wall_ns": c.statistics([a["wall_ns"] for a in measured(session, project, n)])}
                for project, n in COMMANDS]
    of = lambda project, n, what: next(x for x in commands if (x["project"], x["test_files"]) == (project, n))[what]["median"]
    return {"commands": commands, "ratios": [{"test_files": n, "cpu": of("generated", n, "cpu_ns") / of("element-web", n, "cpu_ns"), "wall": of("generated", n, "wall_ns") / of("element-web", n, "wall_ns"),
                                              "cpu_within_factor": c.within_factor(of("generated", n, "cpu_ns"), of("element-web", n, "cpu_ns"))} for n in SIZES]}


def condition_problems(session, a):
    """What validate.py's check of a validation set finds wrong with the conditions of one attempt. Looking at
    every file comes between two commands, so the wait begins when that has ended."""
    a_set = {"machine": session["machine"], "protocol": session["protocol"], "created_at": session["created_at"], "attempts": [{"number": b["number"], "ended_at": b["checked_at"]} for b in session["attempts"]]}
    return v.condition_problems(a_set, dict(a, cpu_ns=a["user_cpu_ns"] + a["system_cpu_ns"]), None)


def machine_problems(label, machine):
    """Why this is not the declared machine, or why nothing can be measured on it."""
    have = dict(machine["host"], model=machine["model"])
    other = [k for k, want in MACHINES[label].items() if k != "role" and not (want.fullmatch(have[k] or "") if isinstance(want, re.Pattern) else have[k] == want)]
    return ["it is not %s: other %s" % (label, ", ".join(other))] * bool(other) + v.ineligible(machine)


def subject(session):
    """What a session is about. A complete one is never repeated for the same."""
    projects = [(p["name"], p["commit"], p["packages_sha256"], (p["installed"] or {}).get("sha256")) for p in session["provenance"]["projects"]]
    return json.dumps([session["schema"], session["machine"]["label"], projects, session["provenance"]["tools"], session["inputs"]["generated"]["edited_blob"], session["selections"]], sort_keys=True)


def known():
    """{name: its files}, local and published."""
    out = {}
    for place in (LOCAL, PUBLISHED):
        for name in sorted(os.listdir(place)) if os.path.isdir(place) else []:
            if name.endswith(".json"):
                out.setdefault(name[:-len(".json")], []).append(os.path.join(place, name))
    return out


def complete_sessions():
    """Every complete session here. One that cannot be read might be one, so it is not passed over."""
    out = {}
    for name, paths in known().items():
        for path in paths:
            session, wrong = read(path)
            require(not wrong, "%s is not sound, so whether it is a complete session is not known: %s" % (name, wrong))
            if session["state"] == "complete":
                require(name not in out or out[name] == session, "two different sessions are called %s" % name)
                out[name] = session
    return out


def measure(session, path, inputs, interrupts):
    """Runs the plan. SESSION, on disk since before the first command, always holds what has been done. Every way
    out but the last one leaves it void."""
    attempts, quiet, attempt = session["attempts"], session["protocol"]["quiet_below_load"], None

    def close(state, reason=None):
        with interrupts:
            session.update(state=state, void_reason=reason, finished_at=v.now(), results=results(session) if state == "complete" else None)
            save(path, session)

    def record(state, failure=None):
        """At once with its verdict, so that no file holds a command that nobody judged."""
        nonlocal attempt
        with interrupts:
            attempt.update(state=state, failure=failure, checked_at=v.now())
            attempts.append(attempt)
            attempt["sha256"] = digests(session)[-1]
            broken = state == "completed" and condition_problems(session, attempt)
            number, attempt = attempt["number"], None
            if state == "completed" and not broken:
                save(path, session)
            else:
                close("void", "command %d %s" % (number, "did not keep to the conditions" if broken else "was interrupted" if state == "interrupted" else "failed"))
        return session["state"] == "in_progress"

    def note(command, why):
        if command:
            os.makedirs(LOGS, exist_ok=True)
            with open(os.path.join(LOGS, "%s-%02d.log" % (session["session"], len(attempts) + 1)), "w", encoding="utf-8") as f:
                f.write("%s\n\n%s" % (why, command.text))

    where = lambda: "before command %d" % (len(attempts) + 1) if len(attempts) < len(session["plan"]) else "after the last command"
    command = None
    try:
        for p in session["plan"]:
            begin = time.monotonic()
            while True:
                left = v.QUIET_WAIT_S - (time.monotonic() - begin)
                if left < 0 or v.wait_until_quiet(quiet, left) is None:
                    return close("void", BUSY % where())
                inputs.require_redline()
                before = v.conditions()
                if before["load_average"] < quiet:
                    break
            if v.power_problems(before, False):
                return close("void", POWER % where())
            attempt = dict(p, state=None, failure=None, waited_s=round(time.monotonic() - begin, 1), started_at=None, ended_at=None, checked_at=None, wall_ns=None, user_cpu_ns=None, system_cpu_ns=None, exit_status=None,
                           other_cpu_percent=None, before=before, after=None, outcomes=None, sha256=None)
            command = Command(attempt, interrupts, inputs.places)
            try:
                try:
                    found = inputs.run(command)
                except Failed:
                    raise
                except c.Stop as e:
                    raise Failed(TESTS, str(e))
                attempt["outcomes"] = found
                if found != expected_rows(session, p["project"], p["test_files"]):
                    raise Failed(OUTCOMES)
                try:
                    inputs.require_all()
                except c.Stop as e:
                    raise Failed(INPUTS, str(e))
            except Failed as e:
                with interrupts:
                    note(command, e)
                    record("failed", e.reason)
                print("  command %d of %d: %s" % (p["number"], len(session["plan"]), e.reason), flush=True)
                return
            if not record("completed"):
                return
            # Without its time: nobody should be able to stop a session because of what it shows.
            print("  command %d of %d: waited %.0f s, load %.2f, done" % (p["number"], len(session["plan"]), attempts[-1]["waited_s"], before["load_average"]), flush=True)
            command = None
        # Also the installed packages that the copy was made from, which were compared with the pins.
        inputs.record.finish()
        close("complete")
    except KeyboardInterrupt:
        if attempt and attempt["started_at"]:
            note(command, "interrupted")
            record("interrupted")
        elif session["state"] == "in_progress":
            close("void", INTERRUPTED % where())
        return
    except Exception as e:
        if attempt and attempt["started_at"]:
            note(command, "%s: %s" % (type(e).__name__, e))
            record("failed", TOOL)
        elif session["state"] == "in_progress":
            close("void", (CHANGED if isinstance(e, (c.Stop, v.Stop)) else BROKE) % where())
        if isinstance(e, (c.Stop, v.Stop)):
            print("  %s" % e, file=sys.stderr, flush=True)
            return
        raise


def run(label):
    interrupts = Interrupts()
    interrupts.install()
    # The source first: this is what looks at the program before it is started.
    source = v.source_facts(strict=True)
    require(not source["changed_files"], "no session can come from this: the source has changes that are not committed")
    machine = v.machine_facts(label, None, False)
    wrong = machine_problems(label, machine) + v.power_problems(v.conditions(), False)
    require(not wrong, "no session can come from this: %s" % "; ".join(wrong))
    adopt_orphans()
    record = provenance.Record(KIND, None)
    facts, cpus = {k: record.facts[k] for k in ("source", "build", "files", "executables", "tools")}, machine["host"]["logical_cpus"]
    require(not facts["source"]["changed_files"] and facts["source"]["commit"] == source["commit"], "no session can come from this: a program or the source is not the commit's")
    require(facts["build"], "from what build/ was built is not known: use `make part-c-session`")
    require(facts["build"]["compiler"]["version"] and not facts["build"]["compiler"]["overridden"], "Redline was not built by the compiler that it pins")
    selections = expectations()
    with scripts.short_place() as work:
        scripts.require_short(work)
        scripts.require_alone(work)
        h.require_offline(work)
        inputs = Inputs(work, record, selections)
        projects = record.facts["projects"] + [record.generated]
        stem = "%s-part-c-" % label
        names = sorted(name for name in known() if stem in name)
        created = v.now()
        name = "%s-%s%d" % (created[:10], stem, 1 + max([int(n.rsplit("-", 1)[1]) for n in names] or [0]))
        session = {"schema": SCHEMA, "session": name, "created_at": created, "finished_at": None, "earlier_sessions": names, "protocol": protocol(cpus), "machine": machine, "python": platform.python_version(),
                   "provenance": dict(facts, projects=projects), "inputs": inputs.facts, "selections": selections, "plan": plan(), "attempts": [], "state": "in_progress", "void_reason": None, "results": None}
        for other, done in complete_sessions().items():
            require(subject(done) != subject(session), "%s is a complete session of the same, and a complete session is not repeated" % other)
        # The whole plan is on disk before anything is measured, and only if everything in it may be published.
        session = json.loads(json.dumps(session))
        wrong = problem(session, name) or private_problem(session)
        require(not wrong, "nothing was started: %s" % wrong)
        os.makedirs(LOCAL, exist_ok=True)
        path = os.path.join(LOCAL, name + ".json")
        with open(path, "x"):
            pass
        save(path, session)
        print("%s: %d commands. The times are shown when all are done." % (name, len(session["plan"])), flush=True)
        measure(session, path, inputs, interrupts)
    session, wrong = read(path)
    require(not wrong, "%s is not sound: %s" % (name, wrong))
    print(markdown(session))
    print("Saved in results/part-c/%s.json" % name)
    return 0 if session["state"] == "complete" else 130 if interrupts.told else 1


# --- What a session may hold ----------------------------------------------------------------------------

NAME = re.compile(r"\d{4}-\d\d-\d\d-[a-z0-9-]+-part-c-[1-9]\d*")
PATH = re.compile(r"(?!.*\.\.)[A-Za-z0-9_@.-]+(/[A-Za-z0-9_@.-]+)*")
FILE = {"path": PATH, "passed": v.WHOLE, "not_run": v.WHOLE, "outcomes_sha256": v.SHA256}
PLANNED = {"number": v.WHOLE, "round": v.WHOLE, "warmup": v.BOOLEAN, "project": re.compile("|".join(ARGUMENTS)), "test_files": v.WHOLE}
ATTEMPT = dict(PLANNED, state=re.compile("completed|failed|interrupted"), failure=v.Maybe(re.compile("|".join(map(re.escape, FAILURES)))), waited_s=v.NUMBER, started_at=v.TIME, ended_at=v.TIME, checked_at=v.TIME, wall_ns=v.WHOLE,
               user_cpu_ns=v.Maybe(v.WHOLE), system_cpu_ns=v.Maybe(v.WHOLE), exit_status=v.Maybe(v.WHOLE), other_cpu_percent=v.Maybe(v.NUMBER), before=v.CONDITIONS, after=v.CONDITIONS, outcomes=v.Maybe([FILE]), sha256=v.SHA256)
SESSION = {
    "schema": re.compile(re.escape(SCHEMA)), "session": NAME, "created_at": v.TIME, "finished_at": v.Maybe(v.TIME), "earlier_sessions": [NAME], "python": v.WORDS,
    "machine": dict(v.MANIFEST["machine"], host=provenance.HOST),
    "provenance": dict({k: provenance.PROVENANCE[k] for k in ("source", "tools")}, build=provenance.BUILD, files={path: v.SHA256 for path in provenance.MEASURING[KIND]}, executables={path: v.SHA256 for path in provenance.BINARIES + ("typescript/lib/tsc",)},
                       projects=[dict(provenance.PROJECT, installed=v.Maybe(provenance.PINNED))]),
    "inputs": {"element-web": {"files": v.WHOLE, "sha256": v.SHA256, "built_sha256": v.SHA256}, "generated": {"files": v.WHOLE, "sha256": v.SHA256, "edited_blob": v.GIT_ID}},
    "selections": [{"project": PLANNED["project"], "chosen": re.compile("sha256|workload"), "commit": v.GIT_ID, "paths_sha256": {str(n): v.SHA256 for n in SIZES}, "files": [FILE]}],
    "plan": [PLANNED], "attempts": [ATTEMPT], "state": re.compile("in_progress|complete|void"), "void_reason": v.Maybe(v.WORDS),
}
# What is worked out again and compared as a whole.
DERIVED = ("protocol", "results")


def same(a, b):
    """As text, because for Python 0 equals False and 1.0 equals 1."""
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def origin_problem(session):
    origin, host = session["provenance"], session["machine"]["host"]
    if origin["source"]["changed_files"] or origin["source"]["changed"] or origin["source"]["added_files"]:
        return "the source had changes that are not in the recorded commit"
    if origin["build"]["compiler"]["overridden"] or not origin["build"]["compiler"]["version"] or not origin["build"]["compiler"]["sha256"]:
        return "Redline was not built by the compiler that it pins"
    if {name: t["version"] for name, t in origin["tools"].items()} != {name: os.path.basename(at).split("-", 1)[1] for name, at in provenance.TOOLS.items()}:
        return "the tools are not the pinned ones"
    if [p["name"] for p in origin["projects"]] != provenance.PROJECTS[KIND]:
        return "the projects are not the intended ones in their order"
    theirs, ours = origin["projects"]
    packages = theirs["installed"]
    if not packages or not packages["files"] or "node_modules" not in packages["roots"] or not theirs["lockfile_sha256"] or not theirs["config"] or not ours["packages_sha256"] or not ours["config"] or ours["installed"] or ours["lockfile_sha256"] or theirs["packages_sha256"] or theirs["corrections"] or ours["corrections"]:
        return "what is recorded about a project is incomplete"
    if c.PLATFORMS[packages["platform"]] != (host["os"], host["architecture"]):
        return "the packages are those of another platform"
    return None


def selections_problem(session):
    if [(s["project"], s["chosen"]) for s in session["selections"]] != list(CHOSEN):
        return "the selections are not the intended ones in their order"
    for s, p in zip(session["selections"], session["provenance"]["projects"]):
        paths = [f["path"] for f in s["files"]]
        if s["commit"] != p["commit"]:
            return "the recorded outcomes are about another commit"
        if not len(set(paths)) == len(paths) == max(SIZES) or s["paths_sha256"] != prefixes(s["files"]) or s["chosen"] == "sha256" and h.in_order(paths) != paths or not all(f["passed"] for f in s["files"]):
            return "the test files are not the selected ones"
    return None


def attempt_problem(session, a):
    """Why what one attempt says about itself does not fit together, or None."""
    want, cpu = expected_rows(session, a["project"], a["test_files"]), (a["user_cpu_ns"], a["system_cpu_ns"])
    if (cpu[0] is None) != (cpu[1] is None) or not a["wall_ns"]:
        return "its times are incomplete"
    if a["outcomes"] is not None and [f["path"] for f in a["outcomes"]] != [f["path"] for f in want]:
        return "it ran other test files"
    right = a["outcomes"] is not None and same(a["outcomes"], want)
    if a["state"] == "completed":
        if a["failure"] or a["exit_status"] != 0 or None in cpu or not sum(cpu):
            return "it did not complete"
        return None if right else "its tests did not do what is recorded"
    if a["state"] == "interrupted":
        return "an interrupted command has no failure" if a["failure"] else None
    ok = {TOO_LONG: a["outcomes"] is None and cpu == (None, None) and a["exit_status"] is None, OUTLIVED: a["outcomes"] is None and cpu == (None, None), TESTS: a["outcomes"] is None and None not in cpu,
          OUTCOMES: a["outcomes"] is not None and not right, INPUTS: right, TOOL: True}
    return None if ok.get(a["failure"]) else "its failure does not follow from what it recorded"


def void_reasons(session, broken):
    """Every reason for being void that the attempts allow."""
    n, last = len(session["attempts"]), session["attempts"][-1] if session["attempts"] else None
    if last and last["state"] != "completed":
        return ["command %d %s" % (n, "was interrupted" if last["state"] == "interrupted" else "failed")]
    if broken:
        return ["command %d did not keep to the conditions" % n]
    return [x % "before command %d" % (n + 1) for x in BEFORE] if n < len(session["plan"]) else [x % "after the last command" for x in AFTER]


def problem(session, name):
    """Why a session is not sound, or None. One that honestly failed is sound: it is void, and published as such.
    Everything is judged by what the session itself holds, also when this checkout has other pins or other
    recorded outcomes by now. `inapplicable` compares it with those."""
    if not isinstance(session, dict) or session.get("schema") != SCHEMA:
        return "the schema is not %s" % SCHEMA
    if set(session) != set(SESSION) | set(DERIVED):
        return "it does not have exactly the expected fields"
    wrong = v.mismatch({k: x for k, x in session.items() if k not in DERIVED}, SESSION, "session")
    if wrong:
        return wrong
    machine, attempts, state = session["machine"], session["attempts"], session["state"]
    if machine["label"] not in MACHINES or machine["mains_stated_by_operator"] or machine["note"] is not None:
        return "it is not from a declared machine"
    wrong = machine_problems(machine["label"], machine)
    if wrong:
        return "not an acceptable machine: %s" % "; ".join(wrong)
    if session["session"] != name:
        return "the file does not have the session's name"
    wrong = v.name_problem({"set": session["session"], "created_at": session["created_at"], "machine": machine, "kind": "part-c", "purpose": "acceptance", "earlier_sets": session["earlier_sessions"]})
    if wrong:
        return wrong.replace("set", "session")
    if not same(session["protocol"], protocol(machine["host"]["logical_cpus"])) or not same(session["plan"], plan()):
        return "the plan is not the one in the protocol"
    wrong = origin_problem(session) or selections_problem(session)
    if wrong:
        return wrong
    if not all(x["files"] for x in session["inputs"].values()):
        return "what the commands used is not recorded"
    if not same([{k: a[k] for k in PLANNED} for a in attempts], session["plan"][:len(attempts)]):
        return "the commands did not follow the plan"
    if any(a["state"] != "completed" for a in attempts[:-1]):
        return "it went on after a command that did not complete"
    for a in attempts:
        wrong = attempt_problem(session, a)
        if wrong:
            return "command %d: %s" % (a["number"], wrong)
    moments = [v.moment(t) for t in [session["created_at"]] + [a[k] for a in attempts for k in ("started_at", "ended_at", "checked_at")] + [session["finished_at"]] * (session["finished_at"] is not None)]
    if None in moments or moments != sorted(moments):
        return "the commands did not run one after another"
    if [a["sha256"] for a in attempts] != digests(session):
        return "an attempt, or what was planned, is not what was recorded"
    times = [(a["wall_ns"], a["user_cpu_ns"], a["system_cpu_ns"]) for a in attempts]
    if len(set(times)) != len(times):
        return "two commands have exactly the same times"
    broken = {a["number"]: condition_problems(session, a) for a in attempts if a["state"] == "completed"}
    broken = {n: found for n, found in broken.items() if found}
    # The last command of a void session may have broken a condition. That is what made it void.
    allowed = {attempts[-1]["number"]} if attempts and state == "void" else set()
    if set(broken) - allowed:
        number = min(set(broken) - allowed)
        return "command %d: %s" % (number, "; ".join(broken[number]))
    if (state == "in_progress") != (session["finished_at"] is None) or (state == "void") != (session["void_reason"] is not None):
        return "its state contradicts itself"
    if state == "void" and session["void_reason"] not in void_reasons(session, bool(broken)):
        return "the reason for which it is void does not follow from its commands"
    if state != "void" and any(a["state"] != "completed" for a in attempts) or state == "complete" and len(attempts) != len(session["plan"]):
        return "its state does not follow from its commands"
    if not same(session["results"], results(session) if state == "complete" else None):
        return "its results do not follow from its samples"
    return None


def read(path):
    """The session and why it cannot be used, or None. The session is None when nothing can be said about it."""
    try:
        with open(path, "rb") as f:
            session = v.parse(f.read())
    except (OSError, ValueError, RecursionError) as e:
        return None, "it cannot be read: %s" % type(e).__name__
    try:
        wrong = problem(session, os.path.basename(path)[:-len(".json")] if path.endswith(".json") else "")
    except (AttributeError, KeyError, TypeError, ArithmeticError, IndexError, ValueError):
        wrong = "a part is missing or of another kind"
    return (session if not wrong else None), wrong


def private_problem(session):
    """Only the machine that makes a session knows its own names."""
    free = json.dumps([session["machine"], session["python"], session["provenance"]["projects"], [(a["before"], a["after"]) for a in session["attempts"]]]).lower()
    if any(re.search(r"(?<![a-z0-9])%s(?![a-z0-9])" % re.escape(w), free) for w in v.private_words()) or re.search(r'"/|(?<=\s)/\w', json.dumps(session)):
        return "it holds a path, or this machine's or user's name"
    return None


# --- What a session says about part C --------------------------------------------------------------------

def commit_problem(session):
    """Whether the programs that measured are those of the commit that the session names, and that is in this
    checkout's history."""
    origin = session["provenance"]
    commit = origin["source"]["commit"]
    try:
        c.command(["git", "--no-replace-objects", "merge-base", "--is-ancestor", commit, "HEAD"], ROOT)
        tree = c.command(["git", "--no-replace-objects", "rev-parse", commit + ":src"], ROOT).strip()
    except c.Stop:
        return "its commit is not in the history of this checkout"
    for path, sha256 in origin["files"].items():
        done = subprocess.run(["git", "--no-replace-objects", "cat-file", "blob", "%s:%s" % (commit, path)], cwd=ROOT, env=c.quiet_env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        if done.returncode or hashlib.sha256(done.stdout).hexdigest() != sha256:
            return "%s was not the one of its commit" % path
    return None if tree == origin["source"]["source_tree"] else "its source was not the one of its commit"


def pinned_tools(host):
    """{name: the digest that src/toolchain.blood pins for this system and processor}"""
    text = v.text_of(os.path.join(ROOT, "src", "toolchain.blood")) or ""
    platform_ = re.escape("%s_%s" % (host["os"], host["architecture"]))
    return {name: found.group(1) for name in provenance.TOOLS for found in [re.search(r'name: "%s",[^}]*?\b%s: "([0-9a-f]{64})"' % (name, platform_), text)] if found}


def inapplicable(session):
    """Why a sound session does not say anything about the projects as this checkout has them, or None."""
    theirs, ours = session["provenance"]["projects"]
    ref = provenance.references_of(KIND, c.load("references.json"))[0]
    if (theirs["commit"], theirs["lockfile_sha256"], theirs["installed"]["sha256"]) != (ref["commit"], ref["lockfile_sha256"], (ref.get("installed_sha256") or {}).get(theirs["installed"]["platform"])):
        return "element-web or its packages are not the ones that are pinned now"
    if (ours["commit"], ours["packages_sha256"], session["inputs"]["generated"]["edited_blob"]) != (v.COMMIT, v.PACKAGES, EDITED_BLOB):
        return "the generated project or its edit is not the present one"
    if not same(session["selections"], expectations()):
        return "the test files or their recorded outcomes are not the present ones"
    if {name: t["sha256"] for name, t in session["provenance"]["tools"].items()} != pinned_tools(session["machine"]["host"]):
        return "the tools are not the ones that are pinned now"
    return commit_problem(session)


def judge(session):
    """The ten lines of part C: the seven that the recorded counts decide, and the three about CPU time from
    SESSION. Without one those three stay without evidence. The limits are those of loaded_scripts.py."""
    counted = [{k: x for k, x in s.items() if k not in ("no_case", "loaded_by", "transformations")} for s in c.load("expected", "scripts.json")["selections"]]
    limits, medians = scripts.part_c(counted)["limits"], {(x["project"], x["test_files"]): x["cpu_ns"]["median"] for x in session["results"]["commands"]} if session else {}
    for row, (measure, _, _, passes, _) in zip(limits, scripts.LINES):
        n = next((n for n in SIZES if measure == "CPU time of %d test files" % n), None)
        if n:
            value, primary = (medians.get((project, n)) for project in ("generated", "element-web"))
            row.update(value=value, primary=primary, verdict=scripts.verdict(value, primary, passes))
    return limits


def evidence(path):
    """The session, if it may decide the lines about CPU time. Otherwise a Stop that says why not."""
    session, wrong = read(path)
    require(not wrong, "not evidence: %s" % wrong)
    require(session["state"] == "complete", "not evidence: the session is %s" % ("void: %s" % session["void_reason"] if session["state"] == "void" else "incomplete"))
    label = session["machine"]["label"]
    require(MACHINES[label]["role"] == "decides", "not evidence for part C: a session of %s is only brought to review. `report` shows it" % label)
    wrong = inapplicable(session)
    require(not wrong, "not evidence for this checkout: %s" % wrong)
    others = [name for name, other in complete_sessions().items() if name != session["session"] and subject(other) == subject(session)]
    require(not others, "not evidence: %s is a complete session of the same, and only one may decide" % ", ".join(others))
    return session


# --- Showing --------------------------------------------------------------------------------------------

def seconds(ns):
    return "%.2f" % (ns / 1e9)


def markdown(session):
    machine = session["machine"]
    role = "This machine's session decides." if MACHINES[machine["label"]]["role"] == "decides" else "**For review only:** this machine's session decides nothing."
    out = ["### %s" % session["session"], "", "%s, %d CPUs, %s %s. Commit `%s`. %d of %d commands. %s" % (
        machine["host"]["cpu_model"], machine["host"]["logical_cpus"], machine["host"]["os"], machine["host"]["os_version"], session["provenance"]["source"]["commit"][:12], len(session["attempts"]), len(session["plan"]), role), "",
        {"complete": "**Complete.**", "void": "**VOID: %s.** Its samples give no median and no ratio." % session["void_reason"], "in_progress": "**INCOMPLETE.** Its samples give no median and no ratio."}[session["state"]], ""]
    if session["results"]:
        rows = {(x["project"], x["test_files"]): x for x in session["results"]["commands"]}
        out += ["Medians of six, in seconds:", "", "| Test files | CPU: generated | element-web | Ratio | Within a factor of 1.5 | Wall: generated | element-web | Ratio |", "|---|---|---|---|---|---|---|---|"]
        for r in session["results"]["ratios"]:
            ours, theirs = rows["generated", r["test_files"]], rows["element-web", r["test_files"]]
            out.append("| %d | %s | %s | %.3f | %s | %s | %s | %.3f |" % (r["test_files"], seconds(ours["cpu_ns"]["median"]), seconds(theirs["cpu_ns"]["median"]), r["cpu"], "yes" if r["cpu_within_factor"] else "**no**",
                                                                       seconds(ours["wall_ns"]["median"]), seconds(theirs["wall_ns"]["median"]), r["wall"]))
        out.append("")
        if MACHINES[machine["label"]]["role"] != "decides" and not all(r["cpu_within_factor"] for r in session["results"]["ratios"]):
            out += ["**A ratio is beyond 1.5 here, so it is brought to review.**", ""]
    show = lambda ns: "not known" if ns is None else seconds(ns)
    out += ["| Command | Round | Project | Test files | Waited, s | Load before | CPU: user, s | System, s | Wall, s | Other work, % of all CPUs | |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    out += ["| %d | %s | %s | %d | %.0f | %.2f | %s | %s | %s | %s | %s |" % (a["number"], a["round"] or "warmup", a["project"], a["test_files"], a["waited_s"], a["before"]["load_average"], show(a["user_cpu_ns"]), show(a["system_cpu_ns"]), seconds(a["wall_ns"]),
                                                                          "not known" if a["other_cpu_percent"] is None else "%.1f" % a["other_cpu_percent"], a["failure"] or a["state"]) for a in session["attempts"]]
    return "\n".join(out + [""])


def evaluation(session):
    limits = judge(session)
    out = ["Part C with the CPU times of %s, **in evaluation mode**. This enforces nothing and changes no result." % session["session"], "", "| | generated | element-web | Limit | |", "|---|---|---|---|---|"]

    def show(row, value):
        return "%s s" % seconds(value) if row["measure"].startswith("CPU time") else "%d of %d" % (value, row["of"]) if row["of"] else "{:,}".format(value)
    out += ["| %s | %s | %s | %s | %s |" % (row["measure"], show(row, row["value"]), show(row, row["primary"]), row["limit"], row["verdict"] if row["verdict"] == scripts.PASS else "**%s**" % row["verdict"]) for row in limits]
    return "\n".join(out + ["", "Together: **%s**." % scripts.together([row["verdict"] for row in limits]), ""])


# --- Commands -------------------------------------------------------------------------------------------

def check(paths):
    """Whether every one is sound, and no two hold the same commands."""
    good, seen = True, {}
    for path in paths:
        session, wrong = read(path)
        name = os.path.basename(path)
        for a in session["attempts"] if session else []:
            other = seen.setdefault((a["started_at"], a["wall_ns"], a["user_cpu_ns"], a["system_cpu_ns"]), name)
            if other != name:
                wrong = "it holds the same commands as %s" % other
        if wrong:
            print("%s: NOT USABLE: %s" % (name, wrong))
            good = False
            continue
        about = inapplicable(session)
        print("%s: ok, %s%s" % (name, session["state"], ": " + session["void_reason"] if session["void_reason"] else ""))
        if about:
            print("  It says nothing about this checkout: %s" % about)
    return good


def check_published():
    """Also that no session which an operator made earlier was left out."""
    names = sorted(os.listdir(PUBLISHED)) if os.path.isdir(PUBLISHED) else []
    good = check([os.path.join(PUBLISHED, name) for name in names])
    for name in names:
        session = read(os.path.join(PUBLISHED, name))[0]
        for missing in sorted(set(session["earlier_sessions"]) - {n[:-len(".json")] for n in names}) if session else []:
            print("%s: the earlier session %s is not published" % (name, missing))
            good = False
    if not names:
        print("no session is published")
    return good


def import_session(path):
    session, wrong = read(path)
    wrong = wrong or private_problem(session)
    require(not wrong, "not imported: %s" % wrong)
    target = os.path.join(PUBLISHED, session["session"] + ".json")
    require(not os.path.lexists(target), "not imported: %s is there already" % session["session"])
    others = [os.path.join(PUBLISHED, name) for name in sorted(os.listdir(PUBLISHED))] if os.path.isdir(PUBLISHED) else []
    require(check(others + [path]), "not imported")
    os.makedirs(PUBLISHED, exist_ok=True)
    save(target, session)
    print("imported %s" % session["session"])


def main(argv):
    parser = argparse.ArgumentParser(prog="timing.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("run").add_argument("--machine", required=True, choices=sorted(MACHINES))
    commands.add_parser("check").add_argument("sessions", nargs="*")
    commands.add_parser("report").add_argument("sessions", nargs="+")
    for name in ("evaluate", "import"):
        commands.add_parser(name).add_argument("session")
    args = parser.parse_args(argv)
    if args.command == "run":
        return run(args.machine)
    if args.command == "check":
        return 0 if (check(args.sessions) if args.sessions else check_published()) else 1
    if args.command == "import":
        import_session(args.session)
    if args.command == "report":
        for path in args.sessions:
            session, wrong = read(path)
            require(not wrong, "%s cannot be shown: %s" % (os.path.basename(path), wrong))
            print(markdown(session))
    if args.command == "evaluate":
        print(evaluation(evidence(args.session)))
    return 0


def start(argv):
    try:
        return main(argv)
    except (c.Stop, v.Stop) as e:
        sys.stderr.write("timing: %s\n" % e)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    # Once more from its own file, so that the digest is that of the bytes that do the work.
    sys.exit(c.program("validation/timing.py").start(sys.argv[1:]))
