#!/usr/bin/env python3
"""Where the time of running tests goes, in the generated project and in element-web.

usage: costs.py coverage    which selected test files call a function of the edited module
       costs.py graph       how many test files load a source file, in both projects
       costs.py tests       wall and CPU time of the generated tests, their parts, and element-web's
       costs.py bundles     the build step, the same tool on element-web, and element-web's own build
       costs.py processes   processes and memory at the same moment. Sampled, so never timed
       costs.py show FILE   print a result as Markdown

Exploratory: see "Testing costs" in docs/validation.md. No limit applies to any of it, and none of it
runs during a repeat or mix set. element-web must be there already: `make calibrate` installs it. Its
tests run in a copy, so that the calibrated files stay as they are, and on macOS without a network.
Each command writes results/costs-COMMAND.json.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
# Python looks beside the program first, so a file here could replace one of its own modules.
sys.path[:] = [p for p in sys.path if os.path.realpath(p) not in {os.path.realpath(d) for d in (HERE, ROOT, os.path.join(ROOT, "calibration"))}]
import collections
import ctypes
import datetime
import errno
import glob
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


def program(path):
    """Runs one of this repository's programs as a module, and returns it with the digest of the very
    bytes that ran. `import` would take the first module or package of that name that it finds, or an
    old compiled copy."""
    at = os.path.join(ROOT, path)
    with open(at, "rb") as f:
        data = f.read()
    module = types.ModuleType(os.path.basename(path)[:-len(".py")])
    module.__file__ = at
    sys.modules[module.__name__] = module
    exec(compile(data, at, "exec", dont_inherit=True), module.__dict__)
    return module, hashlib.sha256(data).hexdigest()


c, CALIBRATE = program("calibration/calibrate.py")
v, VALIDATE = program("validation/validate.py")

NODE = os.path.join(c.NODE, "bin", "node")
ESBUILD = os.path.join(c.TOOLCHAIN, "esbuild-0.28.2", "bin", "esbuild")
SCHEMA = "redline.validation-costs/2"
# The five results of 2026-12-26. They do not say which programs measured, and nothing can tell now.
FIRST_SCHEMA = "redline.validation-costs/1"
# Every file of this repository that decides what is measured here and how: the programs, and what
# they read. The rest is Redline itself, which `source` describes.
MEASURING = ("validation/costs.py", "validation/validate.py", "calibration/calibrate.py", "calibration/references.json", "calibration/element-web.tsconfig.json")
BUILT_FROM = ("src", "package.blood", "Makefile", "scripts")
EDITED = "src/shared/album/imported-album.ts"
ENTRY_TEST = "test/main.test.ts"
# What the coverage of the generated project has to show: the first LOADING test files in Redline's order
# load the edited module, as the entry test does, and only these call one of its functions.
LOADING = 296
CALLERS = {1: "test/shared/album/imported-album.test.ts", 2: "test/features/permit/linked-permit.test.ts", 3: "test/services/notice/featured-notice.test.ts", 4: "test/shared/alert/invited-alert.test.ts", 5: "test/shared/card/custom-card.test.ts", 14: "test/shared/badge/linked-badge.test.ts"}
RUNS = 5
SAMPLED_RUNS = 3
BUNDLE_RUNS = 3
SAMPLE_S = 0.02
# How often a process is read again because its threads end meanwhile.
ATTEMPTS = 100
PARTS = (5, 15, 60)
# Selects no case, so that a test file is loaded and nothing in it runs.
NOTHING = "^no such case$"
TEST = [NODE, "--test", "--test-reporter=tap"]
OFFLINE = """(version 1)
(allow default)
(deny network*)
(allow network* (local ip "localhost:*"))
(allow network* (remote unix-socket))
"""
BUILD = [ESBUILD, "src/main.ts", "--bundle", "--format=esm", "--log-level=warning", "--platform=neutral", "--main-fields=main"]
# esbuild does not build element-web, so this only shows what the same tool costs on real source:
# scripts and images, but no styles, and without what only webpack's settings can resolve.
REAL_SOURCE = [ESBUILD, "src/vector/index.ts", "--bundle", "--format=esm", "--splitting", "--platform=browser", "--log-level=error", "--external:path", "--external:fs", "--external:crypto",
               "--external:*?raw", "--loader:.css=empty", "--loader:.pcss=empty", "--loader:.html=file"] + ["--loader:.%s=dataurl" % k for k in ("svg", "png", "gif")] + ["--loader:.%s=file" % k for k in ("wasm", "woff2", "ogg", "mp3")]
# Every type removed ahead of time, so that Node.js has only JavaScript to load.
STRIP = """
import { stripTypeScriptTypes } from "node:module";
import { mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
const [from, to] = process.argv.slice(2);
for (const top of ["src", "test"]) {
  for (const entry of readdirSync(join(from, top), { recursive: true, withFileTypes: true })) {
    if (!entry.isFile() || !entry.name.endsWith(".ts")) continue;
    const path = join(entry.parentPath, entry.name);
    const target = join(to, path.slice(from.length)).replace(/\\.ts$/, ".mjs");
    mkdirSync(dirname(target), { recursive: true });
    writeFileSync(target, stripTypeScriptTypes(readFileSync(path, "utf8")).replaceAll('.ts"', '.mjs"'));
  }
}
"""


def tool_environment(work):
    return {"HOME": os.path.join(work, "home"), "TMPDIR": work, "TZ": "UTC"}


def require(ok, what):
    if not ok:
        raise v.Stop(what)


# --- Where a result comes from ----------------------------------------------------------------------

def digests():
    return {path: c.sha256_file(os.path.join(ROOT, path)) for path in MEASURING}


# What was loaded: the bytes that ran, and the other files as they are now.
LOADED = dict(digests(), **{"calibration/calibrate.py": CALIBRATE, "validation/validate.py": VALIDATE})


def unrecorded_programs():
    """Files of this repository that run here and are not among those whose digests are recorded."""
    root, known = os.path.realpath(ROOT), {os.path.realpath(os.path.join(ROOT, p)) for p in MEASURING}
    # A module can change its __file__, so where Python found it counts as well.
    running = {__file__}
    for module in list(sys.modules.values()):
        spec = getattr(module, "__spec__", None)
        running |= {getattr(module, "__file__", None), spec.origin if spec and spec.has_location else None}
    running = {os.path.realpath(at) for at in running if at}
    return sorted(os.path.relpath(p, root) for p in running - known if p.startswith(root + os.sep))


def require_recorded():
    found = unrecorded_programs()
    require(not found, "not written: a program runs that is not recorded: %s" % ", ".join(found))


def contents():
    """{path: (mode, object name)} of every file that measures or that Redline is built from, read from
    the disk. Names of changed files cannot show that one of them changed again, and Git can be told
    to overlook files, added ones too."""
    out = {}

    def refuse(error):
        raise error
    try:
        for top in MEASURING + BUILT_FROM:
            found = [top]
            for at, directories, names in os.walk(os.path.join(ROOT, top), onerror=refuse) if os.path.isdir(os.path.join(ROOT, top)) else ():
                found += [os.path.relpath(os.path.join(at, name), ROOT) for name in directories + names]
            for path in found:
                # What a link leads to could change unseen.
                require(not os.path.islink(os.path.join(ROOT, path)), "Redline's files include a link: %s" % path)
                if not os.path.isdir(os.path.join(ROOT, path)):
                    out[path] = c.on_disk(os.path.join(ROOT, path))
    except OSError as e:
        raise v.Stop("Redline's files cannot be read: %s" % e.strerror)
    return out


def origin(files):
    """The commit, and how FILES, the contents now, differ from it."""
    source = v.source_facts()
    changed = [line[3:] for line in c.unlike_commit(ROOT, source["commit"], *(MEASURING + BUILT_FROM))]
    committed = set(c.committed(ROOT, source["commit"], *(MEASURING + BUILT_FROM)))
    changed = sorted(set(changed) | set(MEASURING) - committed)
    return {"source": dict(source, changed_files=source["changed_files"] or bool(changed) or not set(files) <= committed), "measured_by": {"files": digests(), "changed": changed}}


class Inputs:
    """The projects and test files that an experiment really used, noted where they are used."""

    def __init__(self):
        self.projects, self.selections = [], []

    def project(self, name, commit, lockfile_sha256=None):
        self.projects.append({"name": name, "commit": commit, "lockfile_sha256": lockfile_sha256})

    def files(self, project, paths):
        """Notes a selection, and returns it for the command."""
        found = {"project": project, "test_files": len(paths), "paths_sha256": hashlib.sha256("".join(p + "\n" for p in paths).encode()).hexdigest()}
        if found not in self.selections:
            self.selections.append(found)
        return list(paths)


ORIGIN = {
    "source": v.MANIFEST["source"], "measured_by": {"files": {path: v.SHA256 for path in MEASURING}, "changed": [re.compile(r"[A-Za-z0-9_./-]+")]},
    "inputs": {"projects": [{"name": v.WORDS, "commit": v.GIT_ID, "lockfile_sha256": v.Maybe(v.SHA256)}], "selections": [{"project": v.WORDS, "test_files": v.WHOLE, "paths_sha256": v.SHA256}]},
}
# Which projects each experiment uses, and of which it runs selected test files.
USES = {"coverage": (["generated"], ["generated"]), "graph": (["element-web", "generated"], []), "tests": (["element-web", "generated"], ["element-web", "generated"]),
        "bundles": (["element-web", "generated"], []), "processes": (["element-web", "generated"], ["element-web", "generated"])}


def origin_problem(result):
    """Why a result does not say where it comes from, or None. No result is written without it."""
    if result.get("schema") != SCHEMA:
        return "the schema does not record which programs measured"
    wrong = v.mismatch({k: result.get(k) for k in ORIGIN}, ORIGIN)
    if wrong:
        return wrong
    if result["measured_by"]["changed"] and not result["source"]["changed_files"]:
        return "files are named as changed, and the source as unchanged"
    inputs = result["inputs"]
    if (sorted(p["name"] for p in inputs["projects"]), sorted({s["project"] for s in inputs["selections"]})) != USES.get(result.get("experiment")):
        return "the projects or selections are not those that the experiment uses"
    return None


# --- The generated project --------------------------------------------------------------------------

def generated_worktree(work, inputs):
    """The recorded project in a worktree where Redline puts its own, with the finished edit."""
    project = os.path.join(work, "project")
    sample, text = c.run([os.path.join(c.ROOT, "build", "generate-project"), project], work)
    require(sample["exit_status"] == 0, "the generated project is not the recorded one")
    inputs.project("generated", json.loads(text)["commit"])
    tree = os.path.join(project, "worktrees", "w")
    c.command(["git", "-C", os.path.join(project, "repo"), "worktree", "add", "-q", "--detach", tree], work)
    path = os.path.join(tree, EDITED)
    with open(path, encoding="utf-8") as f:
        text = f.read()
    for old, new in (("depth = 1): number {", "depth = 1, tagWeight = 1): number {"), ("let cost = item.tags.length +", "let cost = item.tags.length * tagWeight +")):
        require(text.count(old) == 1, "the edited module is not the expected one")
        text = text.replace(old, new)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return tree


def selection():
    """The 400 test files in Redline's order, from a result that Redline wrote."""
    with tempfile.TemporaryDirectory() as work:
        done = subprocess.run([v.BINARY, "run", "--workload", "typescript", "-n", "1", "--warmup", "0", "--json", "--workdir", work], cwd=c.ROOT, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              env={"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": "/nonexistent", "LC_ALL": "C", "REDLINE_DEV_TEST_FILES": "400"})
    require(done.returncode == 0, "the workload failed")
    paths = json.loads(done.stdout)["tests"]["related"]["paths"]
    require(hashlib.sha256("".join(p + "\n" for p in paths).encode()).hexdigest() == v.SELECTIONS[400][2], "not the recorded selection")
    return paths


def totals(report):
    """The numbers at the end of Node.js's report."""
    return {k: int(n) for k, n in re.findall(r"^# (tests|pass|fail|cancelled|skipped|todo) (\d+)$", report, re.M)}


def called(coverage, tree):
    """From one process's V8 coverage: the test file it ran, whether it loaded the edited module, and
    which of its functions ran. The module's own top level has no name and is not a function."""
    root = "file://" + os.path.realpath(tree) + "/"
    paths = {r["url"][len(root):]: r for r in coverage["result"] if r["url"].startswith(root)}
    tests = [p for p in paths if p.startswith("test/") and p.endswith(".test.ts")]
    functions = [f["functionName"] for f in paths.get(EDITED, {"functions": []})["functions"] if f["functionName"] and f["ranges"][0]["count"] > 0]
    return (tests[0] if len(tests) == 1 else None), EDITED in paths, sorted(set(functions))


def require_all_passed(status, report, cases):
    """Every case ran and passed: none failed, was cancelled or was left out."""
    expected = dict(dict.fromkeys(("cancelled", "fail", "skipped", "todo"), 0), tests=cases)
    expected["pass"] = cases
    require(status == 0 and totals(report) == expected, "the tests do not all pass under coverage")


def require_expected_coverage(order, found):
    """FOUND, {test file: {loads, functions}}, is exactly what is recorded for the generated project."""
    require(len(set(order)) == len(order) and set(found) == set(order) | {ENTRY_TEST}, "coverage is not there for every test file")
    loading = [i + 1 for i, p in enumerate(order) if found[p]["loads"]]
    require(loading == list(range(1, LOADING + 1)), "the edited module is not loaded by exactly the first %d test files" % LOADING)
    callers = {i + 1: p for i, p in enumerate(order) if found[p]["functions"]}
    require(callers == CALLERS, "not the recorded test files call the edited module: %s" % callers)
    require(found[ENTRY_TEST]["loads"] and not found[ENTRY_TEST]["functions"], "the entry test does not load the edited module, or calls it")


def coverage(work, inputs):
    tree, order = generated_worktree(work, inputs), selection()
    out = os.path.join(work, "coverage")
    sample, report = c.run(TEST + inputs.files("generated", order + [ENTRY_TEST]), tree, extra=dict(tool_environment(work), NODE_V8_COVERAGE=out))
    require_all_passed(sample["exit_status"], report, v.SELECTIONS[400][0] + 1)
    found = {}
    for path in glob.glob(os.path.join(out, "*.json")):
        with open(path, encoding="utf-8") as f:
            test, loads, functions = called(json.load(f), tree)
        # The process that starts the others runs no test file.
        if test:
            require(test not in found, "two processes ran the same test file")
            found[test] = {"loads": loads, "functions": functions}
    require_expected_coverage(order, found)
    rows = [{"test_files": n, "cases": v.SELECTIONS[n][0], "load_edited_module": sum(found[p]["loads"] for p in inputs.files("generated", order[:n])), "call_its_functions": sum(bool(found[p]["functions"]) for p in order[:n])} for n in v.SIZES]
    return {"selections": rows, "entry_test": {"loads": found[ENTRY_TEST]["loads"], "calls": bool(found[ENTRY_TEST]["functions"])},
            "calling": [{"position": i + 1, "test_file": p, "functions": found[p]["functions"]} for i, p in enumerate(order) if found[p]["functions"]]}


# --- element-web ------------------------------------------------------------------------------------

def reference():
    return next(r for r in c.load("references.json")["references"] if r["name"] == "element-web")


def reference_tests(ref, home):
    """The project's unit test files, in the fixed order."""
    listed = c.committed(home, ref["commit"], ref["directory"] + "/src")
    return sample_order(os.path.relpath(p, ref["directory"]) for p in listed if re.search(r"\.test\.tsx?$", p))


def checked_reference(inputs):
    """Where element-web is, once its files are those of the pinned commit."""
    ref = reference()
    home = c.check_reference(ref)
    inputs.project(ref["name"], ref["commit"], ref["lockfile_sha256"])
    return ref, home


def sample_order(paths):
    return sorted(paths, key=lambda p: hashlib.sha256(p.encode()).hexdigest())


def offline(work):
    """Before a command: no network where the system can refuse it without extra rights."""
    if platform.system() != "Darwin":
        return []
    profile = os.path.join(work, "offline.sb")
    with open(profile, "w") as f:
        f.write(OFFLINE)
    return ["/usr/bin/sandbox-exec", "-f", profile]


def reference_copy(work, inputs):
    """A copy of element-web whose own packages are built, which its tests need. Building uses the
    project's own configuration. The only thing added is a link to the TypeScript 6.0.3 that its
    lockfile installs, under the name by which that configuration asks for it."""
    ref, checked = checked_reference(inputs)
    home = os.path.join(work, "element-web")
    c.command(["cp", "-cR" if platform.system() == "Darwin" else "-a", checked, home], work)
    wrap = offline(work)
    env = dict(tool_environment(work), PATH=os.path.join(c.NODE, "bin") + ":/usr/bin:/bin")
    for name in ("shared-utils", "module-api", "shared-components"):
        package = os.path.join(home, "packages", name)
        os.symlink("../../../../node_modules/.pnpm/typescript@6.0.3/node_modules/typescript", os.path.join(package, "node_modules", "@typescript", "old"))
        sample, text = c.run(wrap + [NODE, "node_modules/vite/bin/vite.js", "build"], package, extra=env)
        require(sample["exit_status"] == 0, "element-web's package %s does not build:\n%s" % (name, text[-2000:]))
    app = os.path.join(home, ref["directory"])
    return app, reference_tests(ref, checked), wrap, env


def vitest_command(wrap, files, report, *more):
    return wrap + [NODE, "node_modules/vitest/vitest.mjs", "run", "--project", "*unit*", "--reporter=json", "--outputFile=" + report] + list(more) + files


def vitest_outcomes(path, app):
    with open(path, encoding="utf-8") as f:
        report = json.load(f)
    root = os.path.realpath(app) + "/"
    return {t["name"][len(root):]: collections.Counter(a["status"] for a in t["assertionResults"]) for t in report["testResults"]}


# --- Timing -----------------------------------------------------------------------------------------

def in_turn(commands, runs):
    """One warmup of every command and then `runs` rounds, in the opposite order every other round.
    Each command is (name, arguments, directory, environment, check), and check gets every output."""
    out = collections.OrderedDict((name, []) for name, *_ in commands)
    for n in range(1 + runs):
        for name, args, cwd, env, check in (commands[::-1] if n % 2 else commands):
            sample, text = c.run(args, cwd, extra=env)
            check(sample, text)
            if n:
                out[name].append(sample)
    return out


def summary(samples):
    wall, cpu = [s["wall_ns"] for s in samples], [s["user_cpu_ns"] + s["system_cpu_ns"] for s in samples]
    return {"wall_ns": c.statistics(wall), "cpu_ns": c.statistics(cpu), "cpus_kept_busy": round(c.statistics([a / b for a, b in zip(cpu, wall)])["median"], 2)}


def tests(work, inputs):
    tree, order = generated_worktree(work, inputs), selection()
    env = tool_environment(work)
    script = os.path.join(work, "strip.mjs")
    with open(script, "w") as f:
        f.write(STRIP)
    plain = os.path.join(os.path.dirname(tree), "js")
    os.mkdir(plain)
    shutil.copy(os.path.join(tree, "package.json"), plain)
    sample, text = c.run([NODE, "--no-warnings", script, tree, plain], work, extra=env)
    require(sample["exit_status"] == 0, "the types cannot be removed:\n%s" % text[-2000:])
    empty = os.path.join(plain, "empty.test.mjs")
    with open(empty, "w") as f:
        f.write('import { it } from "node:test";\nit("nothing", () => {});\n')

    def passes(count):
        def check(sample, text):
            got = totals(text)
            require(sample["exit_status"] == 0 and (got.get("pass"), got.get("fail")) == (count, 0), "a timed test run did not give %d passing cases" % count)
        return check

    def succeeds(sample, text):
        require(sample["exit_status"] == 0, "a timed command failed")
    js = lambda paths: [re.sub(r"\.ts$", ".mjs", p) for p in paths]
    commands = [("start Node.js", [NODE, "-e", "0"], tree, env, succeeds), ("runner and 1 empty file", TEST + [empty], plain, env, passes(1))]
    for n in PARTS:
        files = inputs.files("generated", order[:n])
        # Without a selected case, Node.js reports every file as one test that passes.
        commands += [
            ("generated, %d files" % n, TEST + files, tree, env, passes(v.SELECTIONS[n][0])),
            ("generated, %d files, no case run" % n, TEST + ["--test-name-pattern=" + NOTHING] + files, tree, env, passes(n)),
            ("generated, %d files, without types" % n, TEST + js(files), plain, env, passes(v.SELECTIONS[n][0])),
        ]
    commands.append(("generated, 60 files, 1 at a time", TEST + ["--test-concurrency=1"] + order[:60], tree, env, passes(v.SELECTIONS[60][0])))

    app, sample_files, wrap, ref_env = reference_copy(work, inputs)
    outcomes, report = {}, os.path.join(work, "vitest.json")
    for n in PARTS:
        files = inputs.files("element-web", sample_files[:n])

        def check(sample, text, n=n, files=files):
            got = vitest_outcomes(report, app)
            os.remove(report)
            require(set(got) == set(files), "Vitest did not run exactly the sample")
            require(outcomes.setdefault(n, got) == got, "element-web's tests gave different outcomes in two runs")
            require(sample["exit_status"] == (1 if any("failed" in o for o in got.values()) else 0), "Vitest's exit status does not fit its report")

        def loaded(sample, text, files=files):
            got = vitest_outcomes(report, app)
            os.remove(report)
            require(sample["exit_status"] == 0 and set(got) == set(files) and not any("passed" in o or "failed" in o for o in got.values()), "Vitest ran a case that was not selected")
        commands += [("element-web, %d files" % n, vitest_command(wrap, files, report), app, ref_env, check),
                     ("element-web, %d files, no case run" % n, vitest_command(wrap, files, report, "-t", NOTHING, "--passWithNoTests"), app, ref_env, loaded)]
    runs = in_turn(commands, RUNS)
    biggest = outcomes[max(PARTS)]
    return {"runs_per_command": RUNS, "commands": [dict(name=name, **summary(s)) for name, s in runs.items()], "samples": {name: [{k: s[k] for k in ("wall_ns", "user_cpu_ns", "system_cpu_ns")} for s in found] for name, found in runs.items()},
            "reference": {"commit": reference()["commit"], "test_files_in_all": len(sample_files), "sample_sha256": hashlib.sha256("".join(p + "\n" for p in sample_files[:max(PARTS)]).encode()).hexdigest(),
                          "outcomes": {str(n): dict(sum(o.values(), collections.Counter())) for n, o in outcomes.items()}, "files_with_failures": sorted(p for p, o in biggest.items() if "failed" in o)}}


def bundles(work, inputs):
    tree = generated_worktree(work, inputs)
    app, _, wrap, ref_env = reference_copy(work, inputs)
    out = {name: os.path.join(work, name) for name in ("app.mjs", "esbuild", "webpack")}

    def made(path, least):
        """The output is there and has at least so many bytes. Then it is removed."""
        def check(sample, text):
            require(sample["exit_status"] == 0, "a build failed:\n%s" % text[-2000:])
            size = os.path.getsize(path) if os.path.isfile(path) else sum(os.path.getsize(os.path.join(at, n)) for at, _, names in os.walk(path) for n in names)
            require(size >= least, "a build made too little")
            sizes[path] = size
            os.remove(path) if os.path.isfile(path) else shutil.rmtree(path)
        return check
    sizes = {}
    commands = [
        ("generated, esbuild (the build step)", BUILD + ["--outfile=" + out["app.mjs"]], tree, tool_environment(work), made(out["app.mjs"], 3_000_000)),
        ("element-web, esbuild, scripts only", REAL_SOURCE + ["--outdir=" + out["esbuild"]], app, tool_environment(work), made(out["esbuild"], 3_000_000)),
        ("element-web, its own production build", wrap + [NODE, "node_modules/webpack-cli/bin/cli.js", "--mode", "production", "--output-path", out["webpack"]], app, ref_env, made(out["webpack"], 3_000_000)),
    ]
    runs = in_turn(commands, BUNDLE_RUNS)
    return {"runs_per_command": BUNDLE_RUNS, "commands": [dict(name=name, output_bytes=sizes[path], **summary(runs[name])) for (name, *_), path in zip(commands, out.values())],
            "samples": {name: [{k: s[k] for k in ("wall_ns", "user_cpu_ns", "system_cpu_ns")} for s in found] for name, found in runs.items()}}


# --- The import graph -------------------------------------------------------------------------------

def reach(imports):
    """For every source file: how many test files import it directly, and how many reach it."""
    importers = collections.defaultdict(set)
    for f, targets in imports.items():
        for t in targets:
            importers[t].add(f)
    direct, all_ = [], []
    for f in sorted(imports):
        if c.is_test(f):
            continue
        seen, todo = {f}, [f]
        while todo:
            for g in importers[todo.pop()]:
                if g not in seen:
                    seen.add(g)
                    todo.append(g)
        direct.append(sum(c.is_test(g) for g in importers[f]))
        all_.append(sum(c.is_test(g) for g in seen))
    return direct, all_


def graph_of(ref, home):
    sample, text = c.run([os.path.join(c.TYPESCRIPT, "lib", "tsc"), "-p", ref["config"], "--pretty", "false", "--explainFiles"], os.path.join(home, ref["directory"]))
    listing = c.parse_listing(text)
    names = {listed: c.locate(listed, home, ref["directory"])[0] for listed in listing}
    imports = {n: set() for n in names.values() if c.is_own(n)}
    for listed, importers in listing.items():
        for importer in importers:
            source = c.locate(importer, home, ref["directory"])[0]
            if names[listed] in imports and source in imports and source != names[listed]:
                imports[source].add(names[listed])
    direct, all_ = reach(imports)
    four = lambda values: {k: c.percentile(values, p) for k, p in (("p25", 25), ("median", 50), ("p75", 75), ("p90", 90))}
    return {"source_files": len(direct), "test_files": sum(c.is_test(f) for f in imports), "tests_importing_a_source_file": four(direct), "tests_reaching_a_source_file": four(all_)}


def graph(work, inputs):
    generated_worktree(work, inputs)
    return {"note": "Type-only imports count here, unlike in Redline's selection, because the compiler reports both alike.",
            "projects": {"element-web": graph_of(*checked_reference(inputs)), "generated": graph_of(c.GENERATED, os.path.join(work, "project"))}}


# --- Processes and memory at the same moment --------------------------------------------------------

class Processes:
    """Reads a process tree without extra rights. Memory is what each process adds to the system: the
    physical footprint on macOS, the proportional set size on Linux. Neither counts a shared page
    twice, so values read at the same moment can be added up.

    A process that has ended counts for nothing, but only the system's word shows that it has. Anything
    else that cannot be read or understood raises v.Stop, because a sum without it would look whole."""

    def __init__(self):
        self.mac = platform.system() == "Darwin"
        self.proc = "/proc"
        if self.mac:
            self.lib = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)

    def children(self, pid):
        return self.children_on_macos(pid) if self.mac else self.children_on_linux(pid)

    def memory(self, pid):
        """None when the process has ended."""
        found, why = self.footprint(pid) if self.mac else self.proportional_set_size(pid)
        # No running process uses nothing. macOS reports 0 for one that is exiting or not yet collected.
        if found:
            return found
        require(self.ended(pid), "the memory of a running process cannot be read: %s" % (why or "the system says 0"))
        return None

    def ended(self, pid):
        """Whether the system says that the process is gone, exiting, or waiting to be collected."""
        return self.ended_on_macos(pid) if self.mac else self.ended_on_linux(pid)

    def tree(self, pid):
        out, todo = [pid], [pid]
        while todo:
            # A process that gets another parent meanwhile can be in two lists.
            new = sorted(set(self.children(todo.pop())) - set(out))
            out += new
            todo += new
        return out

    # macOS

    def children_on_macos(self, pid):
        for size in (2**n for n in range(10, 21)):
            buffer = (ctypes.c_int * size)()
            ctypes.set_errno(0)
            count = self.lib.proc_listchildpids(pid, buffer, ctypes.sizeof(buffer))
            # A failure is also a count of 0, so only errno tells it from "no children".
            require(count >= 0 and not (count == 0 and ctypes.get_errno()), "the children of a process cannot be listed: %s" % os.strerror(ctypes.get_errno()))
            # A list that does not fit is cut off without a word.
            if count < size:
                require(all(p > 0 for p in buffer[:count]), "the list of a process's children is malformed")
                return buffer[:count]
        raise v.Stop("the list of a process's children does not end")

    def footprint(self, pid):
        # struct rusage_info_v0: a 16-byte UUID and then 64-bit fields, of which the eighth is it.
        buffer = (ctypes.c_uint64 * 64)()
        ctypes.set_errno(0)
        if self.lib.proc_pid_rusage(pid, 0, ctypes.byref(buffer)) != 0:
            return None, os.strerror(ctypes.get_errno())
        return buffer[2 + 7], None

    def ended_on_macos(self, pid):
        # PROC_PIDT_SHORTBSDINFO of struct proc_bsdshortinfo, 64 bytes. The 1 asks for zombies too.
        buffer = (ctypes.c_uint32 * 16)()
        ctypes.set_errno(0)
        size = self.lib.proc_pidinfo(pid, 13, 1, ctypes.byref(buffer), ctypes.sizeof(buffer))
        if size <= 0:
            return ctypes.get_errno() == errno.ESRCH
        # pbsi_status is SZOMB, or pbsi_flags has PROC_FLAG_INEXIT.
        return size == ctypes.sizeof(buffer) and (buffer[3] == 5 or bool(buffer[8] & 4))

    # Linux

    def read(self, *path):
        """None when it is not there. That alone does not show that its process has ended: the kernel
        may not offer the file, and /proc can hide processes."""
        try:
            with open(os.path.join(self.proc, *map(str, path)), "rb") as f:
                return f.read()
        except OSError as e:
            if e.errno in (errno.ENOENT, errno.ESRCH):
                return None
            raise

    def threads(self, pid):
        """The main thread first. Empty when there is no such list."""
        try:
            names = os.listdir(os.path.join(self.proc, str(pid), "task"))
        except OSError as e:
            require(e.errno in (errno.ENOENT, errno.ESRCH), "the threads of a process cannot be listed: %s" % e.strerror)
            return []
        require(all(re.fullmatch(r"[1-9][0-9]*", n) for n in names), "the list of a process's threads is malformed")
        return sorted(map(int, names), key=lambda t: (t != pid, t))

    def children_on_linux(self, pid):
        """Each thread has a list of its own. When a thread ends, its children go to another one, which
        may have been read already. So all are read again until no thread has ended meanwhile."""
        found = set()
        for _ in range(ATTEMPTS):
            threads, missing = self.threads(pid), set()
            for thread in threads:
                try:
                    text = self.read(pid, "task", thread, "children")
                except OSError as e:
                    raise v.Stop("the children of a process cannot be listed: %s" % e.strerror)
                if text is None:
                    missing.add(thread)
                    continue
                require(re.fullmatch(rb"\s*([1-9][0-9]*(\s+|$))*", text), "the list of a process's children is malformed")
                found |= set(map(int, text.split()))
            left = self.threads(pid)
            if not threads or not left:
                require(self.ended(pid), "the threads of a running process cannot be listed")
                return sorted(found)
            require(not missing & set(left), "the children of a running thread cannot be listed: the kernel does not offer them")
            if set(threads) <= set(left):
                return sorted(found)
        raise v.Stop("the children of a process cannot be listed: its threads kept ending")

    def proportional_set_size(self, pid):
        """The main thread can have left the memory while others still use it, so they are asked next."""
        try:
            for place in [()] + [("task", thread) for thread in self.threads(pid)]:
                text = self.read(pid, *place, "smaps_rollup")
                if text:
                    found = re.findall(rb"^Pss:(.*)$", text, re.M)
                    require(len(found) == 1 and re.fullmatch(rb"\s*[0-9]+ kB", found[0]), "the memory of a process is malformed")
                    return int(found[0].split()[0]) * 1024, None
        except OSError as e:
            return None, e.strerror
        return None, "the kernel offers no figure"

    def ended_on_linux(self, pid):
        for _ in range(ATTEMPTS):
            threads = self.threads(pid)
            states = [self.exiting(pid, thread) for thread in threads]
            if not threads or None not in states:
                break
        if threads and all(states):
            return True
        try:
            os.kill(pid, 0)  # Sends nothing. It also finds a process that /proc hides.
        except ProcessLookupError:
            return True
        except PermissionError:
            pass
        return False

    def exiting(self, pid, thread):
        """None when the thread is not there."""
        try:
            text = self.read(pid, "task", thread, "stat")
        except OSError as e:
            raise v.Stop("the state of a process cannot be read: %s" % e.strerror)
        if text is None:
            return None
        # The name can hold anything, brackets too. Then the state, five numbers and the flags.
        found = re.match(rb"[0-9]+ \(.*\) ([A-Za-z])(?: -?[0-9]+){5} ([0-9]+) ", text, re.S)
        require(found, "the state of a process is malformed")
        # Dead, a zombie, or PF_EXITING, which is set before the memory is given up.
        return found.group(1) in b"ZXx" or bool(int(found.group(2)) & 4)


def sampled(args, cwd, env):
    """Runs a command and looks at its processes every 20 ms. What happens between two looks is not
    seen, so the highest values are lower bounds. One look that fails ends the command, and there is
    no result."""
    processes, looks, failures, done = Processes(), [], [], threading.Event()
    with tempfile.TemporaryFile() as out:
        start = time.monotonic_ns()
        # In a group of its own, so that it can be ended with everything that it started.
        child = subprocess.Popen(args, cwd=cwd, env=dict({"PATH": "/usr/bin:/bin", "LC_ALL": "C"}, **env), stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)

        def end_all():
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass  # None is left. macOS says the second when there are only zombies.

        def look():
            try:
                while not done.is_set():
                    at = time.monotonic_ns()
                    tree = processes.tree(child.pid)
                    memory = [m for m in map(processes.memory, tree) if m is not None]
                    looks.append((at, len(memory), sum(memory)))
                    done.wait(SAMPLE_S)
            except BaseException as e:  # An exception in a thread reaches nobody by itself.
                failures.append(e)
                end_all()
        thread = threading.Thread(target=look)
        try:
            thread.start()
            status = child.wait()
            end = time.monotonic_ns()
            done.set()
            thread.join()
            if failures:
                raise failures[0] if isinstance(failures[0], v.Stop) else v.Stop("the sampler failed: %s" % type(failures[0]).__name__)
            require(status == 0, "a sampled command failed")
        except BaseException:
            end_all()
            raise
        finally:
            done.set()
            if thread.ident:
                thread.join()
            child.wait()
    looks = [l for l in looks if l[0] < end and l[1]]
    require(looks, "a sampled command ended before it was seen")
    spans = [b[0] - a[0] for a, b in zip(looks, looks[1:] + [(end, 0, 0)])]
    return {"wall_ns": end - start, "looks": len(looks), "most_processes": max(l[1] for l in looks), "mean_processes": round(sum(l[1] * s for l, s in zip(looks, spans)) / sum(spans), 2),
            "highest_memory_bytes": max(l[2] for l in looks)}


def processes(work, inputs):
    tree, order = generated_worktree(work, inputs), selection()
    env = tool_environment(work)
    app, sample_files, wrap, ref_env = reference_copy(work, inputs)
    commands = [("type check", [os.path.join(c.TYPESCRIPT, "lib", "tsc"), "--noEmit", "--pretty", "false"], tree, env)]
    commands += [("generated tests, %d files" % n, TEST + inputs.files("generated", order[:n]), tree, env) for n in v.SIZES]
    commands += [("build", BUILD + ["--outfile=" + os.path.join(work, "app.mjs")], tree, env)]
    # Without the wrapper, which would be counted as a process.
    commands += [("element-web tests, %d files" % n, vitest_command([], inputs.files("element-web", sample_files[:n]), os.path.join(work, "vitest.json")), app, ref_env) for n in PARTS]
    out = []
    for name, args, cwd, extra in commands:
        runs = [sampled(args, cwd, extra) for _ in range(1 + SAMPLED_RUNS)][1:]
        out.append({"name": name, "runs": runs})
    return {"sampled_every_ms": SAMPLE_S * 1000, "memory_is": "physical footprint" if platform.system() == "Darwin" else "proportional set size", "commands": out}


# --- Output -----------------------------------------------------------------------------------------

def to_markdown(r):
    out = []

    def table(head, rows):
        out.extend(["| %s |" % " | ".join(head), "|%s" % ("---|" * len(head))] + ["| %s |" % " | ".join(map(str, row)) for row in rows] + [""])
    found = r["found"]
    if r["schema"] == FIRST_SCHEMA:
        out += ["**Which programs measured this is not recorded, and cannot be found out now.**", ""]
    elif r["source"]["changed_files"]:
        out += ["**Measured with changes that are not committed: %s.**" % (", ".join(r["measured_by"]["changed"]) or "files added to Redline's source"), ""]
    if r["experiment"] == "coverage":
        table(["Files", "Cases", "Load the edited module", "Call its functions"], [[s["test_files"], s["cases"], s["load_edited_module"], s["call_its_functions"]] for s in found["selections"]])
        table(["Position", "Test file", "Functions called"], [[s["position"], "`%s`" % s["test_file"], ", ".join(s["functions"])] for s in found["calling"]])
    if r["experiment"] == "graph":
        table(["Project", "Test files", "", "25th percentile", "Median", "75th", "90th"], [[name, p["test_files"], label] + [p[key][k] for k in ("p25", "median", "p75", "p90")]
              for name, p in found["projects"].items() for label, key in (("import a source file", "tests_importing_a_source_file"), ("reach it", "tests_reaching_a_source_file"))])
    if r["experiment"] in ("tests", "bundles"):
        table(["Command", "Wall, ms", "Range", "CPU, ms", "CPUs kept busy"], [[s["name"], v.ms(s["wall_ns"]["median"]), "%s–%s" % (v.ms(s["wall_ns"]["min"]), v.ms(s["wall_ns"]["max"])), v.ms(s["cpu_ns"]["median"]), s["cpus_kept_busy"]] for s in found["commands"]])
    if r["experiment"] == "processes":
        middle = lambda s, k: c.statistics([x[k] for x in s["runs"]])["median"]
        table(["Command", "Most processes at once", "Mean", "Highest memory at once, MiB", "Wall with sampling, ms"],
              [[s["name"], "%d" % middle(s, "most_processes"), "%.1f" % middle(s, "mean_processes"), "{:,.0f}".format(middle(s, "highest_memory_bytes") / 2**20), v.ms(middle(s, "wall_ns"))] for s in found["commands"]])
    return "\n".join(out)


def names_somebody(text, words):
    """Whether the text holds one of the words, or a path of the machine. Only the machine that made a
    result knows its own names, so this has to happen before the result is written."""
    return any(p in text for p in ("/Users", "/home", "/private", "/tmp", "/var")) or any(re.search(r"(?<![a-z0-9])%s(?![a-z0-9])" % re.escape(w), text.lower()) for w in words)


EXPERIMENTS = {"coverage": coverage, "graph": graph, "tests": tests, "bundles": bundles, "processes": processes}


def main(args):
    if len(args) == 2 and args[0] == "show":
        with open(args[1], encoding="utf-8") as f:
            print(to_markdown(json.load(f)))
        return 0
    if len(args) != 1 or args[0] not in EXPERIMENTS:
        sys.stderr.write(__doc__)
        return 2
    require_recorded()
    files, inputs = contents(), Inputs()
    before = origin(files)
    require(before["measured_by"]["files"] == LOADED, "a program changed while it was loaded")
    host = c.require_tools()["host"]
    timed = args[0] in ("tests", "bundles", "processes")
    waited = v.wait_until_quiet(host["logical_cpus"] / 4, v.QUIET_WAIT_S) if timed else 0
    require(waited is not None, "the machine did not become quiet")
    load = os.getloadavg()[0]
    with tempfile.TemporaryDirectory(prefix="redline-costs-", dir=c.STATE if os.path.isdir(c.STATE) else None) as work:
        os.mkdir(os.path.join(work, "home"))
        found = EXPERIMENTS[args[0]](os.path.realpath(work), inputs)
    require(contents() == files and origin(files) == before, "not written: Redline's files changed during the experiment")
    require_recorded()  # Again, because an experiment can load more.
    result = dict({"schema": SCHEMA, "experiment": args[0], "date": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")}, **before,
                  inputs={"projects": inputs.projects, "selections": inputs.selections}, host=host, load_average_before=load, found=found)
    wrong = origin_problem(result)
    require(not wrong, "not written: %s" % wrong)
    text = json.dumps(result, indent=1) + "\n"
    require(not names_somebody(text, v.private_words()), "not written: the result holds a path, or this machine's or user's name")
    path = os.path.join(c.ROOT, "results", "costs-%s.json" % args[0])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    print(to_markdown(result))
    print("Wrote results/costs-%s.json" % args[0])
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (v.Stop, c.Stop) as e:
        sys.stderr.write("costs: %s\n" % e)
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(130)
