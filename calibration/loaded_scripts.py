"""Which scripts each test file loads, how big they are and how much of them runs, and what part C of
docs/design-test-cost.md says about it.

calibrate.py loads this with `calibrate.program`. It is never started by itself. The counts come from V8's
coverage of each test file's own process or worker. Nothing here is timed: every program is started by
`held_out.start`, which reads no clock and no resource usage and allows no network. Of held_out.py only
that, the check of test outcomes and the order of a sample are used. The held-out project is never
counted. Whatever cannot be told apart for certain stops the count. docs/calibration.md explains the figures.
"""
import collections
import hashlib
import heapq
import json
import math
import os
import platform
import re
import shutil
import struct
import sys
import tempfile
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
# What is counted for each class: different scripts, their evaluations, and for each different script its
# length in UTF-16 units, the part of that which ran, and the functions that ran.
MEASURES = ("scripts", "evaluations", "loaded_units", "executed_units", "functions_run")
SIZES = MEASURES[2:]
# The packages next to element-web's application that its tests need built, what building them makes, and
# what Vitest keeps of the files that it transformed.
SIBLINGS = ("shared-utils", "module-api", "shared-components")
BUILT = ("packages/shared-utils/lib/", "packages/module-api/lib/", "packages/module-api/temp/", "packages/shared-components/dist/")
TRANSFORMED = "node_modules/.vitest-cache/"
# How the packages of each project are told apart, where its build puts what it makes, how many processes
# with coverage run no test file: Vitest starts its workers from one. And what is published as it was
# observed and never compared, because it was not the same in every run of the same files.
PROJECTS = {
    "element-web": {"runner": re.compile(r"vitest|@vitest/[^/]+|vite"), "environment": ("happy-dom", "jsdom"), "built": BUILT, "without_test": 1, "observed_only": ("executed_units", "functions_run")},
    # Node.js's own runner is built in, and nothing simulates a browser yet.
    "generated": {"runner": re.compile("(?!)"), "environment": (), "built": (), "without_test": 0, "observed_only": ()},
}
# (project, how its test files are chosen), in the order of a result. The first two are compared.
SELECTIONS = (("element-web", "sha256"), ("generated", "sha256"), ("generated", "workload"))
SUPPORT = {"test", "tests", "__tests__", "__mocks__", "__snapshots__", "e2e"}
TEST_FILE = re.compile(r"\.test\.[cm]?tsx?$")
# What Vite adds to a path when it makes a component of an image: other code than for the image alone.
QUERIES = {"", "react"}
COVERAGE_FILE = re.compile(r"coverage-([0-9]+)-[0-9]+-([0-9]+)\.json")
# Loaded first wherever scripts are counted, to write down their texts.
PRELOAD = os.path.join(os.path.realpath(c.HERE), "script-texts.cjs")
SOURCE_MAPS = os.path.join(os.path.realpath(c.HERE), "source-map-comments.cjs")
NODE_REPORTER = os.path.join(os.path.realpath(c.HERE), "node-outcomes-reporter.mjs")
# Both projects run in copies below a new directory whose real path always has this many characters. What
# removes types and transforms modules writes absolute paths into the text, so its length depends on them.
SHARED, ROOT_UNITS = "/var/tmp", 32
# What Node.js, the tools and the packages look for in every directory above a file. In any case: where the
# file system does not tell upper and lower case apart, NODE_MODULES is found as node_modules.
LOOKED_FOR = re.compile(r"node_modules|\.git|package\.json|pnpm-workspace\.yaml|lerna\.json|[jt]sconfig.*\.json|browserslist|\.(npmrc|env|browserslistrc|postcssrc|babelrc|swcrc|svgrrc|oxc|prettierrc|editorconfig)(\..*)?|(vite|vitest|postcss|babel|svgr|tailwind|rolldown|rollup)\.(config|workspace)\..*", re.IGNORECASE)
# The names that V8 gives to what sets up the fields of a class. Their ranges go from the first such field
# to the last, so one can begin inside the other and end after it.
FIELDS = {"<static_initializer>", "<instance_members_initializer>"}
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


def whole(n):
    """A count or a position. For Python, True is a number as well, and JSON's 1.0 equals 1."""
    return type(n) is int and n >= 0


Script = collections.namedtuple("Script", "id url size times functions")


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
    return Script(said["scriptId"], said["url"], size, top["count"], said["functions"])


def pairs(functions):
    """Whether V8's functions that set up classes overlap only as those of one class do: each with at most one
    other, of the other kind. Then every overlap has one meaning."""
    current, partners = [], collections.Counter()
    for start, end, name in sorted((f["ranges"][0]["startOffset"], f["ranges"][0]["endOffset"], f["functionName"]) for f in functions if f["functionName"] in FIELDS):
        current = [x for x in current if x[1] > start]
        for x in current:
            if x[0] < start and x[1] < end:
                partners[x] += 1
                partners[start, end, name] += 1
                if x[2] == name or partners[x] > 1 or partners[start, end, name] > 1:
                    return False
        current.append((start, end, name))
    return True


def ran(functions):
    """What ran of a script: [(start, end), ...] in order, without overlaps, and the (start, end) of every
    function that ran but its top. Of the ranges that hold a character the innermost decides, as in V8: a
    function that never ran can hold one that did, and what follows a branch not taken belongs to the
    function again. None when the ranges do not fit into each other, so that no answer is certain."""
    if not pairs(functions):
        return None
    ranges, seen, called = [], set(), set()
    for n, f in enumerate(functions):
        name, (all_, *blocks) = f["functionName"], f["ranges"]
        start, end = all_["startOffset"], all_["endOffset"]
        # A function that is the whole text is inside the top. Two others in one place cannot be told apart.
        if n:
            # Every function has some text. Only a whole script can be empty.
            if (start, end) in seen or start == end:
                return None
            seen.add((start, end))
            if all_["count"]:
                called.add((start, end))
        length, inside = end - start, set()
        ranges.append((start, -end, -length, n, all_["count"] > 0, name))
        for r in blocks:
            at = r["startOffset"], r["endOffset"]
            if not (start <= at[0] and at[1] <= end) or at == (start, end) or at in inside or r["count"] and not all_["count"]:
                return None
            inside.add(at)
            # Where a block and a function are the same characters, the function is inside: it is the shorter
            # of the two functions.
            ranges.append((at[0], -at[1], -length, n, r["count"] > 0, ""))
    ranges.sort()
    # [end, whether it ran, name] of the ranges that hold the character AT.
    out, open_, at = [], [], 0

    def advance(to):
        nonlocal at
        if to > at:
            if open_[-1][1]:
                if out and out[-1][1] == at:
                    out[-1] = out[-1][0], to
                else:
                    out.append((at, to))
            at = to
    waiting = []
    todo = iter(ranges)
    following = next(todo, None)
    while waiting or following:
        if waiting and (following is None or waiting[0][0] <= following[0]):
            start, end, did, name = heapq.heappop(waiting)
        else:
            start, end, _, _, did, name = following
            following, end = next(todo, None), -end
        while open_ and open_[-1][0] <= start:
            advance(open_[-1][0])
            open_.pop()
        if open_ and end > open_[-1][0]:
            until, outer, other = open_[-1]
            if {name, other} != FIELDS:
                return None
            # Both hold what they share, and either is enough. The rest goes on after the first one ends. It
            # comes before all that begins there: what is not longer is inside of it, and what is longer crosses it.
            heapq.heappush(waiting, (until, end, did, name))
            end, did = until, did or outer
        if open_:
            advance(start)
        open_.append((end, did, name))
    while open_:
        advance(open_[-1][0])
        open_.pop()
    return out, called


# --- The texts --------------------------------------------------------------------------------------

Text = collections.namedtuple("Text", "sha256 module")
# As in source-map-comments.cjs, for one character for each UTF-16 unit. What JavaScript calls whitespace
# is not what Python does.
SPACE = "\t\n\v\f\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
TRIVIA = re.compile("[%s]+|//[^\n\r\u2028\u2029]*|/\\*[\\s\\S]*?\\*/" % SPACE)
SOURCE_MAP = re.compile("[#@][%s]*sourceMappingURL=[^%s]*[%s]*" % (SPACE, SPACE, SPACE))
WRAPPED = re.compile(r"'use strict';async \([A-Za-z0-9_$,]*\)=>\{\{")


def one_for_each_unit(data):
    return "".join(map(chr, struct.unpack("<%dH" % (len(data) // 2), data)))


def read_notes(project, path):
    """{number: (URL, Text)} of the scripts that one process or worker compiled."""
    try:
        with open(path, encoding="utf-8", newline="\n") as f:
            said = [json.loads(line) for line in f]
    except (OSError, ValueError):
        said = [None]
    ok = all(isinstance(x, list) and len(x) == 4 and isinstance(x[0], str) and isinstance(x[1], str) and type(x[2]) is bool and isinstance(x[3], str) and re.fullmatch("[0-9a-f]{64}", x[3]) for x in said)
    require(ok, "%s: the notes about the scripts of a process or worker cannot be read" % project.name)
    require(len({x[0] for x in said}) == len(said), "%s: two scripts have one number" % project.name)
    return {number: (url, Text(sha256, module)) for number, url, module, sha256 in said}


class Texts:
    """The texts in DIRECTORY as V8 compiled them. WANTED are those that some script has. Everything about a
    text is known by its digest, whichever process wrote it."""

    def __init__(self, project, directory, wanted, work):
        self.project, self.directory, self.lengths, self.left_out = project, directory, {}, {}
        for text in wanted:
            self.lengths[text] = len(self.data(text)) // 2
        asked, answer = os.path.join(work, "asked.json"), os.path.join(work, "answer.json")
        order = sorted(self.lengths)
        with open(asked, "w", encoding="ascii") as f:
            json.dump(order, f)
        status, said = h.start([h.NODE, "--no-warnings", "--experimental-vm-modules", SOURCE_MAPS, directory, asked, answer], work, work)
        try:
            with open(answer, encoding="ascii") as f:
                found = json.load(f)
            os.remove(answer)
        except (OSError, ValueError):
            found = None
        require(status == 0 and isinstance(found, list) and len(found) == len(order), "%s: the source map comments cannot be found:\n%s" % (project.name, said[-2000:]))
        os.remove(asked)
        for text, spans in zip(order, found):
            self.left_out[text] = self.checked(text, spans)

    def data(self, text):
        try:
            with open(os.path.join(self.directory, text.sha256 + ".txt"), "rb") as f:
                data = f.read()
        except OSError:
            data = b""
        require(hashlib.sha256(data).hexdigest() == text.sha256 and len(data) % 2 == 0, "%s: the text of a script is not the one that was compiled" % self.project.name)
        return data

    def read(self, text):
        return self.data(text).decode("utf-16-le", "surrogatepass")

    def checked(self, text, spans):
        """The source map comments of a text, if that is what they are: whole comments, every one from the
        first on, in order, and with nothing but whitespace and other comments up to the end."""
        ok = isinstance(spans, list) and all(isinstance(x, list) and len(x) == 2 and whole(x[0]) and whole(x[1]) and x[0] < x[1] for x in spans)
        if ok and spans:
            said = one_for_each_unit(self.data(text))
            end = len(said) - 2 if WRAPPED.match(said) and said.endswith("\n}}") else len(said)
            at, found = spans[0][0], []
            while at < end:
                part = TRIVIA.match(said, at, end)
                if not part:
                    break
                body = part.group()[2:-2] if part.group().startswith("/*") else part.group()[2:]
                if part.group()[0] == "/" and SOURCE_MAP.fullmatch(body):
                    found.append([at, part.end()])
                at = part.end()
            ok = at == end and found == spans
        require(ok, "%s: the answer about source map comments makes no sense" % self.project.name)
        return [tuple(x) for x in spans]

    def size(self, text, parts=None):
        """How long the text is, or PARTS of it, without the source map comments at its end."""
        parts = [(0, self.lengths[text])] if parts is None else parts
        return sum(b - a for a, b in parts) - sum(max(0, min(b, d) - max(a, c_)) for c_, d in self.left_out[text] for a, b in parts)


def merged(parts):
    out = []
    for a, b in sorted(parts):
        if out and a <= out[-1][1]:
            out[-1] = out[-1][0], max(b, out[-1][1])
        else:
            out.append((a, b))
    return out


# --- What a test file loaded ------------------------------------------------------------------------

class Loaded:
    """One different script in one process or worker, with all its evaluations."""

    def __init__(self):
        self.times, self.text, self.parts, self.functions = 0, None, [], set()

    def add(self, project, name, s, text):
        did = ran(s.functions)
        require(did is not None, "%s: the ranges that ran contradict each other in %s" % (project.name, name))
        # The same place in another text would be something else.
        require(self.text in (None, text), "%s: one script had two texts: %s" % (project.name, name))
        self.parts, self.functions = (merged(self.parts + did[0]) if self.parts else did[0]), self.functions | did[1]
        self.times, self.text = self.times + s.times, text


def loaded(project, scripts, notes, texts):
    """The test file that one process or worker ran, and {class: {script: Loaded}}. None when it ran no test
    file. NOTES are what `read_notes` gives for the same process."""
    require(isinstance(scripts, list) and scripts, "%s: coverage without scripts" % project.name)
    scripts = [script(project, said) for said in scripts]
    # What is compiled again has another number. One number that is there twice would count twice.
    require(len({s.id for s in scripts}) == len(scripts), "%s: the coverage has a script twice" % project.name)
    ours = [s for s in scripts if urllib.parse.unquote(s.url) == "file://" + PRELOAD]
    require([s.times for s in ours] == [1], "%s: what notes the texts of the scripts did not run once in every process and worker" % project.name)
    # First, because a process without a test file is not counted, and loads other things.
    if not any(project.is_test(s.url) for s in scripts):
        return None, None
    named = [(s,) + project.locate(s.url) for s in scripts if s.url and not s.url.startswith("node:") and s not in ours]
    tests = {path for s, path, _ in named if project.is_test(s.url)}
    require(len(tests) == 1, "%s: one process or worker loaded several test files: %s" % (project.name, ", ".join(sorted(tests)[:5])))
    test, found = tests.pop(), {name: collections.defaultdict(Loaded) for name in CLASSES}

    def text_of(s, name):
        url, text = notes.get(s.id, (None, None))
        require(text and url == s.url and texts.lengths[text] == s.size, "%s: the text of a script is not known: %s" % (project.name, name))
        return text
    for s, path, query in named:
        found[project.classify(path, test)][path, query].add(project, path, s, text_of(s, path))
    packages = {name for name in project.rules["environment"] for path, _ in found["environment"] if "/node_modules/%s/" % name in "/" + path}
    for s in scripts:
        if not s.url:
            text = text_of(s, "one without a name in " + test)
            kind, name = project.explain(texts.read(text), test, packages)
            found[kind][name, ""].add(project, name, s, text)
    for s in scripts:
        if s.url.startswith("node:"):
            found["built_in"][s.url].times += s.times
    return test, found


def read_coverage(project, directory, noted, files, work):
    """What each of FILES, paths below ROOT, loaded: one row each, in their order. DIRECTORY has V8's
    coverage and NOTED what script-texts.cjs wrote."""
    names, notes = sorted(os.listdir(directory)) if os.path.isdir(directory) else [], {}
    for name in names:
        of = COVERAGE_FILE.fullmatch(name)
        require(of, "%s: something else is among the coverage" % project.name)
        notes[name] = read_notes(project, os.path.join(noted, "scripts-%s-%s.jsonl" % of.groups()))
    texts = Texts(project, noted, {text for about in notes.values() for _, text in about.values()}, work)
    rows, without = {}, 0
    for name in names:
        try:
            with open(os.path.join(directory, name), encoding="utf-8") as f:
                scripts = json.load(f)["result"]
        except (OSError, ValueError, KeyError, TypeError):
            raise c.Stop("%s: a coverage file cannot be read" % project.name)
        test, about = loaded(project, scripts, notes[name], texts)
        if test is None:
            without += 1
            continue
        require(test in files, "%s: a test file ran that was not selected: %s" % (project.name, test))
        require(test not in rows, "%s: two processes or workers ran %s" % (project.name, test))
        rows[test] = row(about, texts)
    missing = [path for path in files if path not in rows]
    require(not missing, "%s: no coverage for %s" % (project.name, ", ".join(missing[:5])))
    require(without == project.rules["without_test"], "%s: %d processes or workers ran no test file, not %d" % (project.name, without, project.rules["without_test"]))
    return [rows[path] for path in files]


def row(found, texts):
    of = lambda measure: {name: sum(measure(x) for x in found[name].values()) for name in COMPARED}
    return {"scripts": {name: len(found[name]) for name in CLASSES}, "evaluations": of(lambda x: x.times), "loaded_units": of(lambda x: texts.size(x.text)),
            "executed_units": of(lambda x: texts.size(x.text, x.parts)), "functions_run": of(lambda x: len(x.functions))}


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

def short_place():
    """A new private directory for the copies, which is removed again. Its real path has ROOT_UNITS characters
    on every system, and every one is the same in a URL."""
    top = os.path.realpath(SHARED)
    # Python adds eight random characters of a-z, 0-9 and _.
    prefix = "redline".ljust(ROOT_UNITS - len(top) - 1 - 8, "-")
    require(len(os.path.join(top, prefix)) + 8 == ROOT_UNITS and urllib.parse.quote(top) == top, "the real path of %s is too long or has other characters than a URL" % SHARED)
    return tempfile.TemporaryDirectory(prefix=prefix, dir=top)


def require_short(place):
    require(len(place) == ROOT_UNITS and urllib.parse.quote(place) == place and os.path.realpath(place) == place, "the place for the copies is not the intended one")


def require_alone(place):
    """Nothing above PLACE is found by what looks for packages and settings there. Others can write to SHARED."""
    at = place
    while at != os.path.dirname(at):
        at = os.path.dirname(at)
        try:
            found = sorted(name for name in os.listdir(at) if LOOKED_FOR.fullmatch(name))
        except OSError as e:
            raise c.Stop("cannot see what is in %s: %s" % (at, e.strerror))
        require(not found, "%s has %s, which could change what the tests load" % (at, ", ".join(found[:5])))


def copy(home, to, work):
    # -a keeps permissions, which are compared as well. -c shares the contents until one side changes.
    c.command(["cp", "-ca" if platform.system() == "Darwin" else "-a", home, to], work)


class ReferenceCopy:
    """A copy of element-web whose sibling packages are built, which its tests need, as in
    validation/costs.py. The only thing added by hand is a link to the TypeScript 6.0.3 that its lockfile
    installs, under the name by which its build asks for it. VERIFIED gives every file of the original as
    `provenance.reference` found it, which includes the comparison with the pins. The copy has to hold
    exactly those before anything in it runs. Afterwards it may only have what is listed here besides."""

    def __init__(self, ref, work, verified):
        self.name, self.home, self.verified = ref["name"], os.path.join(work, ref["name"]), verified
        copy(os.path.join(c.STATE, ref["name"]), self.home, work)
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


def watched(coverage, texts):
    """The environment in which Node.js writes down what each process and worker loads. By its documentation,
    coverage is less precise for functions that come from its compile cache."""
    return {"NODE_V8_COVERAGE": coverage, "REDLINE_TEXTS": texts, "NODE_DISABLE_COMPILE_CACHE": "1", "NODE_OPTIONS": '--require "%s"' % PRELOAD.replace("\\", "\\\\").replace('"', '\\"')}


def run_vitest(ref, home, files, work, extra):
    report = os.path.join(work, "outcomes.json")
    status, text = h.start([h.NODE, "node_modules/vitest/vitest.mjs", "run", "--no-cache", "--project", "*unit*", "--reporter=" + h.REPORTER] + files, os.path.join(home, ref["directory"]), work, extra=dict(extra, REDLINE_OUTCOMES=report))
    return read_outcomes(ref["name"], status, text, report, files)


def run_node(repo, files, work, extra):
    report = os.path.join(work, "outcomes.json")
    status, text = h.start([h.NODE, "--test", "--test-reporter=file://" + urllib.parse.quote(NODE_REPORTER), "--test-reporter-destination=" + report] + files, repo, work, extra=extra)
    return read_outcomes("generated", status, text, report, files)


def count(ref, generated, commit, verified):
    """Runs every selection once, without timing it. REF is element-web and GENERATED where the generated
    project is. VERIFIED gives the files of element-web as they were checked. Whatever changes a file of
    either project while the tests run stops the count."""
    require(ref["name"] == "element-web", "part C is judged against element-web")
    with short_place() as work:
        require_short(work)
        require_alone(work)
        out = count_in(work, ref, generated, commit, verified)
        require_alone(work)
    return out


def count_in(work, ref, generated, commit, verified):
    h.require_offline(work)
    out = []

    def add(project, chosen, commit, eligible, directory, files, run):
        coverage, texts = os.path.join(work, "coverage"), os.path.join(work, "texts")
        os.mkdir(texts)
        did = run(watched(coverage, texts))
        rows = read_coverage(project, coverage, texts, [os.path.join(directory, path) for path in files], work)
        shutil.rmtree(coverage)
        shutil.rmtree(texts)
        out.append({"project": project.name, "chosen": chosen, "commit": commit, "eligible": eligible, "test_files": len(files), "paths_sha256": h.paths_sha256(files), "passed": sum(f["passed"] for f in did.values()), "not_run": sum(f["not_run"] for f in did.values()), "observed_only": list(project.rules["observed_only"]),
                    "files": [dict(path=path, **did[path], **row) for path, row in zip(files, rows)]})
    tracked = list(c.committed(os.path.join(c.STATE, ref["name"]), ref["commit"]))
    tests = [os.path.relpath(p, ref["directory"]) for p in tracked if p.startswith(ref["directory"] + "/src/") and re.search(r"\.test\.tsx?$", p)]
    files = sample(ref["name"], tests)
    held = ReferenceCopy(ref, work, verified)
    add(Project(ref["name"], held.home, tracked), "sha256", ref["commit"], len(tests), ref["directory"], files, lambda extra: run_vitest(ref, held.home, files, work, extra))
    held.require_unchanged()

    before, home = provenance.generated_files(generated, commit), os.path.join(work, "generated")
    copy(generated, home, work)
    provenance.require_same("the copy of the generated project", before, provenance.generated_files(home, commit))
    repo = os.path.join(home, "repo")
    tracked = list(c.committed(repo, commit))
    project = Project("generated", home, [os.path.join("repo", path) for path in tracked])
    tests = [p for p in tracked if p.startswith("test/") and TEST_FILE.search(p)]
    texts = {}
    for path in tracked:
        with open(os.path.join(repo, path), encoding="utf-8") as f:
            texts[path] = f.read()
    for chosen, files, eligible in (("sha256", sample("generated", tests), len(tests)), ("workload", related(texts), len(tests) - (ENTRY_TEST in tests))):
        add(project, chosen, commit, eligible, "repo", files, lambda extra, files=files: run_node(repo, files, work, extra))
    for at in (home, generated):
        provenance.require_same("the generated project", before, provenance.generated_files(at, commit))
    return out


# --- What is expected -------------------------------------------------------------------------------

def compared(selections):
    """The part that has to be the same on every machine: all but the number of Node.js's own modules and
    what a selection itself calls observed only."""
    return [dict(s, files=[dict({k: x for k, x in f.items() if k not in s.get("observed_only", ())}, scripts={name: f["scripts"][name] for name in COMPARED}) for f in s["files"]]) for s in selections]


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
    """{measure: {class: its percentiles}}. Each is the value of a real test file. Packages and the simulated
    browser are added up for each file first. Older results have no sizes."""
    def of(counts):
        values = dict({name: [n[name] for n in counts] for name in counts[0]}, **{TOGETHER: [n["package"] + n["environment"] for n in counts]})
        return {name: {"p%d" % p: c.percentile(found, p) for p in PERCENTILES} for name, found in values.items()}
    return {what: of([f[what] for f in files]) for what in MEASURES if what in files[0]}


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
# A result from before the sizes were counted has none.
LINES += [("Loaded size of %s, median" % what, lambda s, name=name: s["percentiles"]["loaded_units"][name]["p50"] if "loaded_units" in s["percentiles"] else None) + FACTOR for what, name in (("own modules", "own"), ("package scripts", TOGETHER))]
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
    part = {"enforced": ENFORCED, "verdict": together([row["verdict"] for row in limits]), "limits": limits, "selections": found}
    # The sizes hold for paths of this length only.
    return dict(part, root_units=ROOT_UNITS) if sized(selections) else part


def sized(selections):
    return "loaded_units" in selections[0]["files"][0]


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
# As above, with the sizes.
SIZED = dict(SELECTION, observed_only=[re.compile("|".join(SIZES))], percentiles=dict(SELECTION["percentiles"], **{what: SHOWN_TIMES for what in SIZES}), files=[dict(SELECTION["files"][0], **{what: TIMES for what in SIZES})])


def contradiction(f):
    """Whether the counts of one test file contradict each other."""
    if f["scripts"]["test"] != 1 or any(not (f["scripts"][name] <= n and bool(n) == bool(f["scripts"][name])) for name, n in f["evaluations"].items()):
        return True
    # What was not loaded has no size, nothing runs outside of what was loaded, and no function without text.
    return "loaded_units" in f and any(f["executed_units"][name] > f["loaded_units"][name] or not f["scripts"][name] and f["loaded_units"][name] or not f["executed_units"][name] and f["functions_run"][name] for name in COMPARED)


def problem(part, commits, expected_sha256, with_sizes=True):
    """Why part C of a result is not whole or contradicts itself, or None. COMMITS are the projects' and
    EXPECTED_SHA256 the digest of the expected counts, both as the result records them. WITH_SIZES: whether
    its schema has them."""
    if not isinstance(part, dict) or not isinstance(part.get("selections"), list):
        return "part C is missing"
    wrong = v.mismatch(part["selections"], [SIZED if with_sizes else SELECTION], "part_c.selections")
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
        if with_sizes and s["observed_only"] != list(PROJECTS[s["project"]]["observed_only"]):
            return "part C does not say what is only observed"
        if any(contradiction(f) for f in s["files"]):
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
    labels = (("Own modules", "own"), ("Packages, with the simulated browser", TOGETHER), ("The simulated browser alone", "environment"), ("Test files", "test"), ("Test support", "test_support"), ("Test runner", "runner"), ("Built into Node.js", "built_in"))
    line = lambda s, what, name: " / ".join("{:,}".format(s["percentiles"][what][name]["p%d" % p]) for p in PERCENTILES)
    head = out[-2:]

    def rows(what):
        return ["| %s | %s |" % (label, " | ".join(line(s, what, name) for s in part["selections"])) for label, name in labels if name in part["selections"][0]["percentiles"][what] and (what, name) != ("scripts", "test")]
    out += rows("scripts")
    out += ["| Light tests, under %d own modules | %s |" % (LIGHT, " | ".join(share(s["light_files"], s["test_files"]) for s in part["selections"]))]
    again = [sum(n - f["scripts"][name] for f in s["files"] for name, n in f["evaluations"].items()) for s in part["selections"]]
    out += ["| Evaluated again, all files together, without Node.js's own | %s |" % " | ".join("{:,}".format(n) for n in again)]
    out += ["| Tests that passed / not run | %s |" % " | ".join("{:,} / {:,}".format(s["passed"], s["not_run"]) for s in part["selections"]), ""]
    if sized(part["selections"]):
        observed = sorted({s["project"] for s in part["selections"] if s["observed_only"]})
        only = "**Observed only for %s:** repeated runs of the same files differed, so it is not compared with a record." % ", ".join(observed)
        for what, title in (("loaded_units", "Loaded size, in UTF-16 units of the scripts as V8 compiled them, without a source map comment at their end. The projects were in a directory whose path has %d characters." % part["root_units"]),
                            ("executed_units", "Executed size: the part of that in functions or blocks that ran at least once. " + only), ("functions_run", "Different functions that ran. The top of a script is not one. " + only)):
            out += [title, ""] + head + rows(what) + [""]
    return "\n".join(out)
