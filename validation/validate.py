#!/usr/bin/env python3
"""Runs the experiments in docs/validation.md on one physical machine, and analyses them.

usage: validate.py run mix --machine LABEL [--note TEXT] [--mains] [--rehearsal]
       validate.py run repeat --files N --machine LABEL [--note TEXT] [--mains] [--rehearsal]
       validate.py check SET...           is each set whole, unchanged and safe to publish?
       validate.py import SET             check a set, then copy it to validation/results
       validate.py report SET...          the analysis as Markdown (--json for all of it)
       validate.py compare MIX_A MIX_B    how much a comparison depends on the number of test files

LABEL is a name you make up for the machine, such as `mac-m4`. It is published, so do not use the
machine's real name. --mains states that the machine is on mains power, where it cannot tell.
--rehearsal tries the tooling with two short runs, without waiting. Its times mean nothing.

This is a development tool. `redline` never runs it. It uses only Python's standard library.
"""
import os
import sys

if __name__ == "__main__":
    # Python looks beside the program first, so a file here could replace one of its own modules.
    beside = os.path.dirname(os.path.realpath(__file__))
    sys.path[:] = [p for p in sys.path if os.path.realpath(p) not in (beside, os.path.dirname(beside))]
import argparse
import collections
import ctypes
import ctypes.util
import datetime
import getpass
import hashlib
import json
import platform
import re
import shutil
import signal
import socket
import stat
import subprocess
import tempfile
import time
from fractions import Fraction

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PUBLISHED = os.path.join(HERE, "results")
LOCAL = os.path.join(ROOT, "results", "validation")
BINARY = os.path.join(ROOT, "build", "redline")
# The files of this repository that decide what a set measures. This program loads no other.
INPUTS = ("src", "package.blood", "Makefile", "scripts", "validation/validate.py")
SCHEMA = "redline.validation/5"
# Sets made before 2026-12-28. They lack `linux_power`, so none from Linux can show its power mode.
FIRST_SCHEMA = "redline.validation/1"
# Sets whose Redline still named the governor of Linux as its power mode, and no source.
GOVERNOR_SCHEMA = "redline.validation/2"
OLD_SCHEMAS = (FIRST_SCHEMA, GOVERNOR_SCHEMA)
# Sets of the present form, but still of the first generated project, whose tests load little.
LIGHT_SCHEMA = "redline.validation/3"
LIGHT_SCHEMAS = OLD_SCHEMAS + (LIGHT_SCHEMA,)
# Sets of the present project, but whose Redline still gave `test-related` no time limit of its own.
ONE_LIMIT_SCHEMA = "redline.validation/4"
PAST_SCHEMAS = LIGHT_SCHEMAS + (ONE_LIMIT_SCHEMA,)
# What `redline doctor` has to call its report. Before this one, it had another meaning of the power mode.
DOCTOR = "redline.doctor/2"

# The protocol. docs/validation.md declares every number here, and a test compares the two.
SIZES = (1, 5, 15, 60, 400)
MIX = {"rounds": 5, "warmup": 2, "iterations": 6}
REPEAT = {"runs": 5, "warmup": 3, "iterations": 20}
REHEARSAL = {"runs": 2, "warmup": 1, "iterations": 1}
# Every size once in every round and once in every position.
FIRST_ROUND = (0, 1, 4, 2, 3)
QUIET_WAIT_S = 600
SPREAD_LIMIT = Fraction(5, 100)
JUDGED_FROM_NS = 100_000_000
SHARE_LIMIT = Fraction(60, 100)
SENSITIVITY_LIMIT = Fraction(10, 100)
# How far two clocks or two readings of one moment may differ before the evidence contradicts itself.
# In the first 35 runs they differed by less than 0.3 s.
CLOCK_SLACK_S = 5
# The only power modes that are known not to be low-power. `linux_mode` gives the same names.
POWER_MODES = ("normal", "high_power")
WAIT_SLACK_S = 1
# Why a set ends after a run that succeeded, but whose result is malformed or of another schema.
FORMLESS = "run %d gave no result of the form that this set needs"

# What the workload must be. Files: cases, files that load the edited module, digest of the paths.
# These are for SCHEMA and ONE_LIMIT_SCHEMA. A test compares them with the source, and timing.py reads three of them as literals.
SELECTIONS = {
    1: (30, 1, "3a84721476324efa8dcb95652ac62d26570156d58cfdaee387df26bfe0bb988e"),
    5: (187, 5, "a7ca82068cd8bfcdd3c379d6400e9a89e932c2bbc034cfc3f99b6a1d6070e84a"),
    15: (443, 15, "ecff1bae8a78a1988b2d6deeb10cdb96ceedf215f3942dc22405fd5f7df887bd"),
    60: (1505, 60, "4db6cd81cd53c552e2d3ad010d8a4e229f43bd276332e2ffb7ae1ae6559c5f1f"),
    400: (9311, 296, "4b2b935a6205adde27bc3a2a8d0c5aba89b500afc89cad9468660bd3e42d1eff"),
}
COMMIT = "08408e0a52dc0d3e9efd61bc356372a9cff520bf"
PACKAGES = "278b48333d1ed6514a045180e8f6acd2a320d3e022145e7aeade173418b59e0e"
BUNDLE = "f7a163478b80593e472b01e3f47d33c8a79497e5d205834505f3a985b47daae9"
# The cases of the edited module's own test file, and how many fail before the logic is fixed.
ONE_FILE = (30, 3)
Fixture = collections.namedtuple("Fixture", "selections commit packages bundle one_file")
# The same for LIGHT_SCHEMAS. This is history: it never changes, whatever becomes of the project.
LIGHT = Fixture(
    selections={
        1: (44, 1, "3a84721476324efa8dcb95652ac62d26570156d58cfdaee387df26bfe0bb988e"),
        5: (159, 5, "927753183bcb15515373abccbd7c985e5db21be7590673c50635708da88d74ab"),
        15: (473, 15, "881da895f26f55fff580c99d2b0b220d6e2077b92d223018db69beeda79033ec"),
        60: (1434, 60, "219ed8024d1eb7794302612a2da4b65b5e55c9f5afb0f8d38c05171ab4e4dbc6"),
        400: (7791, 85, "640e6ce36634791f60b83ed0ce1030529b3820e33926a52f3d7534b0231908f8"),
    },
    commit="9a2144a5f2c59d815f6ec2c11dbed3d5530e156e",
    packages="f72295d950c8ff1bee57bb76a054a9acf211c3efe8e0f23a733e1214cf086d09",
    bundle="b070f83e174529723bad409199691bdd5f57a259e6d774a21f8f4e5fc9b199fb",
    one_file=(44, 8),
)
TOOLS = {"typescript": "7.1.2", "node": "24.24.0", "esbuild": "0.28.2"}
STEPS = [("create-worktree", "worktree_add"), ("find-code", "search"), ("change-type", "edit"), ("typecheck-broken", "typecheck"), ("fix-type", "edit"),
         ("typecheck-fixed", "typecheck"), ("test-one-broken", "test"), ("fix-logic", "edit"), ("test-one-fixed", "test"), ("test-related", "test"),
         ("build", "build"), ("review-diff", "diff"), ("remove-worktree", "worktree_remove")]
MEASURES = [step for step, _ in STEPS] + ["total"]
# How long Redline lets a command run, in ms: every one, and that of `test-related` by its number of
# files. Sets of ONE_LIMIT_SCHEMA have only the first. Those of LIGHT_SCHEMAS have only that field too, but
# its value was never checked. A test compares these numbers with the source.
TIMEOUT_MS = 120_000
RELATED_TIMEOUT_MS = {1: 120_000, 5: 120_000, 15: 120_000, 60: 120_000, 400: 1_800_000}


class Stop(Exception):
    """Something that makes a figure untrustworthy, or a set impossible to start."""


# --- What a document may hold -----------------------------------------------------------------------
# A set may come from somebody else and is published, so every key and every text must be a known one.

class Maybe:
    def __init__(self, spec):
        self.spec = spec


WHOLE, NUMBER, BOOLEAN = object(), object(), object()
# No slash, so no path; and short.
WORDS = re.compile(r"[A-Za-z0-9 .,:;()@+_%'*=-]{0,160}")
# Redline's own sentences may name Apple's Git.
SENTENCE = re.compile(r"(?:[A-Za-z0-9 .,:;()@+_%'\"*=>-]|/usr/bin/git|-?/-?(?=\s))*")
SHA256, GIT_ID = re.compile(r"[0-9a-f]{64}"), re.compile(r"[0-9a-f]{40}")
TIME = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z")
LABEL = re.compile(r"[a-z0-9][a-z0-9-]{0,23}")
SET_ID = re.compile(r"\d{4}-\d\d-\d\d-[a-z0-9][a-z0-9-]{0,60}")
TEST_PATH = re.compile(r"test(/[a-z0-9-]+)+\.test\.ts")
STATISTICS = {"samples": WHOLE, "median_ns": WHOLE, "min_ns": WHOLE, "max_ns": WHOLE, "mad_ns": WHOLE}
HOST = {"os": re.compile("macos|linux"), "os_version": Maybe(WORDS), "kernel_version": Maybe(WORDS), "architecture": Maybe(WORDS), "cpu_model": Maybe(WORDS),
        "logical_cpus": Maybe(WHOLE), "performance_cpus": Maybe(WHOLE), "efficiency_cpus": Maybe(WHOLE), "memory_bytes": Maybe(WHOLE),
        "power_mode": Maybe(WORDS), "power_source": Maybe(re.compile("ac|battery"))}
RESULT = {
    "schema": re.compile(r"redline\.experimental\.typescript/2"), "redline_version": WORDS, "status": re.compile("completed|failed|interrupted"), "started_at": TIME,
    "workload": {"name": WORDS, "experimental": BOOLEAN, "version": Maybe(WHOLE), "activity": WORDS},
    "configuration": {"iterations": WHOLE, "warmup_iterations": WHOLE, "concurrency": WHOLE, "cache_state": WORDS, "command_timeout_ms": WHOLE, "test_related_timeout_ms": WHOLE},
    "fixture": {"commit": GIT_ID, "packages_sha256": SHA256, "shape": {k: WHOLE for k in ("sources", "tests", "packages", "declaration_lines", "library_modules", "seed")},
                "files": WHOLE, "bytes": WHOLE, "edited_file": re.compile(r"src(/[a-z0-9-]+)+\.ts"), "broken_blob": GIT_ID, "fixed_blob": GIT_ID, "corrected_blob": GIT_ID,
                "search_matches": WHOLE, "expected_diagnostics": WHOLE},
    "tests": {"one_file": TEST_PATH, "one_cases": WHOLE, "one_expected_failures": WHOLE,
              "related": {"files": WHOLE, "loading_edited_module": WHOLE, "cases": WHOLE, "sha256": SHA256, "paths": [TEST_PATH]}},
    "bundle": {"entry": re.compile(r"src/main\.ts"), "sha256": SHA256}, "setup": {"fixture_ns": WHOLE},
    "parallelism": {"profile": WORDS, "logical_cpus": Maybe(WHOLE), "performance_cpus": Maybe(WHOLE), "efficiency_cpus": Maybe(WHOLE), "available_parallelism": Maybe(WHOLE),
                    "tools": [{"tool": WORDS, "steps": [WORDS], "requested": Maybe(WHOLE), "documented_limit": Maybe(WHOLE), "limit_basis": WORDS, "observed": Maybe(WHOLE)}]},
    "environment": {"host": HOST, "storage": {"filesystem": Maybe(WORDS), "free_bytes": Maybe(WHOLE)},
                    "git": {"program": re.compile(r"/usr/bin/git|/usr/local/bin/git|/opt/homebrew/bin/git|/bin/git|<custom>"), "version": WORDS, "apple_launcher": BOOLEAN},
                    "load_average_before": Maybe(NUMBER), "load_average_after": Maybe(NUMBER)},
    "tools": [{"name": WORDS, "version": WORDS, "state": WORDS}],
    "git_start": Maybe({"samples_ns": [WHOLE], "summary": STATISTICS}),
    "iterations": [{"index": WHOLE, "warmup": BOOLEAN, "status": re.compile("completed|failed|interrupted"),
                    "steps": [{"step": WORDS, "category": WORDS, "duration_ns": WHOLE}], "total_ns": Maybe(WHOLE),
                    "failure": Maybe({"step": WORDS, "category": Maybe(WORDS), "reason": WORDS, "detail": SENTENCE})}],
    "summary": [{"step": WORDS, "category": Maybe(WORDS), "statistics": STATISTICS}],
    "resources": [{"step": WORDS, "cpu_time_ns": Maybe(WHOLE), "cpus_kept_busy": Maybe(NUMBER), "peak_rss_bytes": Maybe(WHOLE)}],
    "warnings": [SENTENCE],
}
ONE_LIMIT_RESULT = dict(RESULT, schema=re.compile(r"redline\.experimental\.typescript/1"), configuration={k: x for k, x in RESULT["configuration"].items() if k != "test_related_timeout_ms"})
OLD_RESULT = dict(ONE_LIMIT_RESULT, schema=re.compile(r"redline\.experimental\.typescript/0"))
# What Linux says about its power, each the same on every CPU or null. See `linux_mode`. A machine may
# have no platform profile. One that is there and could not be read is null too, and says so.
GOVERNOR_POWER = {"driver": Maybe(WORDS), "governor": Maybe(WORDS), "energy_preference": Maybe(WORDS), "platform_profile": Maybe(WORDS), "battery": Maybe(BOOLEAN)}
# A CPU frequency driver's name as the kernel's own are: one word. Every such name but two has the ordinary
# rule, so no other text may pass for one. Sets of GOVERNOR_SCHEMA are still read without this.
DRIVER = re.compile(r"[A-Za-z]([A-Za-z0-9_-]{0,30}[A-Za-z0-9])?")
LINUX_POWER = dict(GOVERNOR_POWER, driver=Maybe(DRIVER), platform_profile_unreadable=BOOLEAN)
FIRST_CONDITIONS = {"load_average": NUMBER, "power_source": Maybe(re.compile("ac|battery")), "power_mode": Maybe(WORDS), "speed_limit_percent": Maybe(WHOLE), "throttle_events": Maybe(WHOLE)}
GOVERNOR_CONDITIONS = dict(FIRST_CONDITIONS, linux_power=Maybe(GOVERNOR_POWER))
CONDITIONS = dict(FIRST_CONDITIONS, linux_power=Maybe(LINUX_POWER))
PLANNED = {"number": WHOLE, "round": WHOLE, "test_files": WHOLE}
ATTEMPT = dict(PLANNED, state=re.compile("completed|failed|interrupted"), file=re.compile(r"attempt-\d\d\.json"), sha256=SHA256, exit_status=WHOLE,
               waited_s=NUMBER, started_at=TIME, ended_at=TIME, wall_ns=WHOLE, cpu_ns=WHOLE, other_cpu_percent=Maybe(NUMBER), before=CONDITIONS, after=CONDITIONS)
MANIFEST = {
    "schema": re.compile(re.escape(SCHEMA)), "set": SET_ID, "kind": re.compile("mix|repeat"), "purpose": re.compile("acceptance|rehearsal"), "created_at": TIME,
    "earlier_sets": [SET_ID],
    "protocol": {"warmup": WHOLE, "iterations": WHOLE, "quiet_below_load": NUMBER, "quiet_wait_s": WHOLE},
    "source": {"commit": GIT_ID, "source_tree": GIT_ID, "changed_files": BOOLEAN, "compiler": WORDS, "binary_sha256": SHA256},
    "machine": {"label": LABEL, "host": HOST, "model": Maybe(WORDS), "virtual": Maybe(BOOLEAN), "container": BOOLEAN, "shared_ci": BOOLEAN, "mains_stated_by_operator": BOOLEAN, "note": Maybe(WORDS)},
    "plan": [PLANNED], "attempts": [ATTEMPT], "state": re.compile("in_progress|complete|void"), "void_reason": Maybe(WORDS),
}
# For each schema of a set: its manifest, and the only kind of result that may be in it.
FORMS = {SCHEMA: (MANIFEST, RESULT)}
for old in (LIGHT_SCHEMA, ONE_LIMIT_SCHEMA):
    FORMS[old] = dict(MANIFEST, schema=re.compile(re.escape(old))), ONE_LIMIT_RESULT
for old, seen in ((FIRST_SCHEMA, FIRST_CONDITIONS), (GOVERNOR_SCHEMA, GOVERNOR_CONDITIONS)):
    FORMS[old] = dict(MANIFEST, schema=re.compile(re.escape(old)), attempts=[dict(ATTEMPT, before=seen, after=seen)]), OLD_RESULT


def mismatch(value, spec, at="document"):
    """The first place where `value` is not what `spec` allows. It never repeats the value."""
    if isinstance(spec, Maybe):
        return None if value is None else mismatch(value, spec.spec, at)
    if isinstance(spec, dict):
        if not isinstance(value, dict) or set(value) != set(spec):
            return "%s does not have exactly the expected fields" % at
        return next((m for m in (mismatch(value[k], spec[k], "%s.%s" % (at, k)) for k in spec) if m), None)
    if isinstance(spec, list):
        if not isinstance(value, list):
            return "%s is not a list" % at
        return next((m for m in (mismatch(v, spec[0], "%s[%d]" % (at, i)) for i, v in enumerate(value)) if m), None)
    if spec is BOOLEAN:
        ok = isinstance(value, bool)
    elif spec is WHOLE:
        ok = isinstance(value, int) and not isinstance(value, bool) and value >= 0
    elif spec is NUMBER:
        ok = isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < float("inf")
    else:
        ok = isinstance(value, str) and spec.fullmatch(value) is not None
    return None if ok else "%s is not an allowed value" % at


def parse(data):
    """JSON without repeated keys, which would hide one of the two values, and without NaN."""
    def pairs(items):
        if len({k for k, _ in items}) != len(items):
            raise ValueError("a repeated key")
        return dict(items)

    def refuse(_):
        raise ValueError("not a number")
    return json.loads(data.decode("utf-8"), object_pairs_hook=pairs, parse_constant=refuse)


# --- Statistics -------------------------------------------------------------------------------------

def median(values):
    v = sorted(values)
    return Fraction(v[(len(v) - 1) // 2] + v[len(v) // 2]) / 2


def mad(values):
    middle = median(values)
    return median([abs(v - middle) for v in values])


def samples_of(result, measure):
    """The measured samples of a step, or of the total, in order."""
    out = []
    for i in result["iterations"]:
        if not i["warmup"]:
            out.append(i["total_ns"] if measure == "total" else next(s["duration_ns"] for s in i["steps"] if s["step"] == measure))
    return out


def center_and_spread(run_medians):
    """The spread is None for one run, which cannot show any."""
    center = median(run_medians)
    return center, (max(run_medians) - min(run_medians)) / center if len(run_medians) > 1 else None


# --- Checking one result and one set ----------------------------------------------------------------

def fixture_of(schema):
    """The generated project that a set of this schema is about. Its manifest decides, never its results:
    a set about another project is refused, and not read as one of that project."""
    return LIGHT if schema in LIGHT_SCHEMAS else Fixture(SELECTIONS, COMMIT, PACKAGES, BUNDLE, ONE_FILE)


def result_problems(result, files, protocol, fixture):
    """Why `result` is not a finished run of the expected workload with `fixture`."""
    out = []

    def need(ok, what):
        if not ok:
            out.append(what)
    cases, loading, digest = fixture.selections[files]
    related, config = result["tests"]["related"], result["configuration"]
    need(result["status"] == "completed", "it did not complete")
    need(result["workload"] == {"name": "typescript-edit-and-verify", "experimental": True, "version": None, "activity": "continuous"}, "another workload")
    need((config["warmup_iterations"], config["iterations"], config["concurrency"]) == (protocol["warmup"], protocol["iterations"], 1), "another configuration")
    need((result["fixture"]["commit"], result["fixture"]["packages_sha256"]) == (fixture.commit, fixture.packages), "another fixture")
    need((related["files"], related["cases"], related["loading_edited_module"], related["sha256"]) == (files, cases, loading, digest), "another selection of test files")
    need(len(related["paths"]) == files and hashlib.sha256("".join(p + "\n" for p in related["paths"]).encode()).hexdigest() == digest, "the test paths do not have the recorded digest")
    need((result["tests"]["one_cases"], result["tests"]["one_expected_failures"]) == fixture.one_file, "other tests for the edited module")
    need(result["bundle"]["sha256"] == fixture.bundle, "another bundle")
    need({t["name"]: t["version"] for t in result["tools"]} == TOOLS and all(t["state"] == "ready" for t in result["tools"]) and len(result["tools"]) == len(TOOLS), "other tools")
    need(result["parallelism"]["profile"] == "default" and all(t["requested"] is None for t in result["parallelism"]["tools"]), "a tool's parallelism was set")
    rows = result["iterations"]
    need([r["index"] for r in rows] == list(range(protocol["warmup"] + protocol["iterations"])), "not every iteration is there once")
    need([r["warmup"] for r in rows] == [n < protocol["warmup"] for n in range(len(rows))], "the warmups are not the first iterations")
    whole = all(r["status"] == "completed" and r["failure"] is None and [(s["step"], s["category"]) for s in r["steps"]] == STEPS for r in rows)
    need(whole, "an iteration does not have every step once")
    if whole and not out:
        need(all(r["total_ns"] == sum(s["duration_ns"] for s in r["steps"]) for r in rows), "a total is not the sum of its steps")
        need(all(s["duration_ns"] > 0 for r in rows for s in r["steps"]), "a step took no time")
        summary = {s["step"]: s["statistics"] for s in result["summary"]}
        need([s["step"] for s in result["summary"]] == MEASURES, "the summary does not have every step once")
        if not out:
            need(all(abs(summary[m]["median_ns"] - median(samples_of(result, m))) < 1 and summary[m]["samples"] == protocol["iterations"] for m in MEASURES), "the summary does not follow from the samples")
    return out


def limits_problem(config, files, schema):
    """Whether Redline's time limits were other ones than those for a run with this many files, in a set
    of this schema. A run that failed had them too, so its result has to say the same. Sets of LIGHT_SCHEMAS
    are read as they always were: any whole number, which only has to be the same in all runs of one size."""
    if schema in LIGHT_SCHEMAS:
        return None
    want = {"command_timeout_ms": TIMEOUT_MS}
    if schema != ONE_LIMIT_SCHEMA:
        want["test_related_timeout_ms"] = RELATED_TIMEOUT_MS[files]
    return None if {k: x for k, x in config.items() if k.endswith("_timeout_ms")} == want else "other time limits"


def mix_plan(rounds):
    return [{"number": r * len(SIZES) + c + 1, "round": r + 1, "test_files": SIZES[(k + r) % len(SIZES)]} for r in range(rounds) for c, k in enumerate(FIRST_ROUND)]


def repeat_plan(files, runs):
    return [{"number": n + 1, "round": n + 1, "test_files": files} for n in range(runs)]


def plan_problem(manifest):
    kind, plan, protocol = manifest["kind"], manifest["plan"], manifest["protocol"]
    got = {"warmup": protocol["warmup"], "iterations": protocol["iterations"]}
    if manifest["purpose"] == "rehearsal":
        return None
    if kind == "mix":
        ok = plan == mix_plan(MIX["rounds"]) and got == {k: MIX[k] for k in got}
    else:
        ok = bool(plan) and plan[0]["test_files"] in SIZES and plan == repeat_plan(plan[0]["test_files"], REPEAT["runs"]) and got == {k: REPEAT[k] for k in got}
    # The limit follows from the machine. The manifest only repeats it.
    cpus = manifest["machine"]["host"]["logical_cpus"]
    quiet = cpus is not None and cpus > 0 and protocol["quiet_below_load"] == cpus / 4
    return None if ok and quiet and protocol["quiet_wait_s"] == QUIET_WAIT_S else "the plan is not the one in the protocol"


def moment(stamp):
    form = "%Y-%m-%dT%H:%M:%S.%fZ" if "." in stamp else "%Y-%m-%dT%H:%M:%SZ"
    try:
        # Redline writes nanoseconds, which Python does not read.
        return datetime.datetime.strptime(re.sub(r"(\.\d{6})\d+", r"\1", stamp), form)
    except ValueError:
        return None


def seconds(first, second):
    """From the one time to the other. None when one of them is no real time."""
    a, b = moment(first), moment(second)
    return (b - a).total_seconds() if a and b else None


def linux_mode(power):
    """The power mode that Linux's settings amount to, or None when they do not say.

    The governor alone does not tell. With a driver that lets the processor choose its speed,
    `powersave` is the ordinary governor and the energy preference decides. With any other driver,
    `powersave` holds the lowest speed."""
    if power is None or power.get("platform_profile_unreadable"):
        return None
    if power["platform_profile"] in ("low-power", "quiet", "cool"):
        return "low_power"
    if power["platform_profile"] not in (None, "balanced", "balanced-performance", "performance"):
        return None
    if power["driver"] in ("intel_pstate", "amd-pstate-epp"):
        if power["governor"] not in ("powersave", "performance"):
            return None
        return {"power": "low_power", "balance_power": "low_power", "balance_performance": "normal", "performance": "high_power"}.get(power["energy_preference"])
    if power["driver"] is None:
        return None
    return {"powersave": "low_power", "performance": "high_power", "schedutil": "normal", "ondemand": "normal", "conservative": "normal"}.get(power["governor"])


def power_problems(state, stated):
    """What one reading shows against the condition "mains power, and no low-power mode". What is not
    known counts against it. The operator's word replaces only a missing power source, and only on a
    machine without a battery."""
    out, linux = [], state.get("linux_power")
    if state["power_source"] == "battery":
        out.append("it is on battery")
    if state["power_source"] is None and not (stated and linux is not None and linux["battery"] is False):
        out.append("its power source is unknown" + (": pass --mains if it is on mains power" if linux is not None and linux["battery"] is False else ""))
    if state["power_mode"] == "low_power":
        out.append("it is in low power mode")
    elif state["power_mode"] is None:
        out.append("whether it is in a low power mode is unknown")
    elif state["power_mode"] not in POWER_MODES:
        out.append("its power mode is not a known one")
    return out


def doctor_problems(machine, state):
    """Whether `redline doctor`, asked before the set, saw the power that this tool then saw. Only for
    Linux, where each has its own reader."""
    if machine["host"]["os"] != "linux":
        return []
    return ["`redline doctor` saw another power %s" % what for what in ("source", "mode") if machine["host"]["power_" + what] != state["power_" + what]]


def condition_problems(manifest, a, result):
    """What the recorded evidence of one attempt shows against the protocol's conditions. The runner
    asks the same after every run, and ends the set as void, so an honest set never fails here."""
    old = manifest.get("schema") in OLD_SCHEMAS
    out, host, protocol = [], manifest["machine"]["host"], manifest["protocol"]

    def need(ok, what):
        if not ok:
            out.append(what)
    for when, state in (("before", a["before"]), ("after", a["after"])):
        out.extend("%s it ran: %s" % (when, p) for p in power_problems(state, manifest["machine"]["mains_stated_by_operator"]))
        if host["os"] == "linux":
            linux = state.get("linux_power")
            need(linux is not None and linux_mode(linux) == state["power_mode"], "%s it ran: the power mode does not follow from Linux's settings" % when)
            need(not (linux or {}).get("platform_profile_unreadable") or linux["platform_profile"] is None, "%s it ran: Linux's settings name a platform profile that could not be read" % when)
        else:
            need(state.get("linux_power") is None, "%s it ran: Linux's settings on another system" % when)
    if a["number"] == 1 and not old:
        out.extend("before it ran: %s" % p for p in doctor_problems(manifest["machine"], a["before"]))
    # Load. `quiet_below_load` itself is checked with the plan.
    need(a["before"]["load_average"] < protocol["quiet_below_load"], "it started on a busy machine")
    # Time.
    earlier = [b for b in manifest["attempts"] if b["number"] < a["number"]]
    gap = seconds(earlier[-1]["ended_at"] if earlier else manifest["created_at"], a["started_at"])
    span = seconds(a["started_at"], a["ended_at"])
    need(a["waited_s"] <= protocol["quiet_wait_s"] + WAIT_SLACK_S, "it waited longer than the protocol allows")
    need(gap is not None and abs(gap - a["waited_s"]) <= CLOCK_SLACK_S, "the time since the run before is not the time it waited")
    need(span is not None and abs(span - a["wall_ns"] / 1e9) <= CLOCK_SLACK_S, "its start and end do not fit its duration")
    cpus = host["logical_cpus"]
    need(cpus is not None and a["cpu_ns"] <= 1.01 * cpus * a["wall_ns"], "it used more CPU time than there was")
    if result is None:
        return out
    # What Redline itself saw, against what this tool saw.
    seen, inside = result["environment"]["host"], seconds(a["started_at"], result["started_at"])
    need(inside is not None and span is not None and 0 <= inside <= span, "the result was not started during the attempt")
    # Making the fixture and every iteration, warmups included, come after the result's start.
    work = result["setup"]["fixture_ns"] + sum(max(i["total_ns"] or 0, sum(s["duration_ns"] for s in i["steps"])) for i in result["iterations"])
    need(work <= a["wall_ns"], "its iterations took longer than the attempt")
    left = seconds(result["started_at"], a["ended_at"])
    need(left is not None and work / 1e9 <= left + CLOCK_SLACK_S, "the attempt ended before the result's work can have been done")
    load = result["environment"]["load_average_before"]
    # Both read the load within a second. The kernel may update it once in between, which with every
    # CPU busy adds 8% of the number of CPUs.
    need(load is not None and cpus is not None and load < protocol["quiet_below_load"] + 0.08 * cpus, "Redline saw a busy machine, or did not see the load")
    # Redline reads these at the end. In the old sets it reported no power source on Linux, and the
    # governor as mode.
    named = old and host["os"] == "linux"
    need(seen["power_source"] == a["after"]["power_source"] or named and seen["power_source"] is None, "Redline saw another power source")
    mode = (a["after"].get("linux_power") or {}).get("governor") if named else a["after"]["power_mode"]
    need(mode is not None and seen["power_mode"] == mode, "Redline saw another power mode")
    return out


def void_problem(manifest, broken, formless=False):
    """Whether the reason that a void set gives follows from its attempts. `broken` says whether the
    last one broke a condition, and `formless` whether its result does not have the set's form, which
    `read_set` refuses anyway. Without this, a finished set could be called void for its result."""
    n, last = len(manifest["attempts"]), manifest["attempts"][-1] if manifest["attempts"] else None
    if last and last["state"] != "completed":
        allowed = ["run %d was interrupted" % n if last["state"] == "interrupted" else "run %d failed" % n]
    elif broken:
        allowed = ["power conditions changed during run %d" % n, "run %d did not keep to the conditions" % n]
    elif formless:
        allowed = [FORMLESS % n]
    elif n < len(manifest["plan"]):
        allowed = ["interrupted while waiting for run %d" % (n + 1), "the machine did not become quiet before run %d" % (n + 1), "power conditions changed before run %d" % (n + 1)]
    else:
        allowed = []
    return None if manifest["void_reason"] in allowed else "the reason for which it is void does not follow from its attempts"


def name_problem(manifest):
    """The name says the day, machine, kind and number of the set, and the number says how many came
    before. A copy under another name, or a set that hides an earlier one, does not fit."""
    stem = "%s-%s-%s-" % (manifest["created_at"][:10], manifest["machine"]["label"], manifest["kind"])
    if manifest["purpose"] == "rehearsal":
        return None if manifest["set"] == stem + "rehearsal" else "the set's name does not follow from its contents"
    found = re.fullmatch(re.escape(stem) + r"([1-9]\d*)", manifest["set"])
    if not found:
        return "the set's name does not follow from its contents"
    earlier = [re.fullmatch(r"\d{4}-\d\d-\d\d-%s-%s-([1-9]\d*)" % (re.escape(manifest["machine"]["label"]), manifest["kind"]), s) for s in manifest["earlier_sets"]]
    if None in earlier or sorted(int(e.group(1)) for e in earlier) != list(range(1, int(found.group(1)))):
        return "the set does not name every earlier one of its kind"
    return None


def times_of(result):
    """The times of every whole iteration. Two iterations never agree in all 13 steps to the
    nanosecond, so one found twice is a copy, also when its file was rewritten or its date changed."""
    return [t for t in (tuple(s["duration_ns"] for s in i["steps"]) for i in result["iterations"]) if len(t) == len(STEPS)]


def share_a_run(first, second):
    """Whether two sets, each a manifest with its results, have a run or an iteration in common."""
    def marks(manifest, results):
        return {a["sha256"] for a in manifest["attempts"] if a["number"] in results} | {r["started_at"] for r in results.values()} | {t for r in results.values() for t in times_of(r)}
    return bool(marks(*first) & marks(*second))


def read_set(directory):
    """The manifest, the results by attempt number, and every reason not to trust the set. A set that
    honestly failed has no problems: it is void, and is published as such."""
    problems, results = [], {}
    try:
        with open(os.path.join(directory, "manifest.json"), "rb") as f:
            manifest = parse(f.read())
    except (OSError, ValueError) as e:
        return None, {}, ["manifest.json cannot be read: %s" % type(e).__name__]
    # A schema that is not known is refused as a wrong one of the present form.
    schema = manifest.get("schema") if isinstance(manifest, dict) else None
    form, expected = FORMS[schema if schema in PAST_SCHEMAS else SCHEMA]
    fixture = fixture_of(schema)
    wrong = mismatch(manifest, form, "manifest")
    if wrong:
        return None, {}, [wrong]
    plan, attempts, protocol = manifest["plan"], manifest["attempts"], manifest["protocol"]
    problems += filter(None, [plan_problem(manifest), name_problem(manifest)])
    if os.path.basename(os.path.abspath(directory)) != manifest["set"]:
        problems.append("the directory does not have the set's name")
    allowed = {"manifest.json"} | {a["file"] for a in attempts}
    present = set(os.listdir(directory))
    # If this script or the machine stopped during a run, that run's file is there, empty, and the
    # manifest does not know it. The set stays incomplete, and can be published as that.
    cut_off = "attempt-%02d.json" % (len(attempts) + 1)
    if manifest["state"] == "in_progress" and cut_off in present and os.path.getsize(os.path.join(directory, cut_off)) == 0:
        present.discard(cut_off)
    if present != allowed:
        problems.append("the directory does not hold exactly the listed files")
    if [{k: a[k] for k in PLANNED} for a in attempts] != plan[:len(attempts)]:
        problems.append("the attempts did not follow the plan")
    if [a["file"] for a in attempts] != ["attempt-%02d.json" % (n + 1) for n in range(len(attempts))]:
        problems.append("the attempts' files are not in order")
    if len({a["sha256"] for a in attempts}) != len(attempts):
        problems.append("two attempts have the same result")
    ends = [t for a in attempts for t in (a["started_at"], a["ended_at"])]
    if ends != sorted(ends):
        problems.append("the attempts did not run one after another")
    # Every attempt but the last must have completed, because nothing runs after a failure.
    if any(a["state"] != "completed" for a in attempts[:-1]):
        problems.append("the set went on after an attempt that did not complete")
    finished = len(attempts) == len(plan) and all(a["state"] == "completed" for a in attempts)
    if (manifest["state"] == "complete") != (finished and manifest["void_reason"] is None) or (manifest["state"] == "void") != (manifest["void_reason"] is not None):
        problems.append("the set's state does not follow from its attempts")
    started, hosts, broken = [], [], False
    for a in attempts:
        what = "attempt %d" % a["number"]
        try:
            with open(os.path.join(directory, a["file"]), "rb") as f:
                data = f.read()
        except OSError:
            problems.append("%s: its file cannot be read" % what)
            continue
        if hashlib.sha256(data).hexdigest() != a["sha256"]:
            problems.append("%s: its file has changed" % what)
        if not data and a["state"] != "completed":
            continue
        try:
            result = parse(data)
        except ValueError:
            problems.append("%s: not a JSON document" % what)
            continue
        wrong = mismatch(result, expected, what)
        if wrong:
            problems.append(wrong)
            continue
        if a["test_files"] not in fixture.selections:
            problems.append("%s: an unknown number of test files" % what)
            continue
        limits = limits_problem(result["configuration"], a["test_files"], schema)
        if limits:
            problems.append("%s: %s" % (what, limits))
        wrong = result_problems(result, a["test_files"], protocol, fixture)
        if a["state"] == "completed":
            problems += ["%s: %s" % (what, w) for w in wrong]
            if a["exit_status"] != 0:
                problems.append("%s: it completed with exit status %d" % (what, a["exit_status"]))
        elif not wrong and a["exit_status"] == 0:
            problems.append("%s: it is called %s, but it completed" % (what, a["state"]))
        started.append(result["started_at"])
        hosts.append({k: result["environment"]["host"][k] for k in ("os", "os_version", "kernel_version", "architecture", "cpu_model", "logical_cpus", "memory_bytes")})
        results[a["number"]] = result
    for a in attempts if manifest["purpose"] == "acceptance" else []:
        wrong = condition_problems(manifest, a, results.get(a["number"]) if a["state"] == "completed" else None)
        # The last run of a void set may have broken a condition. That is what made the set void.
        if manifest["state"] == "void" and a is attempts[-1]:
            broken = bool(wrong)
        else:
            problems += ["attempt %d: %s" % (a["number"], w) for w in wrong]
    if manifest["state"] == "void" and manifest["void_reason"] is not None:
        problems += filter(None, [void_problem(manifest, broken, bool(attempts) and attempts[-1]["number"] not in results)])
    if len(set(started)) != len(started):
        problems.append("two results started at the same moment")
    times = [t for r in results.values() for t in times_of(r)]
    if len(set(times)) != len(times):
        problems.append("two iterations have exactly the same times")
    if any(len({json.dumps(w, sort_keys=True) for w in same}) > 1 for same in workloads(manifest, results).values()):
        problems.append("the results are not of one workload")
    machine = {k: manifest["machine"]["host"][k] for k in hosts[0]} if hosts else None
    if any(h != machine for h in hosts):
        problems.append("the results are from different machines or systems")
    if manifest["purpose"] == "acceptance":
        problems += ["not an acceptable machine: " + w for w in ineligible(manifest["machine"], schema in OLD_SCHEMAS)]
        if manifest["source"]["changed_files"]:
            problems.append("the source had changes that are not in the recorded commit")
    return manifest, results, problems


def workloads(manifest, results):
    """For every number of test files: what each completed run of it measured, apart from its times
    and its machine."""
    out = {}
    for a in manifest["attempts"]:
        if a["state"] == "completed" and a["number"] in results:
            r = results[a["number"]]
            out.setdefault(a["test_files"], []).append({k: r[k] for k in ("schema", "redline_version", "workload", "configuration", "fixture", "tests", "bundle", "tools")})
    return out


def identity(manifest, results):
    """What two sets must share before any figure from one is put next to the other's. The load limit
    is left out, because it follows from the number of CPUs."""
    protocol = {k: x for k, x in manifest["protocol"].items() if k != "quiet_below_load"}
    return {"source": manifest["source"]["source_tree"], "compiler": manifest["source"]["compiler"], "protocol": protocol, "plan": manifest["plan"],
            "workload": {n: same[0] for n, same in workloads(manifest, results).items()}}


def hardware(manifest):
    host = manifest["machine"]["host"]
    return manifest["machine"]["model"], {k: host[k] for k in ("os", "architecture", "cpu_model", "logical_cpus", "memory_bytes")}


def trusted(directory):
    manifest, results, problems = read_set(directory)
    if problems:
        raise Stop("%s cannot be used:\n  %s" % (os.path.basename(os.path.abspath(directory)), "\n  ".join(problems)))
    return manifest, results


# --- Analysis ---------------------------------------------------------------------------------------

def number(value):
    return None if value is None else round(float(value), 6)


def describe(results):
    """For runs of the same configuration in order: every measure's run medians, center and spread."""
    out = []
    share_of = lambda r, m: median([Fraction(a, b) for a, b in zip(samples_of(r, m), samples_of(r, "total"))])
    for measure in MEASURES:
        medians = [median(samples_of(r, measure)) for r in results]
        center, spread = center_and_spread(medians)
        every = [s for r in results for s in samples_of(r, measure)]
        share = median([share_of(r, measure) for r in results])
        out.append({"measure": measure, "run_medians_ns": [number(m) for m in medians], "center_ns": number(center), "spread": number(spread),
                    "within_run_mad_ns": [number(mad(samples_of(r, measure))) for r in results], "min_ns": min(every), "max_ns": max(every),
                    "share_of_total": number(share), "over_share_limit": measure != "total" and share > SHARE_LIMIT,
                    "judged": measure == "total" or center >= JUDGED_FROM_NS, "within_limit": None if spread is None else spread <= SPREAD_LIMIT})
    return out


def analyse(directory):
    manifest, results = trusted(directory)
    selections = fixture_of(manifest["schema"]).selections
    out = {"set": manifest["set"], "kind": manifest["kind"], "purpose": manifest["purpose"], "state": manifest["state"], "void_reason": manifest["void_reason"],
           "machine": manifest["machine"], "source": manifest["source"], "attempts": len(manifest["attempts"]), "planned": len(manifest["plan"]),
           "conditions": [{"number": a["number"], "test_files": a["test_files"], "load_before": a["before"]["load_average"], "waited_s": a["waited_s"], "cpu_s": number(a["cpu_ns"] / 1e9),
                           "wall_s": number(a["wall_ns"] / 1e9), "other_cpu_percent": a["other_cpu_percent"]} for a in manifest["attempts"]]}
    done = [a for a in manifest["attempts"] if a["state"] == "completed"]
    by_size = collections.OrderedDict((n, [results[a["number"]] for a in done if a["test_files"] == n]) for n in SIZES)
    out["selections"] = [{"test_files": n, "cases": selections[n][0], "load_edited_module": selections[n][1], "runs": len(rs), "measures": describe(rs)} for n, rs in by_size.items() if rs]
    if manifest["kind"] == "repeat":
        passes = None
        if manifest["state"] == "complete" and manifest["purpose"] == "acceptance":
            passes = all(m["within_limit"] for m in out["selections"][0]["measures"] if m["judged"])
        out["repeatable"] = passes
    else:
        out["over_share_limit"] = [{"test_files": s["test_files"], "step": m["measure"], "share": m["share_of_total"]} for s in out["selections"] for m in s["measures"] if m["over_share_limit"]]
    return out


def compare(a, b):
    """How the ratio between two machines moves with the number of test files. The variation is the
    largest ratio over the smallest, minus one, so it is the same whichever machine comes first.

    It answers one question: does the ratio depend on that number? Meeting the limit does not show
    that a ranking by the total is valid. It takes nothing but two whole acceptance sets that have no
    run in common and measured the same thing."""
    (ma, ra), (mb, rb) = trusted(a), trusted(b)
    for m in (ma, mb):
        if m["purpose"] != "acceptance":
            raise Stop("%s is a rehearsal, and its times mean nothing" % m["set"])
        if m["kind"] != "mix" or m["state"] != "complete":
            raise Stop("%s is not a complete mix set" % m["set"])
    if share_a_run((ma, ra), (mb, rb)):
        raise Stop("the two sets hold the same runs")
    if ma["machine"]["label"] == mb["machine"]["label"]:
        raise Stop("both sets are from the same machine")
    if hardware(ma) == hardware(mb):
        raise Stop("nothing shows that the two sets are from different machines: model, processor and memory are the same")
    ours, theirs = identity(ma, ra), identity(mb, rb)
    different = [k for k in ours if ours[k] != theirs[k]]
    if different:
        raise Stop("the two sets do not have the same %s" % ", ".join(different))
    first, second = analyse(a), analyse(b)
    rows = []
    for x, y in zip(first["selections"], second["selections"]):
        tx, ty = x["measures"][-1]["center_ns"], y["measures"][-1]["center_ns"]
        rows.append({"test_files": x["test_files"], "first_ns": tx, "second_ns": ty, "ratio": Fraction(tx) / Fraction(ty)})
    ratios = [r["ratio"] for r in rows]
    variation = max(ratios) / min(ratios) - 1
    return {"first": ma["machine"]["label"], "second": mb["machine"]["label"], "rows": [dict(r, ratio=number(r["ratio"])) for r in rows], "variation": number(variation),
            "sensitivity_within_limit": variation <= SENSITIVITY_LIMIT, "order_reverses": min(ratios) < 1 < max(ratios)}


# --- Reports ----------------------------------------------------------------------------------------

def ms(ns):
    return "{:,.1f}".format(ns / 1e6)


def percent(share):
    return "%.1f%%" % (100 * share)


def set_markdown(a):
    host = a["machine"]["host"]
    out = ["### %s" % a["set"], "", "%s, %s CPUs, %s GiB, %s %s. Source tree `%s`. %d of %d runs. **%s**" % (
        host["cpu_model"], host["logical_cpus"], (host["memory_bytes"] or 0) // 2**30, host["os"], host["os_version"], a["source"]["source_tree"][:12], a["attempts"], a["planned"],
        {"complete": "Complete.", "void": "VOID: %s." % a["void_reason"], "in_progress": "INCOMPLETE."}[a["state"]]), ""]
    if a["purpose"] == "rehearsal":
        out += ["**A rehearsal of the tooling. These times mean nothing.**", ""]
    if a["machine"]["note"]:
        out += ["Operator's note: %s" % a["machine"]["note"], ""]
    if a["kind"] == "mix":
        sizes = [s["test_files"] for s in a["selections"]]
        rows = list(zip(*[s["measures"] for s in a["selections"]]))
        for title, cell in (("Center of the run medians, in ms", lambda m: ms(m["center_ns"])), ("Share of the total", lambda m: percent(m["share_of_total"])),
                            ("Spread between runs", lambda m: "one run" if m["spread"] is None else percent(m["spread"]))):
            out += ["| %s | %s |" % (title, " | ".join("%d files" % n for n in sizes)), "|---|%s" % ("---|" * len(sizes))]
            out += ["| `%s` | %s |" % (row[0]["measure"], " | ".join(cell(m) for m in row)) for row in rows] + [""]
        out += ["Over 60%% of the total: %s." % (", ".join("`%s` with %d files (%s)" % (o["step"], o["test_files"], percent(o["share"])) for o in a["over_share_limit"]) or "no step"), ""]
    else:
        for s in a["selections"]:
            out += ["%d test files." % s["test_files"], "", "| Step | Run medians, ms, in order | Center | Spread | Limit | Spread within runs (MAD), ms |", "|---|---|---|---|---|---|"]
            for m in s["measures"]:
                # One run shows no spread, so there is nothing to judge.
                verdict = "not decided" if m["spread"] is None else ("**pass**" if m["within_limit"] else "**FAIL**") if m["judged"] else ("short step" if m["within_limit"] else "short step: unsuitable for comparing machines")
                out.append("| `%s` | %s | %s | %s | %s | %s |" % (m["measure"], " / ".join(ms(v) for v in m["run_medians_ns"]), ms(m["center_ns"]), "one run" if m["spread"] is None else percent(m["spread"]), verdict,
                                                                 " / ".join(ms(v) for v in m["within_run_mad_ns"])))
            out.append("")
        out += ["**Repeatable: %s**" % {True: "PASS", False: "FAIL", None: "not decided, because the set is not complete acceptance data"}[a["repeatable"]], ""]
    out += ["| Run | Test files | Waited, s | Load before | Wall, s | CPU, s | Other work, % of all CPUs |", "|---|---|---|---|---|---|---|"]
    out += ["| %d | %d | %.0f | %.2f | %.0f | %.0f | %s |" % (c["number"], c["test_files"], c["waited_s"], c["load_before"], c["wall_s"], c["cpu_s"],
                                                             "not known" if c["other_cpu_percent"] is None else "%.1f" % c["other_cpu_percent"]) for c in a["conditions"]]
    return "\n".join(out + [""])


def compare_markdown(c):
    faster = lambda r: c["first"] if r["first_ns"] < r["second_ns"] else c["second"] if r["first_ns"] > r["second_ns"] else "neither"
    out = ["| Test files | %s, ms | %s, ms | Ratio | Faster |" % (c["first"], c["second"]), "|---|---|---|---|---|"]
    out += ["| %d | %s | %s | %.3f | %s |" % (r["test_files"], ms(r["first_ns"]), ms(r["second_ns"]), r["ratio"], faster(r)) for r in c["rows"]]
    limit = percent(SENSITIVITY_LIMIT)
    if c["sensitivity_within_limit"]:
        verdict = "**Sensitivity to the number of test files: within the limit.** The ratio varies by %s, and the limit is %s. This does not show that ranking machines by the total is valid." % (percent(c["variation"]), limit)
    else:
        verdict = "**Sensitivity to the number of test files: ABOVE THE LIMIT.** The ratio varies by %s, and the limit is %s. The total must not be used to rank machines." % (percent(c["variation"]), limit)
    order = "**Reversal: YES.** Which machine is faster depends on the number of test files." if c["order_reverses"] else "Reversal: none among these numbers of test files."
    return "\n".join(out + ["", verdict, "", order, ""])


# --- This machine -----------------------------------------------------------------------------------

def output(*args):
    try:
        done = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30, env={"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LC_ALL": "C"})
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.decode("utf-8", "replace").strip()


def text_of(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except OSError:
        return None


def virtual_and_container():
    """Whether this is a virtual machine (None when unknown), and whether it is a container."""
    if platform.system() == "Darwin":
        return {"0": False, "1": True}.get(output("sysctl", "-n", "kern.hv_vmm_present")), False
    kernel = (text_of("/proc/sys/kernel/osrelease") or "").lower()
    inside = os.path.exists("/.dockerenv") or os.path.exists("/run/.containerenv") or (output("systemd-detect-virt", "--container") or "none") != "none"
    if "microsoft" in kernel or re.search(r"^flags\s*:.*\bhypervisor\b", text_of("/proc/cpuinfo") or "", re.M):
        return True, inside
    found = output("systemd-detect-virt", "--vm")
    return (None if not found else found != "none"), inside


def machine_facts(label, note, mains):
    try:
        host = json.loads(subprocess.run([BINARY, "doctor", "--json"], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout)
    except (OSError, ValueError):
        raise Stop("cannot run build/redline doctor: use `make validate-mix` or `make validate-repeat`")
    if not isinstance(host, dict) or host.get("schema") != DOCTOR:
        raise Stop("build/redline is not the program of this source: its report is not %s" % DOCTOR)
    bad = [t["name"] for t in host["tools"] if t["state"] != "ready"]
    if bad:
        raise Stop("not ready: %s. Run `make tools`, or see `redline doctor`" % ", ".join(bad))
    virtual, container = virtual_and_container()
    model = output("sysctl", "-n", "hw.model") if platform.system() == "Darwin" else text_of("/sys/devices/virtual/dmi/id/product_name") or text_of("/proc/device-tree/model")
    model = model.strip("\0") if model else None
    return {"label": label, "host": host["host"], "model": model if model and WORDS.fullmatch(model) else None, "virtual": virtual, "container": container,
            "shared_ci": bool(os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS")), "mains_stated_by_operator": mains, "note": note}


def ineligible(machine, old=False):
    """Why this machine cannot give acceptance data. OLD is for the sets of OLD_SCHEMAS."""
    out = []
    if machine["virtual"] is not False:
        out.append("it is a virtual machine" if machine["virtual"] else "it is not known whether it is a virtual machine")
    if machine["container"]:
        out.append("it is a container")
    if machine["shared_ci"]:
        out.append("it is a CI machine")
    host = machine["host"]
    if host["os"] == "macos":
        out += power_problems(host, False)
    elif not old:
        # In the old sets, Redline named the governor of Linux here and no source, which says nothing.
        # What Linux says about a battery is not here. Every run's own readings have to show that the
        # operator's word may count, and `doctor_problems` that this source was unknown there too.
        out += power_problems(dict(host, linux_power={"battery": False}) if machine["mains_stated_by_operator"] else host, machine["mains_stated_by_operator"])
    return out


def setting(path):
    """One of Linux's settings. None only when there is no such file, and "" when there is one that
    cannot be read or does not hold a few plain words, so that the two are never confused."""
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read().strip(" \t\n\f\r")
    except FileNotFoundError:
        # A link that leads nowhere is there all the same.
        return "" if os.path.lexists(path) else None
    except (OSError, ValueError):
        return ""
    return text if WORDS.fullmatch(text) else ""


def names_in(directory):
    """The names in a directory, or None when it cannot be listed."""
    try:
        return sorted(os.listdir(directory))
    except OSError:
        return None


def supplies_facts(supplies):
    """Linux's power source, and whether the machine has a battery. Each is None unless it is certain.

    A mains adapter decides, and USB only where there is none. `ac` needs one that says it is online.
    `battery` needs a battery, all of them offline, and no entry that could be another adapter."""
    entries = names_in(supplies)
    if entries is None:
        return None, None
    battery, slot, unclear, adapters = False, False, False, {"Mains": [], "USB": []}
    for name in entries:
        read = lambda f: setting(os.path.join(supplies, name, f))
        scope = read("scope")
        # A mouse or a headset has a battery too, of which the scope is the device.
        if scope == "Device":
            continue
        kind = read("type") if scope in (None, "System", "Unknown") else ""
        if kind == "Battery":
            # A slot without a battery has an entry too, on some laptops. It is no evidence of one, and
            # does not make the machine one that never has any.
            present = read("present") in (None, "1")
            battery, slot = battery or present, slot or not present
        elif kind in adapters:
            adapters[kind].append(read("online"))
        else:
            unclear = True
    mains = adapters["Mains"]
    deciding = mains or adapters["USB"]
    offline = bool(deciding) and set(deciding) == {"0"}
    source = "ac" if "1" in mains or "1" in deciding and not unclear else "battery" if offline and battery and not unclear else None
    # That there is no battery is what lets the operator's word count. So nothing may speak against it:
    # an adapter that does not work, on a machine that runs, contradicts it.
    doubt = slot or unclear or mains and "1" not in mains or set(adapters["USB"]) - {"0", "1"}
    return source, True if battery else None if doubt else False


def linux_power(root="/sys"):
    """Linux's power source, and the settings that make its power mode. `redline.platform.linux_power`
    reads the same files by the same rules, and both are tested with testdata/linux-power.json."""
    source, battery = supplies_facts(os.path.join(root, "class/power_supply"))
    cpus, policies = os.path.join(root, "devices/system/cpu"), []
    for name in names_in(cpus) or []:
        if re.fullmatch(r"cpu[0-9]+", name):
            policy = os.path.join(cpus, name, "cpufreq")
            if os.path.exists(policy):
                policies.append(policy)
            elif setting(os.path.join(cpus, name, "online")) != "0":
                # A CPU that runs without saying how. Only one that is switched off may be left out.
                policies.append(None)

    def everywhere(name):
        values = {policy and setting(os.path.join(policy, name)) for policy in policies}
        return values.pop() or None if len(values) == 1 else None
    driver, profile = everywhere("scaling_driver"), setting(os.path.join(root, "firmware/acpi/platform_profile"))
    settings = {"driver": driver if driver and DRIVER.fullmatch(driver) else None, "governor": everywhere("scaling_governor"), "energy_preference": everywhere("energy_performance_preference"),
                "platform_profile": profile or None, "platform_profile_unreadable": profile == "", "battery": battery}
    return source, settings


def conditions():
    """What can change between runs. Read before and after each one, never during it."""
    source = mode = limit = events = linux = None
    if platform.system() == "Darwin":
        found = re.search(r"'(AC|Battery) Power'", output("pmset", "-g", "batt") or "")
        source = {"AC": "ac", "Battery": "battery"}[found.group(1)] if found else None
        found = re.search(r"^\s*(?:lowpowermode|powermode)\s+(\d)", output("pmset", "-g") or "", re.M)
        mode = {"0": "normal", "1": "low_power", "2": "high_power"}.get(found.group(1)) if found else None
        found = re.search(r"CPU_Speed_Limit\s*=\s*(\d+)", output("pmset", "-g", "therm") or "")
        limit = int(found.group(1)) if found else None
    else:
        source, linux = linux_power()
        mode = linux_mode(linux)
        counts = [text_of("/sys/devices/system/cpu/cpu%d/thermal_throttle/core_throttle_count" % n) for n in range(os.cpu_count() or 0)]
        events = sum(map(int, counts)) if counts and None not in counts else None
    return {"load_average": os.getloadavg()[0], "power_source": source, "power_mode": mode, "speed_limit_percent": limit, "throttle_events": events, "linux_power": linux}


def busy_and_all_ticks():
    """CPU time all programs have used since the machine started, and all there was. None if unknown."""
    if platform.system() == "Darwin":
        try:
            lib = ctypes.CDLL(ctypes.util.find_library("System"))
            ticks, count = (ctypes.c_uint32 * 4)(), ctypes.c_uint32(4)
            if lib.host_statistics(lib.mach_host_self(), 3, ticks, ctypes.byref(count)) != 0:
                return None
            user, system, idle, nice = ticks
        except (OSError, AttributeError):
            return None
        return user + system + nice, user + system + nice + idle
    fields = (text_of("/proc/stat") or "").split("\n")[0].split()
    if len(fields) < 9 or fields[0] != "cpu":
        return None
    user, nice, system, idle, wait, irq, soft, stolen = map(int, fields[1:9])
    return user + nice + system + irq + soft + stolen, user + nice + system + irq + soft + stolen + idle + wait


def other_work(before, after, own_ns, wall_ns):
    """How much of all CPUs other programs used, in percent. It is a diagnostic and decides nothing."""
    if before is None or after is None or after[1] <= before[1]:
        return None
    busy = (after[0] - before[0]) / (after[1] - before[1])
    own = own_ns / (wall_ns * os.cpu_count())
    return round(max(0.0, 100 * (busy - own)), 2)


# --- Running a set ----------------------------------------------------------------------------------

def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def git(*args):
    """What Git says about this checkout. Nothing of the caller's reaches it, no object is replaced by
    another, and it neither writes the index nor starts a monitor."""
    env = {"PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C"}
    try:
        done = subprocess.run(["git", "--no-replace-objects", "-c", "core.fsmonitor=false", "-C", ROOT] + list(args), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=30, env=env)
    except (OSError, subprocess.TimeoutExpired):
        raise Stop("Git cannot be asked about this checkout")
    if done.returncode != 0:
        raise Stop("this must run in a Git checkout of Redline")
    return os.fsdecode(done.stdout).strip()


def own_file(path, strict=True):
    """The contents of a file of this checkout. It never waits, as opening a pipe would. STRICT also
    refuses a link, in place of the file or of a directory above it: what it leads to is not here."""
    at = ROOT
    for part in path.split("/"):
        at = os.path.join(at, part)
        if strict and stat.S_ISLNK(os.lstat(at).st_mode):
            raise Stop("%s is a link, or is reached through one" % path)
    with open(at, "rb", opener=lambda name, flags: os.open(name, flags | os.O_NONBLOCK | (os.O_NOFOLLOW if strict else 0))) as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise Stop("%s is not a regular file" % path)
        return f.read()


def unlike_commit(commit):
    """How the INPUTS on disk differ from the commit's, without naming a file. Every byte is read,
    because Git's index can be told to overlook a change, and its settings to filter or ignore one."""
    committed, found, out = {}, {}, set()
    for line in git("ls-tree", "-r", "-z", "--full-tree", commit, "--", *INPUTS).split("\0")[:-1]:
        facts, path = line.split("\t", 1)
        mode, _, name = facts.split(" ")
        committed[path] = (mode, name)

    def look(path):
        at = os.path.join(ROOT, path)
        mode = os.lstat(at).st_mode
        if stat.S_ISDIR(mode):
            # The names come from the directory itself: opening one could find it in other letters.
            for inner in (os.path.join(path, name) for name in os.listdir(at)):
                if any((inner + "/").startswith(top + "/") or top.startswith(inner + "/") for top in INPUTS):
                    look(inner)
        elif stat.S_ISREG(mode):
            data = own_file(path)
            found[path] = ("100755" if mode & 0o100 else "100644", hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest())
        else:
            # What a link leads to could change unseen.
            out.add("a link or special file is among its files")
    try:
        look("")
    except OSError:
        return ["its files cannot all be read"]
    if set(committed) - set(found) or any(not any((path + "/").startswith(top + "/") for path in found) for top in INPUTS):
        out.add("a file is missing")
    if set(found) - set(committed):
        out.add("there is a file that the commit does not have, which Git may ignore")
    if any(found[path] != committed[path] for path in set(found) & set(committed)):
        out.add("a file's contents or mode are not the commit's")
    if os.path.abspath(__file__) != os.path.join(ROOT, INPUTS[-1]):
        out.add("the program that runs is not %s" % INPUTS[-1])
    return sorted(out)


def source_facts(strict=False):
    """STRICT is for acceptance data. A rehearsal and `costs.py` may use a linked program or Makefile."""
    try:
        digest = hashlib.sha256(own_file("build/redline", strict)).hexdigest()
        makefile = own_file("Makefile", strict).decode("utf-8", "replace")
        here = os.path.samefile(git("rev-parse", "--show-toplevel"), ROOT)
    except OSError:
        raise Stop("build/redline, the Makefile or the checkout cannot be read: use `make validate-mix` or `make validate-repeat`")
    if not here:
        raise Stop("this must run in a Git checkout of Redline")
    pin = re.search(r"blood-(\d+\.\d+\.\d+)", makefile)
    if not pin:
        raise Stop("the Makefile does not name a compiler")
    commit = git("rev-parse", "HEAD")
    return {"commit": commit, "source_tree": git("rev-parse", commit + ":src"), "changed_files": bool(git("status", "--porcelain", "--", *INPUTS)) or bool(unlike_commit(commit)),
            "compiler": "blood %s" % pin.group(1), "binary_sha256": digest}


def source_change(source):
    """What is no longer as SOURCE says, or None. A check that fails counts as a change."""
    try:
        found = source_facts(strict=True)
    except Exception as e:
        return str(e) if isinstance(e, Stop) else "the check failed: %s" % type(e).__name__
    return ", ".join(k for k in source if found[k] != source[k]) or None


def private_words():
    names = {getpass.getuser(), socket.gethostname(), socket.gethostname().split(".")[0]}
    return {n.lower() for n in names if len(n) > 3}


def known_sets(prefix):
    found = set()
    for place in (LOCAL, PUBLISHED):
        if os.path.isdir(place):
            found |= {n for n in os.listdir(place) if SET_ID.fullmatch(n) and prefix in n and not n.endswith("rehearsal")}
    return sorted(found)


def save(directory, manifest):
    """Replaces the manifest in one step, so that a crash leaves the last whole one."""
    path = os.path.join(directory, "manifest.json")
    with open(path + ".new", "w", encoding="utf-8") as f:
        f.write(json.dumps(manifest, indent=1) + "\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(path + ".new", path)


def wait_until_quiet(limit, wait_s, load=lambda: os.getloadavg()[0], sleep=time.sleep, clock=time.monotonic):
    """How long it took until the load average was below `limit`, or None if it never was."""
    start = clock()
    while load() >= limit:
        left = wait_s - (clock() - start)
        if left <= 0:
            return None
        sleep(min(5, left))
    waited = clock() - start
    return waited if waited <= wait_s + WAIT_SLACK_S else None


def run_once(files, warmup, iterations, out_path, log_path, work):
    """One fresh Redline process. An interrupt is passed on, and Redline then cleans up and says so."""
    env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": "/nonexistent", "LC_ALL": "C", "TMPDIR": work, "REDLINE_DEV_TEST_FILES": str(files)}
    args = [BINARY, "run", "--workload", "typescript", "-n", str(iterations), "--warmup", str(warmup), "--json", "--workdir", work]
    asked = []
    with open(out_path, "xb") as out, open(log_path, "wb") as log:
        ticks, start = busy_and_all_ticks(), time.monotonic_ns()
        child = subprocess.Popen(args, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=log, start_new_session=True)

        def forward(*_):
            asked.append(True)
            os.kill(child.pid, signal.SIGINT)
        old = {s: signal.signal(s, forward) for s in (signal.SIGINT, signal.SIGTERM)}
        try:
            while True:
                try:
                    _, status, usage = os.wait4(child.pid, 0)
                    break
                except InterruptedError:
                    continue
        finally:
            for s, handler in old.items():
                signal.signal(s, handler)
        wall = time.monotonic_ns() - start
        child.returncode = 0
    code = os.WEXITSTATUS(status) if os.WIFEXITED(status) else 128 + os.WTERMSIG(status)
    cpu = round((usage.ru_utime + usage.ru_stime) * 1e9)
    return code, bool(asked), wall, cpu, other_work(ticks, busy_and_all_ticks(), cpu, wall)


def run_set(kind, files, label, note, mains, rehearsal):
    # The source first: this is what looks at the program before it is started.
    source = source_facts(strict=not rehearsal)
    machine = machine_facts(label, note, mains)
    if not rehearsal:
        state = conditions()
        wrong = ineligible(machine) + power_problems(state, mains) + doctor_problems(machine, state) + (["the source has changes that are not committed"] + unlike_commit(source["commit"]) if source["changed_files"] else [])
        if wrong:
            raise Stop("no acceptance data can come from this: %s" % "; ".join(wrong))
    settings = REHEARSAL if rehearsal else MIX if kind == "mix" else REPEAT
    plan = [dict(p, number=n + 1) for n, p in enumerate(mix_plan(1)[:REHEARSAL["runs"]])] if rehearsal and kind == "mix" else mix_plan(MIX["rounds"]) if kind == "mix" else repeat_plan(files, settings["runs"])
    stem = "%s-%s" % (label, kind)
    earlier = known_sets("-%s-" % stem)
    created = now()
    name = "%s-%s-%s" % (created[:10], stem, "rehearsal" if rehearsal else 1 + max([int(n.rsplit("-", 1)[1]) for n in earlier] or [0]))
    directory, logs = os.path.join(LOCAL, name), os.path.join(ROOT, "results", "validation-logs", name)
    if rehearsal:
        shutil.rmtree(directory, ignore_errors=True)
    os.makedirs(directory)
    os.makedirs(logs, exist_ok=True)
    if not machine["host"]["logical_cpus"]:
        raise Stop("the number of CPUs is unknown, and the load limit depends on it")
    quiet = machine["host"]["logical_cpus"] / 4
    manifest = {"schema": SCHEMA, "set": name, "kind": kind, "purpose": "rehearsal" if rehearsal else "acceptance", "created_at": created, "earlier_sets": [] if rehearsal else earlier,
                "protocol": {"warmup": settings["warmup"], "iterations": settings["iterations"], "quiet_below_load": quiet, "quiet_wait_s": 0 if rehearsal else QUIET_WAIT_S},
                "source": source, "machine": machine, "plan": plan, "attempts": [], "state": "in_progress", "void_reason": None}
    wrong = mismatch(manifest, MANIFEST, "manifest")
    if wrong:
        raise Stop(wrong)
    # The whole plan is on disk before anything is measured.
    save(directory, manifest)
    print("%s: %d runs" % (name, len(plan)), flush=True)

    def void(reason):
        manifest.update(state="void", void_reason=reason)
        save(directory, manifest)
        return directory, manifest

    def refuse(when, changed):
        """Ends a set of which the source or the program did not stay the recorded one. The attempts are
        kept, but `read_set` never accepts it, also when the checkout is as it was again."""
        manifest.update(source=dict(source, changed_files=True), state="void", void_reason="the source or the program was not the recorded one %s" % when)
        save(directory, manifest)
        raise Stop("%s, so nothing more was run and the set can never be used or imported: %s\nIts attempts stay in results/validation/%s" % (manifest["void_reason"], changed, name))
    # Linux often keeps /tmp in memory.
    with tempfile.TemporaryDirectory(prefix="redline-validation-", dir="/var/tmp" if platform.system() == "Linux" else None) as work:
        for p in plan:
            try:
                waited = 0.0 if rehearsal else wait_until_quiet(quiet, QUIET_WAIT_S)
                changed = None if rehearsal or waited is None else source_change(source)
            except KeyboardInterrupt:
                return void("interrupted while waiting for run %d" % p["number"])
            if waited is None:
                return void("the machine did not become quiet before run %d" % p["number"])
            if changed:
                refuse("before run %d" % p["number"], changed)
            before = conditions()
            if not rehearsal and power_problems(before, mains):
                return void("power conditions changed before run %d" % p["number"])
            file = "attempt-%02d.json" % p["number"]
            started = now()
            try:
                code, asked, wall, cpu, other = run_once(p["test_files"], settings["warmup"], settings["iterations"], os.path.join(directory, file), os.path.join(logs, file + ".log"), work)
            except OSError:
                changed = None if rehearsal else source_change(source)
                if changed:  # The program is gone since the check just before.
                    refuse("before run %d" % p["number"], changed)
                raise
            ended, after = now(), conditions()
            with open(os.path.join(directory, file), "rb") as f:
                data = f.read()
            state = "interrupted" if asked or code == 130 else "completed" if code == 0 else "failed"
            # Before the attempt is recorded, so that no set on disk ever holds one that was not checked.
            changed = None if rehearsal else source_change(source)
            manifest["attempts"].append(dict(p, state=state, file=file, sha256=hashlib.sha256(data).hexdigest(), exit_status=code, waited_s=round(waited, 1), started_at=started, ended_at=ended,
                                             wall_ns=wall, cpu_ns=cpu, other_cpu_percent=other, before=before, after=after))
            if changed:
                refuse("after run %d" % p["number"], changed)
            save(directory, manifest)
            print("  run %d of %d: %d test files, waited %.0f s, load %.2f, %s in %.0f s, other work %s%%" % (
                p["number"], len(plan), p["test_files"], waited, before["load_average"], state, wall / 1e9, other), flush=True)
            if state != "completed":
                return void("run %d was %s" % (p["number"], state) if state == "interrupted" else "run %d failed" % p["number"])
            if rehearsal:
                continue
            if power_problems(after, mains):
                return void("power conditions changed during run %d" % p["number"])
            # The same questions as when the set is read, so that a set which broke a condition is kept
            # and published as void, and not refused later.
            try:
                result = parse(data)
            except ValueError:
                result = None
            formless = mismatch(result, RESULT) is not None
            if condition_problems(manifest, manifest["attempts"][-1], None if formless else result):
                return void("run %d did not keep to the conditions" % p["number"])
            # What Redline saw cannot be compared then, so `read_set` never accepts this set.
            if formless:
                return void(FORMLESS % p["number"])
    manifest["state"] = "complete"
    save(directory, manifest)
    return directory, manifest


# --- Commands ---------------------------------------------------------------------------------------

def check(directories):
    bad, seen, whole = False, {}, []
    for d in directories:
        manifest, results, problems = read_set(d)
        for other in whole if manifest else []:
            if share_a_run((manifest, results), other):
                problems.append("it holds the same runs as %s" % other[0]["set"])
        if manifest:
            whole.append((manifest, results))
        name = os.path.basename(os.path.abspath(d))
        if manifest:
            seen[name] = manifest
        print("%s: %s" % (name, "\n  ".join(["NOT USABLE"] + problems) if problems else "ok, %s%s" % (manifest["state"], ": " + manifest["void_reason"] if manifest["void_reason"] else "")))
        bad |= bool(problems)
    return bad, seen


def check_published():
    """Every published set is sound, and no set that an operator made earlier was left out."""
    names = sorted(os.listdir(PUBLISHED)) if os.path.isdir(PUBLISHED) else []
    bad, seen = check([os.path.join(PUBLISHED, n) for n in names])
    for name, manifest in seen.items():
        for missing in sorted(set(manifest["earlier_sets"]) - set(names)):
            print("%s: the earlier set %s is not published" % (name, missing))
            bad = True
    return bad


def import_set(directory):
    manifest, results, problems = read_set(directory)
    if problems or manifest["purpose"] != "acceptance":
        raise Stop("not imported:\n  %s" % "\n  ".join(problems or ["it is a rehearsal"]))
    target = os.path.join(PUBLISHED, manifest["set"])
    if os.path.lexists(target):
        raise Stop("not imported: %s is there already" % manifest["set"])
    for name in sorted(os.listdir(PUBLISHED)) if os.path.isdir(PUBLISHED) else []:
        other = read_set(os.path.join(PUBLISHED, name))
        if other[0] and share_a_run((manifest, results), other[:2]):
            raise Stop("not imported: it holds the same runs as %s" % name)
    for name in os.listdir(directory):
        with open(os.path.join(directory, name), encoding="utf-8") as f:
            text = f.read().lower()
        if any(re.search(r"(?<![a-z0-9])%s(?![a-z0-9])" % re.escape(w), text) for w in private_words()):
            raise Stop("not imported: %s holds this machine's or user's name" % name)
    os.makedirs(PUBLISHED, exist_ok=True)
    shutil.copytree(directory, target)
    print("imported %s" % manifest["set"])


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("kind", choices=("mix", "repeat"))
    run.add_argument("--files", type=int, choices=SIZES)
    run.add_argument("--machine", required=True)
    run.add_argument("--note")
    run.add_argument("--mains", action="store_true")
    run.add_argument("--rehearsal", action="store_true")
    commands.add_parser("check").add_argument("sets", nargs="*")
    commands.add_parser("import").add_argument("set")
    report = commands.add_parser("report")
    report.add_argument("sets", nargs="+")
    report.add_argument("--json", action="store_true")
    comparison = commands.add_parser("compare")
    comparison.add_argument("first")
    comparison.add_argument("second")
    args = parser.parse_args(argv)
    if args.command == "run":
        if (args.kind == "repeat") != (args.files is not None):
            parser.error("repeat needs --files, and mix does not take it")
        if not LABEL.fullmatch(args.machine) or args.machine in private_words():
            parser.error("--machine must be a made-up name of small letters, digits and hyphens")
        if args.note is not None and not WORDS.fullmatch(args.note):
            parser.error("--note may hold only plain words, and no path")
        directory, manifest = run_set(args.kind, args.files, args.machine, args.note, args.mains, args.rehearsal)
        problems = read_set(directory)[2]
        if problems:
            raise Stop("the set is not usable:\n  %s" % "\n  ".join(problems))
        print(set_markdown(analyse(directory)))
        print("Saved in results/validation/%s" % manifest["set"])
        return 0 if manifest["state"] == "complete" else 1
    if args.command == "check":
        return 1 if (check(args.sets)[0] if args.sets else check_published()) else 0
    if args.command == "import":
        import_set(args.set)
    if args.command == "report":
        found = [analyse(s) for s in args.sets]
        print(json.dumps(found, indent=1) if args.json else "\n".join(map(set_markdown, found)))
    if args.command == "compare":
        print(compare_markdown(compare(args.first, args.second)))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Stop as e:
        sys.stderr.write("validate: %s\n" % e)
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(130)
