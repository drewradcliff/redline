"""Which scripts each test file loads, and what part C of docs/design-test-cost.md says about it.

calibrate.py loads this with `calibrate.program`. It is never started by itself. The counts come from V8's
coverage of each test file's own process or worker. Nothing here is timed: every program is started by
`held_out.start`, which reads no clock and no resource usage and allows no network. Of held_out.py only
that, the check of test outcomes and the order of a sample are used. The held-out project is never
counted. Whatever cannot be told apart for certain stops the count. docs/calibration.md explains the figures.
"""
import collections
import hashlib
import json
import math
import os
import platform
import re
import shutil
import sys
import urllib.parse

# The very module that measures, so that this uses its places and its way to start Git.
c = sys.modules["calibrate"]
provenance = sys.modules.get("provenance") or c.program("calibration/provenance.py")
v = provenance.v
# held_out.py puts its own directory first, where a file could replace one of Python's modules.
_path = list(sys.path)
h = c.program("calibration/held_out.py")
sys.path[:] = _path

SAMPLE = 60
# A light test loads fewer own modules than this.
LIGHT = 100
PERCENTILES = (10, 25, 50, 75, 90)
# Part C is only worked out and shown. Turning this on is for the change that makes the tests heavier.
ENFORCED = False
CLASSES = ("own", "package", "environment", "test", "test_support", "runner", "built_in")
# Node.js's own modules are published, but are no fact about a project, so they are not compared. Some are
# evaluated before coverage starts, so how often is not known.
COMPARED = CLASSES[:-1]
TOGETHER = "package_and_environment"
# The packages next to element-web's application that its tests need built, what building them makes, and
# what Vitest keeps of the files that it transformed.
SIBLINGS = ("shared-utils", "module-api", "shared-components")
BUILT = ("packages/shared-utils/lib/", "packages/module-api/lib/", "packages/module-api/temp/", "packages/shared-components/dist/")
TRANSFORMED = "node_modules/.vitest-cache/"
# How the packages of each project are told apart, where its build puts what it makes, and how many
# processes with coverage run no test file: Vitest starts its workers from one.
PROJECTS = {
    "element-web": {"runner": re.compile(r"vitest|@vitest/[^/]+|vite"), "environment": ("happy-dom", "jsdom"), "built": BUILT, "without_test": 1},
    # Node.js's own runner is built in, and nothing simulates a browser yet.
    "generated": {"runner": re.compile("(?!)"), "environment": (), "built": (), "without_test": 0},
}
# (project, how its test files are chosen), in the order of a result. The first two are compared.
SELECTIONS = (("element-web", "sha256"), ("generated", "sha256"), ("generated", "workload"))
SUPPORT = {"test", "tests", "__tests__", "__mocks__", "__snapshots__", "e2e"}
TEST_FILE = re.compile(r"\.test\.[cm]?tsx?$")
# What Vite adds to a path when it makes a component of an image: other code than for the image alone.
QUERIES = {"", "react"}
COVERAGE_FILE = re.compile(r"coverage-([0-9]+)-[0-9]+-([0-9]+)\.json")
# Loaded first wherever scripts are counted, to say what the scripts without a name are.
PRELOAD = os.path.join(os.path.realpath(c.HERE), "unnamed-scripts.cjs")
NODE_REPORTER = os.path.join(os.path.realpath(c.HERE), "node-outcomes-reporter.mjs")
EDITED, EDITED_TEST, ENTRY_TEST = "src/shared/album/imported-album.ts", "test/shared/album/imported-album.test.ts", "test/main.test.ts"


def require(ok, what):
    if not ok:
        raise c.Stop(what)


# --- What a script is -------------------------------------------------------------------------------

class Project:
    """ROOT holds everything that the project may load. TRACKED are its own files, as paths below ROOT."""

    def __init__(self, name, root, tracked):
        self.name, self.root, self.tracked, self.known = name, os.path.realpath(root), set(tracked), {}
        self.rules = PROJECTS[name]

    def locate(self, url):
        """The path below ROOT and the query of a script that has a name."""
        if url not in self.known:
            require(url.startswith("file:///"), "%s: a script is neither a file nor built in" % self.name)
            try:
                path, _, query = urllib.parse.unquote(url[len("file://"):], errors="strict").partition("?")
            except UnicodeDecodeError:
                raise c.Stop("%s: the name of a script cannot be read" % self.name)
            require(path.startswith(self.root + os.sep), "%s: a script is from outside the project" % self.name)
            shown = os.path.relpath(path, self.root)
            # Through a link the same file would count twice, or in the wrong class.
            require(os.path.realpath(path) == path and os.path.isfile(path), "%s: a script is not a file in its own place: %s" % (self.name, shown))
            require(query in QUERIES, "%s: a script was made from a file in an unknown way: %s" % (self.name, shown))
            self.known[url] = shown, query
        return self.known[url]

    def is_test(self, url):
        path = urllib.parse.unquote(url).partition("?")[0]
        return path.startswith("file://" + self.root + os.sep) and TEST_FILE.search(path) is not None and "node_modules" not in path.split("/")

    def classify(self, path, test):
        """The class of a file, or a Stop. TEST is the test file that loaded it."""
        parts = path.split("/")
        if "node_modules" in parts:
            rest = parts[len(parts) - parts[::-1].index("node_modules"):]
            name = "/".join(rest[:2 if rest[0].startswith("@") else 1])
            return "runner" if self.rules["runner"].fullmatch(name) else "environment" if name in self.rules["environment"] else "package"
        if path not in self.tracked:
            require(path.startswith(self.rules["built"] or ("\0",)), "%s: a script fits no class: %s" % (self.name, path))
            return "own"
        return "test" if path == test else "test_support" if SUPPORT & set(parts[:-1]) else "own"

    def explain(self, text, test, packages):
        """The class and a name for a script without one, which a program made from text. Only two texts are
        known, and every character has to agree."""
        # What happy-dom gives to `new Function`, once for each window.
        if text == made("", "return true;") and "happy-dom" in packages:
            return "environment", "(made by happy-dom)"
        snapshot = os.path.join(os.path.dirname(test), "__snapshots__", os.path.basename(test) + ".snap")
        if snapshot in self.tracked:
            with open(os.path.join(self.root, snapshot), encoding="utf-8", newline="") as f:
                if text == made("exports", f.read()):
                    return "test_support", snapshot
        raise c.Stop("%s: a script without a name fits no class in %s" % (self.name, test))


def made(argument, body):
    """What V8 compiles for `new Function(argument, body)`."""
    return "(function anonymous(%s\n) {\n%s\n})" % (argument, body)


def units(text):
    """The length of a text as V8 counts it, in UTF-16 units."""
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def whole(n):
    """A count or a position. For Python, True is a number as well, and JSON's 1.0 equals 1."""
    return type(n) is int and n >= 0


Script = collections.namedtuple("Script", "id url size times")


def script(project, said):
    """One entry of V8's coverage. V8 lists a script once however often the same text is evaluated, and
    counts that at its first function, which is the whole of it."""
    ok = isinstance(said, dict) and isinstance(said.get("scriptId"), str) and re.fullmatch("[0-9]+", said["scriptId"]) and isinstance(said.get("url"), str) and isinstance(said.get("functions"), list) and said["functions"]
    ok = ok and all(isinstance(f, dict) and isinstance(f.get("functionName"), str) and isinstance(f.get("ranges"), list) and f["ranges"] for f in said["functions"])
    ok = ok and all(isinstance(r, dict) and whole(r.get("startOffset")) and whole(r.get("endOffset")) and whole(r.get("count")) and r["startOffset"] <= r["endOffset"] for f in said["functions"] for r in f["ranges"])
    require(ok, "%s: the coverage is malformed" % project.name)
    first, size = said["functions"][0], max(r["endOffset"] for f in said["functions"] for r in f["ranges"])
    top = first["ranges"][0]
    clear = first["functionName"] == "" and (top["startOffset"], top["endOffset"]) == (0, size) and top["count"] >= 1
    # Some of Node.js's own run before coverage starts.
    require(clear or said["url"].startswith("node:"), "%s: it is not clear how often a script was evaluated" % project.name)
    return Script(said["scriptId"], said["url"], size, top["count"])


# --- What a test file loaded ------------------------------------------------------------------------

def loaded(project, scripts, texts):
    """The test file that one process or worker ran, and {class: {script: how often it was evaluated}}.
    None when it ran no test file. TEXTS are those of its scripts without a name, by their numbers."""
    require(isinstance(scripts, list) and scripts, "%s: coverage without scripts" % project.name)
    scripts = [script(project, said) for said in scripts]
    # What is compiled again has another number. One number that is there twice would count twice.
    require(len({s.id for s in scripts}) == len(scripts), "%s: the coverage has a script twice" % project.name)
    ours = [s for s in scripts if urllib.parse.unquote(s.url) == "file://" + PRELOAD]
    require([s.times for s in ours] == [1], "%s: what notes the scripts without a name did not run once in every process and worker" % project.name)
    # First, because a process without a test file is not counted, and loads other things.
    if not any(project.is_test(s.url) for s in scripts):
        return None, None
    named = [(s,) + project.locate(s.url) for s in scripts if s.url and not s.url.startswith("node:") and s not in ours]
    tests = {path for s, path, _ in named if project.is_test(s.url)}
    require(len(tests) == 1, "%s: one process or worker loaded several test files: %s" % (project.name, ", ".join(sorted(tests)[:5])))
    test, found = tests.pop(), {name: collections.Counter() for name in CLASSES}
    for s, path, query in named:
        found[project.classify(path, test)][path, query] += s.times
    packages = {name for name in project.rules["environment"] for path, _ in found["environment"] if "/node_modules/%s/" % name in "/" + path}
    for s in scripts:
        if not s.url:
            require(s.id in texts and units(texts[s.id]) == s.size, "%s: it is not known what a script without a name is, in %s" % (project.name, test))
            kind, name = project.explain(texts[s.id], test, packages)
            found[kind][name, ""] += s.times
    found["built_in"].update(s.url for s in scripts if s.url.startswith("node:"))
    return test, found


def read_texts(project, path):
    """{number: text} of the scripts without a name in one process or worker. There is no file if it has none."""
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8", newline="\n") as f:
            said = [json.loads(line) for line in f]
    except (OSError, ValueError):
        said = [None]
    require(all(isinstance(x, list) and len(x) == 2 and all(isinstance(y, str) for y in x) for x in said), "%s: the text of a script without a name cannot be read" % project.name)
    require(len({number for number, _ in said}) == len(said), "%s: two scripts without a name have one number" % project.name)
    return dict(said)


def read_coverage(project, directory, unnamed, files):
    """What each of FILES, paths below ROOT, loaded: one row each, in their order. DIRECTORY has V8's
    coverage and UNNAMED the texts of the scripts without a name."""
    found, without = {}, 0
    names = sorted(os.listdir(directory)) if os.path.isdir(directory) else []
    for name in names:
        of = COVERAGE_FILE.fullmatch(name)
        require(of, "%s: something else is among the coverage" % project.name)
        try:
            with open(os.path.join(directory, name), encoding="utf-8") as f:
                scripts = json.load(f)["result"]
        except (OSError, ValueError, KeyError, TypeError):
            raise c.Stop("%s: a coverage file cannot be read" % project.name)
        test, about = loaded(project, scripts, read_texts(project, os.path.join(unnamed, "unnamed-%s-%s.jsonl" % of.groups())))
        if test is None:
            without += 1
            continue
        require(test in files, "%s: a test file ran that was not selected: %s" % (project.name, test))
        require(test not in found, "%s: two processes or workers ran %s" % (project.name, test))
        found[test] = about
    missing = [path for path in files if path not in found]
    require(not missing, "%s: no coverage for %s" % (project.name, ", ".join(missing[:5])))
    require(without == project.rules["without_test"], "%s: %d processes or workers ran no test file, not %d" % (project.name, without, project.rules["without_test"]))
    return [{"scripts": {name: len(found[path][name]) for name in CLASSES}, "evaluations": {name: sum(found[path][name].values()) for name in COMPARED}} for path in files]


# --- Which test files -------------------------------------------------------------------------------

def sample(name, tests):
    require(len(tests) >= SAMPLE, "%s has only %d test files" % (name, len(tests)))
    return h.in_order(tests)[:SAMPLE]


def imports_of(path, text):
    """The project's files that a file loads when it runs, as `imports_of` in src/typescript.blood."""
    out = []
    for line in text.splitlines():
        if line.endswith('.ts";') and not line.startswith("import type ") and line.startswith(("import ", "export * from ", "} from ")):
            out.append(os.path.normpath(os.path.join(os.path.dirname(path), line.split('"')[-2])))
    return out


def related(files):
    """The test files that `test-related` runs, from {path: text}, as `related_tests` in
    src/typescript.blood orders them. Worked out again, because Redline tells it only with a benchmark
    result. The recorded digest shows that both agree."""
    imports = {path: imports_of(path, text) for path, text in files.items()}
    distance, step = {EDITED: 0}, 1
    while True:
        reached = [path for path in files if path not in distance and any(to in distance for to in imports[path])]
        if not reached:
            break
        distance.update(dict.fromkeys(reached, step))
        step += 1
    tests = [path for path in files if path.startswith("test/") and path != ENTRY_TEST]
    chosen = sorted(tests, key=lambda path: (0 if path == EDITED_TEST else distance.get(path, step), path))[:SAMPLE]
    require(h.paths_sha256(chosen) == v.SELECTIONS[SAMPLE][2], "the workload's test files are not the recorded ones")
    return chosen


# --- Running them -----------------------------------------------------------------------------------

class ReferenceCopy:
    """A copy of element-web whose sibling packages are built, which its tests need, as in
    validation/costs.py. The only thing added by hand is a link to the TypeScript 6.0.3 that its lockfile
    installs, under the name by which its build asks for it. VERIFIED gives every file of the original as
    `provenance.reference` found it, which includes the comparison with the pins. The copy has to hold
    exactly those before anything in it runs. Afterwards it may only have what is listed here besides."""

    def __init__(self, ref, work, verified):
        self.name, self.home, self.verified = ref["name"], os.path.join(work, ref["name"]), verified
        # -a keeps permissions, which are compared as well. -c shares the contents until one side changes.
        c.command(["cp", "-ca" if platform.system() == "Darwin" else "-a", os.path.join(c.STATE, ref["name"]), self.home], work)
        shutil.rmtree(os.path.join(self.home, ".git"))
        provenance.apart(lambda: self.require_only({}))
        self.links = {}
        for name in SIBLINGS:
            package, link = os.path.join(self.home, "packages", name), os.path.join("packages", name, "node_modules", "@typescript", "old")
            os.makedirs(os.path.dirname(os.path.join(self.home, link)), exist_ok=True)
            os.symlink("../../../../node_modules/.pnpm/typescript@6.0.3/node_modules/typescript", os.path.join(self.home, link))
            self.links[link] = provenance.entry(os.path.join(self.home, link))
            status, text = h.start([h.NODE, "node_modules/vite/bin/vite.js", "build"], package, work)
            require(status == 0, "element-web's package %s does not build:\n%s" % (name, text[-2000:]))
        self.built = {os.path.join(top, path): about for top in BUILT if os.path.lexists(os.path.join(self.home, top)) for path, about in provenance.tree(os.path.join(self.home, top), "what element-web's build made", skip=None).items()}
        require(all(about[0] != "link" for about in self.built.values()), "element-web's build made a link")
        require(not os.path.lexists(os.path.join(self.home, TRANSFORMED)), "element-web's build ran its tests")

    def require_only(self, more, also=None):
        """The copy holds the verified files, unchanged, with MORE, {path: entry}, and files below ALSO."""
        want, found = {path: tuple(about) for path, about in self.verified().items()}, provenance.tree(self.home, "the copy of " + self.name, skip=None)
        added = {path for path in set(found) - set(want) - set(more) if not (also and path.startswith(also) and found[path][0] != "link")}
        want.update(more)
        wrong = sorted(added | {path for path in want if found.get(path) != want[path]})
        require(not wrong, "the copy of %s is not what was verified: %s" % (self.name, ", ".join(wrong[:5])))

    def require_unchanged(self):
        provenance.apart(lambda: self.require_only(dict(self.links, **self.built), TRANSFORMED))


def read_outcomes(name, status, text, report, files):
    """{test file: how many tests passed, how many the project leaves out, and a digest of every test's name
    and outcome}. Anything else than a clean run of exactly FILES is a Stop."""
    try:
        with open(report, encoding="utf-8") as f:
            said = json.load(f)
        os.remove(report)
    except (OSError, ValueError):
        raise c.Stop("%s: the tests exited with %d and reported nothing:\n%s" % (name, status, text[-2000:]))
    try:
        found = h.outcomes({"name": name}, status, said, files)
    except c.Stop as e:
        # held_out.py knows only one runner.
        raise c.Stop(str(e).replace("Vitest exited", "the tests exited"))
    return {path: dict(about, not_run=len(about["not_run"])) for path, about in found.items()}


def watched(coverage, unnamed):
    """The environment in which Node.js writes down what each process and worker loads."""
    return {"NODE_V8_COVERAGE": coverage, "REDLINE_UNNAMED": unnamed, "NODE_OPTIONS": '--require "%s"' % PRELOAD.replace("\\", "\\\\").replace('"', '\\"')}


def run_vitest(ref, home, files, work, extra):
    report = os.path.join(work, "outcomes.json")
    status, text = h.start([h.NODE, "node_modules/vitest/vitest.mjs", "run", "--no-cache", "--project", "*unit*", "--reporter=" + h.REPORTER] + files, os.path.join(home, ref["directory"]), work, extra=dict(extra, REDLINE_OUTCOMES=report))
    return read_outcomes(ref["name"], status, text, report, files)


def run_node(repo, files, work, extra):
    report = os.path.join(work, "outcomes.json")
    status, text = h.start([h.NODE, "--test", "--test-reporter=file://" + urllib.parse.quote(NODE_REPORTER), "--test-reporter-destination=" + report] + files, repo, work, extra=extra)
    return read_outcomes("generated", status, text, report, files)


def count(ref, generated, commit, place, verified):
    """Runs every selection once, without timing it. REF is element-web and GENERATED where the generated
    project is. VERIFIED gives the files of element-web as they were checked. Whatever changes a file of
    either project while the tests run stops the count."""
    require(ref["name"] == "element-web", "part C is judged against element-web")
    # Short, and without links, as the coverage names its files.
    work = os.path.join(os.path.realpath(place), "count")
    os.mkdir(work)
    h.require_offline(work)
    out = []

    def add(project, chosen, commit, eligible, directory, files, run):
        coverage, unnamed = os.path.join(work, "coverage"), os.path.join(work, "unnamed")
        os.mkdir(unnamed)
        did = run(watched(coverage, unnamed))
        rows = read_coverage(project, coverage, unnamed, [os.path.join(directory, path) for path in files])
        shutil.rmtree(coverage)
        shutil.rmtree(unnamed)
        out.append({"project": project.name, "chosen": chosen, "commit": commit, "eligible": eligible, "test_files": len(files), "paths_sha256": h.paths_sha256(files), "passed": sum(f["passed"] for f in did.values()), "not_run": sum(f["not_run"] for f in did.values()),
                    "files": [dict(path=path, **did[path], **row) for path, row in zip(files, rows)]})
    tracked = list(c.committed(os.path.join(c.STATE, ref["name"]), ref["commit"]))
    tests = [os.path.relpath(p, ref["directory"]) for p in tracked if p.startswith(ref["directory"] + "/src/") and re.search(r"\.test\.tsx?$", p)]
    files = sample(ref["name"], tests)
    held = ReferenceCopy(ref, work, verified)
    add(Project(ref["name"], held.home, tracked), "sha256", ref["commit"], len(tests), ref["directory"], files, lambda extra: run_vitest(ref, held.home, files, work, extra))
    held.require_unchanged()

    before, repo = provenance.generated_files(generated, commit), os.path.join(os.path.realpath(generated), "repo")
    tracked = list(c.committed(repo, commit))
    project = Project("generated", generated, [os.path.join("repo", path) for path in tracked])
    tests = [p for p in tracked if p.startswith("test/") and TEST_FILE.search(p)]
    texts = {}
    for path in tracked:
        with open(os.path.join(repo, path), encoding="utf-8") as f:
            texts[path] = f.read()
    for chosen, files, eligible in (("sha256", sample("generated", tests), len(tests)), ("workload", related(texts), len(tests) - (ENTRY_TEST in tests))):
        add(project, chosen, commit, eligible, "repo", files, lambda extra, files=files: run_node(repo, files, work, extra))
    provenance.require_same("the generated project", before, provenance.generated_files(generated, commit))
    return out


# --- What is expected -------------------------------------------------------------------------------

def compared(selections):
    """The part that has to be the same on every machine."""
    return [dict(s, files=[dict(f, scripts={name: f["scripts"][name] for name in COMPARED}) for f in s["files"]]) for s in selections]


def differences(selections, expected):
    out, found = [], compared(selections)
    if not isinstance(expected, list) or [(s.get("project"), s.get("chosen")) for s in expected] != [(s["project"], s["chosen"]) for s in found]:
        return ["other selections are recorded"]
    for got, want in zip(found, expected):
        name = "%s, by %s" % (got["project"], got["chosen"])
        out += ["%s: %s: found %s, expected %s" % (name, k, got.get(k), want.get(k)) for k in sorted(set(got) | set(want)) if k != "files" and got.get(k) != want.get(k)]
        rows = [{f["path"]: f for f in s["files"]} for s in (got, want)]
        out += ["%s: %s: found %s, expected %s" % (name, p, *(json.dumps({k: x for k, x in r.get(p, {}).items() if k != "path"}) for r in rows)) for p in sorted(set(rows[0]) | set(rows[1])) if rows[0].get(p) != rows[1].get(p)]
        if not out and got != want:
            out.append("%s: the test files are in another order" % name)
    return out


def require_expected(selections):
    wrong = differences(selections, c.load("expected", "scripts.json").get("selections"))
    require(not wrong, "the test files do not load what is recorded:\n  %s\nIf a project was changed on purpose, run `calibrate.py accept`." % "\n  ".join(wrong[:20]))


# --- Part C -----------------------------------------------------------------------------------------

PASS, FAIL, MISSING = "would pass", "would fail", "missing evidence"


def percentiles(files):
    """{scripts or evaluations: {class: its percentiles}}. Each is the value of a real test file."""
    def of(counts):
        values = dict({name: [n[name] for n in counts] for name in counts[0]}, **{TOGETHER: [n["package"] + n["environment"] for n in counts]})
        return {name: {"p%d" % p: c.percentile(found, p) for p in PERCENTILES} for name, found in values.items()}
    return {what: of([f[what] for f in files]) for what in ("scripts", "evaluations")}


def light_files(files):
    return sum(f["scripts"]["own"] < LIGHT for f in files)


def within_share(points, of):
    """Shares of OF that are at most POINTS percentage points apart. Worked out from the counts: in floating
    point 20 and 14 of 60 are more than 10 points apart."""
    return lambda got, want: 100 * abs(got - want) <= points * of


# (measure, how to get it from a selection, the limit in words, the limit, of how many it is a share).
# Without a way to get it, it has not been measured. Every line of part C is here, so that none is forgotten when it is enforced.
FACTOR = ("factor of 1.5", c.within_factor, None)
LINES = [(label % at, lambda s, name=name, p=p: s["percentiles"]["scripts"][name][p]) + FACTOR
         for label, name in (("Own modules, %s", "own"), ("Package scripts, %s", TOGETHER)) for at, p in (("median", "p50"), ("90th percentile", "p90"))]
LINES += [("Loaded size of %s, median" % what, None) + FACTOR for what in ("own modules", "package scripts")]
LINES += [("Share of light tests", lambda s: s["light_files"], "10 points", within_share(10, SAMPLE), SAMPLE)]
LINES += [("CPU time of %d test files" % n, None) + FACTOR for n in (5, 15, 60)]


def verdict(value, primary, passes):
    return MISSING if value is None or primary is None else PASS if passes(value, primary) else FAIL


def together(verdicts):
    """One line that fails decides. Without that, one that is missing does: then nothing has passed."""
    return FAIL if FAIL in verdicts else PASS if verdicts and set(verdicts) == {PASS} else MISSING


def part_c(selections):
    """The counts with what follows from them."""
    found = [dict({k: x for k, x in s.items() if k != "files"}, light_files=light_files(s["files"]), percentiles=percentiles(s["files"]), files=s["files"]) for s in selections]
    primary, generated = found[0], found[1]
    limits = []
    for measure, get, limit, passes, of in LINES:
        value, want = (get(generated), get(primary)) if get else (None, None)
        limits.append({"measure": measure, "value": value, "primary": want, "of": of, "limit": limit, "verdict": verdict(value, want, passes)})
    return {"enforced": ENFORCED, "verdict": together([row["verdict"] for row in limits]), "limits": limits, "selections": found}


def unmet(part):
    """The lines that stop a calibration: none in evaluation mode. When enforced, every line has to be there
    once and hold a value that is within its limit, whatever it says about itself. So what has not been
    measured counts as not met."""
    if part["enforced"] is False:
        return []

    def met(measure, passes):
        rows = [row for row in part["limits"] if row["measure"] == measure]
        return len(rows) == 1 and rows[0]["verdict"] == PASS and all(type(rows[0][k]) in (int, float) and math.isfinite(rows[0][k]) for k in ("value", "primary")) and passes(rows[0]["value"], rows[0]["primary"])
    return [measure for measure, _, _, passes, _ in LINES if not met(measure, passes)]


# --- What a result may hold -------------------------------------------------------------------------

COUNTS, TIMES = ({name: v.WHOLE for name in names} for names in (CLASSES, COMPARED))
SHOWN, SHOWN_TIMES = ({name: {"p%d" % p: v.WHOLE for p in PERCENTILES} for name in names + (TOGETHER,)} for names in (CLASSES, COMPARED))
SELECTION = {"project": re.compile("|".join(PROJECTS)), "chosen": re.compile("sha256|workload"), "commit": v.GIT_ID, "eligible": v.WHOLE, "test_files": v.WHOLE, "paths_sha256": v.SHA256, "passed": v.WHOLE, "not_run": v.WHOLE,
             "light_files": v.WHOLE, "percentiles": {"scripts": SHOWN, "evaluations": SHOWN_TIMES}, "files": [{"path": re.compile(r"(?!.*\.\.)[A-Za-z0-9_@.-]+(/[A-Za-z0-9_@.-]+)*"), "passed": v.WHOLE, "not_run": v.WHOLE, "outcomes_sha256": v.SHA256, "scripts": COUNTS, "evaluations": TIMES}]}


def problem(part, commits, expected_sha256):
    """Why part C of a result is not whole or contradicts itself, or None. COMMITS are the projects' and
    EXPECTED_SHA256 the digest of the expected counts, both as the result records them."""
    if not isinstance(part, dict) or not isinstance(part.get("selections"), list):
        return "part C is missing"
    wrong = v.mismatch(part["selections"], [SELECTION], "part_c.selections")
    if wrong:
        return wrong
    if [(s["project"], s["chosen"]) for s in part["selections"]] != list(SELECTIONS):
        return "the selections of part C are not the intended ones in their order"
    for s in part["selections"]:
        paths = [f["path"] for f in s["files"]]
        if not len(set(paths)) == len(paths) == s["test_files"] == SAMPLE <= s["eligible"] or h.paths_sha256(paths) != s["paths_sha256"] or s["chosen"] == "sha256" and h.in_order(paths) != paths:
            return "the test files of part C are not the selected ones"
        if s["commit"] != commits.get(s["project"]):
            return "part C is about another project"
        if not all(f["passed"] for f in s["files"]) or any(s[k] != sum(f[k] for f in s["files"]) for k in ("passed", "not_run")):
            return "a test file of part C did not run, or the tests do not add up"
        for f in s["files"]:
            if f["scripts"]["test"] != 1 or any(not (f["scripts"][name] <= n and bool(n) == bool(f["scripts"][name])) for name, n in f["evaluations"].items()):
                return "the counts of a test file contradict each other"
    raw = [{k: x for k, x in s.items() if k not in ("light_files", "percentiles")} for s in part["selections"]]
    # As text, because for Python 0 equals False and 1.0 equals 1.
    if part.get("enforced") is not ENFORCED or json.dumps(part, sort_keys=True) != json.dumps(part_c(raw), sort_keys=True):
        return "part C does not follow from the counts"
    if expected_sha256 == c.sha256_file(os.path.join(c.HERE, "expected", "scripts.json")) and differences(raw, c.load("expected", "scripts.json").get("selections")):
        return "the counts are not the recorded ones"
    return None


def markdown(part):
    first, second = part["selections"][:2]
    out = ["Part C, what the tests load, %s. %s" % ("**enforced**" if part["enforced"] else "**in evaluation mode**", "Every line has to pass." if part["enforced"] else "It does not decide whether this command succeeds."), "",
           "| | %s | %s | Limit | |" % (second["project"], first["project"]), "|---|---|---|---|---|"]

    share = lambda n, of: "%d of %d (%.0f%%)" % (n, of, 100 * n / of)

    def show(row, value):
        return "not measured" if value is None else share(value, row["of"]) if row["of"] else "{:,}".format(value)
    out += ["| %s | %s | %s | %s | %s |" % (row["measure"], show(row, row["value"]), show(row, row["primary"]), row["limit"], row["verdict"] if row["verdict"] == PASS else "**%s**" % row["verdict"]) for row in part["limits"]]
    out += ["", "Together: **%s**." % part["verdict"], ""]
    out += ["Scripts loaded by one test file, 10th / 25th / 50th / 75th / 90th percentile of %d files. Each script counts once, however often it is evaluated." % SAMPLE, "",
            "| | %s |" % " | ".join("%s, %s" % (s["project"], "the workload's own" if s["chosen"] == "workload" else "by SHA-256") for s in part["selections"]), "|---|%s" % ("---|" * len(part["selections"]))]
    labels = (("Own modules", "own"), ("Packages, with the simulated browser", TOGETHER), ("The simulated browser alone", "environment"), ("Test support", "test_support"), ("Test runner", "runner"), ("Built into Node.js", "built_in"))
    line = lambda s, what, name: " / ".join("{:,}".format(s["percentiles"][what][name]["p%d" % p]) for p in PERCENTILES)
    out += ["| %s | %s |" % (label, " | ".join(line(s, "scripts", name) for s in part["selections"])) for label, name in labels]
    out += ["| Light tests, under %d own modules | %s |" % (LIGHT, " | ".join(share(s["light_files"], s["test_files"]) for s in part["selections"]))]
    again = [sum(n - f["scripts"][name] for f in s["files"] for name, n in f["evaluations"].items()) for s in part["selections"]]
    out += ["| Evaluated again, all files together, without Node.js's own | %s |" % " | ".join("{:,}".format(n) for n in again)]
    out += ["| Tests that passed / not run | %s |" % " | ".join("{:,} / {:,}".format(s["passed"], s["not_run"]) for s in part["selections"]), ""]
    return "\n".join(out)
