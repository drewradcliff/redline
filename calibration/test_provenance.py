"""Tests of where a calibration result says that it comes from. The real programs and Make recipes run
in a small repository with stand-ins for every tool. Nothing is measured and no network is used."""
import concurrent.futures
import copy
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import known_errors

c = known_errors.c
p = c.program("calibration/provenance.py")
# `problem` loads it when it needs it. Of several threads, one could find it before it is whole.
c.program("calibration/loaded_scripts.py")

# Every stand-in counts its starts, and at one of them, or at each, runs the command in ../hook.json, if there is one.
STAND_IN = """#!%s -IS
import hashlib, json, os, re, subprocess, sys
ROOT = os.path.realpath(__file__)
while not os.path.exists(os.path.join(ROOT, "package.blood")) or not os.path.exists(os.path.join(ROOT, "calibration")):
    ROOT = os.path.dirname(ROOT)
PLACE = os.path.dirname(ROOT)

def started(tool):
    path = os.path.join(PLACE, "count-" + tool)
    count = 1 + (int(open(path).read()) if os.path.exists(path) else 0)
    with open(path, "w") as f:
        f.write(str(count))
    hook = os.path.join(PLACE, "hook.json")
    if os.path.exists(hook):
        with open(hook) as f:
            at, command = json.load(f).get(tool, (0, ""))
        if at in (count, "each"):
            subprocess.run(["/bin/sh", "-ec", command], cwd=ROOT, env=dict(os.environ, AT=os.getcwd()), check=True)

def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)

def note(more):
    with open(os.path.join(PLACE, "installations.jsonl"), "a") as f:
        f.write(json.dumps([os.getcwd(), os.path.realpath(__file__), os.environ["HOME"], os.environ["npm_config_cache"], os.listdir(os.environ["HOME"])] + more) + "\\n")

def other(tool):
    # What a hook left there, so that one installation can get other packages than the rest.
    path = os.path.join(PLACE, "other-" + tool)
    return open(path).read() if os.path.exists(path) else ""
""" % sys.executable
HERE = c.this_platform()
HOST = {"os": c.PLATFORMS[HERE][0], "os_version": "1.2", "kernel_version": "1.2", "architecture": c.PLATFORMS[HERE][1], "cpu_model": "Test CPU w/ Graphics", "logical_cpus": 4, "performance_cpus": 2, "efficiency_cpus": 2, "memory_bytes": 1, "power_mode": "normal", "power_source": "ac"}
DOCTOR = STAND_IN + "started('redline')\nprint(%r)\n" % json.dumps({"schema": "redline.doctor/2", "host": HOST, "tools": [{"name": n, "state": "ready"} for n in ("typescript", "node")]})
GENERATE = STAND_IN + r"""
started("generate")
home, light = sys.argv[1], LIGHT
repo = os.path.join(home, "repo")
write(repo + "/tsconfig.json", "{}")
write(repo + "/src/a.ts", "import { b } from './b';\n" + "// LIGHT\n" * light)
write(repo + "/src/b.ts", "export const b = 1;\n" * 3)
write(repo + "/src/shared/album/imported-album.ts", "export function costOfImportedAlbum(item: ImportedAlbum, depth = 1): number {\n  let cost = item.tags.length + depth;\n  return cost;\n}\n")
write(repo + "/test/shared/album/imported-album.test.ts", "// The edited module's own test.\n")
write(repo + "/test/main.test.ts", "// The entry point's.\n")
for n in range(60):
    write(repo + "/test/t%02d.test.ts" % n, 'import "../src/shared/album/imported-album.ts";\n' if n == 59 else "// Loads nothing.\n")
write(home + "/node_modules/dep/index.d.ts", "export {};\n")
def git(*args):
    env = {"PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z"}
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"] + list(args), cwd=repo, env=env, check=True, stdout=subprocess.PIPE).stdout.decode().strip()
git("init", "-q")
git("add", ".")
git("commit", "-qm", "all")
packages = hashlib.sha256((hashlib.sha256(b"export {};\n").hexdigest() + "  dep/index.d.ts\n").encode()).hexdigest()
print(json.dumps({"commit": git("rev-parse", "HEAD"), "packages_sha256": packages, "expected": True, "files": 4, "bytes": 100,
                  "shape": {"sources": 2, "tests": 0, "packages": 1, "declaration_lines": 1, "library_modules": 0, "seed": 1}}))
"""
BLOOD = STAND_IN + r"""
started("blood")
at = sys.argv[sys.argv.index("-o") + 1]
with open(os.path.join(ROOT, "src/main.blood")) as f:
    source = f.read()
text = json.loads(%r)["generate" if "generate" in at else "redline"].replace("LIGHT,", "", 1).replace("= sys.argv[1], LIGHT", "= sys.argv[1], %%d" %% ("light" in source), 1)
write(at, text + "# " + hashlib.sha256(source.encode()).hexdigest() + "\n")
os.chmod(at, 0o755)
""" % json.dumps({"redline": DOCTOR, "generate": GENERATE})
# Reads the project as far as the corrections in known_errors.py need it.
TSC = STAND_IN + r"""
started("tsc")
config = open(sys.argv[2]).read()
tops = [t for t in ("src", "@types", "packages", "../../packages") if os.path.isdir(t)]
files = sorted(os.path.normpath(os.path.join(at, n)) for t in tops for at, ds, ns in os.walk(t) if "node_modules" not in at for n in ns if n.endswith((".ts", ".json")))
at = "."
while not os.path.isdir(at + "/node_modules/dep"):
    at = "../" + at
files += [os.path.normpath(at + "/node_modules/dep/index.d.ts"), os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib.d.ts")]
texts = {f: open(f, encoding="utf-8").read() for f in files}
known = set(json.loads(texts.get("src/i18n/strings/en_EN.json", "{}")))
errors, importers = [], {f: [] for f in files}
for f, text in texts.items():
    if not f.endswith(".ts"):
        continue
    for n, line in enumerate(text.split("\n"), 1):
        def error(code):
            errors.append("%s(%d,1): error %s: x" % (f, n, code))
        if "@ts-expect-error" in line: error("TS2578")
        if '"Anonymous"' in line: error("TS2820")
        if "__VERSION__;" in line and "@types/redline.d.ts" not in texts: error("TS2304")
        if "components/numbers'" in line and "web-shared-components/numbers" not in config: error("TS2307")
        for key in re.findall(r"_t\('(\w+)'\)", line):
            if key not in known: error("TS2345")
        for name in re.findall(r"from '(\.[^']*)'", line):
            to = os.path.normpath(os.path.join(os.path.dirname(f), name)) + ".ts"
            if to in importers: importers[to].append(f)
            else: error("TS2307")
print("\n".join(errors))
if "--explainFiles" in sys.argv:
    for f in files:
        print("\n".join([f] + ["   Imported via './x' from file '%s'" % g for g in importers[f]]))
if "--extendedDiagnostics" in sys.argv:
    lines = sum(1 + t.count("\n") for t in texts.values())
    each = 1 if any("LIGHT" in t for t in texts.values()) else 10
    print("Files: %d\nLines: %d\nSymbols: %d\nTypes: %d\nInstantiations: %d\nMemory used: 9K\nParse time: 1s\nBind time: 1s\nCheck time: 1s" % (len(files), lines, lines, each * lines, each * lines))
sys.exit(2 if errors else 0)
"""
# What runs the tests and makes element-web's packages. Each test file loads one own module and one of a package.
TESTS = STAND_IN + r"""
import errno, socket
if sys.argv[1] == "-e":
    try:
        socket.create_connection(("127.0.0.1", int(sys.argv[3]))).close()
        print("connected")
    except OSError as e:
        print(errno.errorcode[e.errno])
    sys.exit()
if sys.argv[1].endswith("vite.js"):
    started("build")
    write("dist/made.js" if os.path.basename(os.getcwd()) == "shared-components" else "lib/made.js", "made\n")
    sys.exit()
if sys.argv[1] == "--no-warnings":  # Finds the source map comments: there are none.
    with open(sys.argv[-2]) as f:
        write(sys.argv[-1], json.dumps([[] for _ in json.load(f)]))
    sys.exit()
started("tests")
import base64
files, vitest, wrong = [a for a in sys.argv[1:] if a.endswith(".test.ts")], sys.argv[1].endswith("vitest.mjs"), other("tests")
cases = ("--testNamePattern=(?!)" if vitest else "--test-name-pattern=/(?!)/") not in sys.argv
if not cases:  # What goes wrong only then.
    wrong = other("tests-without-a-case") or wrong
top = os.path.realpath("../.." if vitest else "..")
loads = [os.path.realpath("src/b.ts"), top + ("/node_modules/.pnpm/dep@1/node_modules/dep/index.d.ts" if vitest else "/node_modules/dep/index.d.ts")]
if vitest:
    loads.append(top + "/packages/shared-components/dist/made.js")
if wrong == "one more script":
    loads.append(os.path.realpath("src/shared/album/imported-album.ts" if not vitest else "src/a.ts"))
if wrong == "an unknown script":
    write(top + "/unknown.js", "")
    loads.append(top + "/unknown.js")
cache, reporter = top + "/node_modules/.vitest-cache/", next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--reporter=")), None)
def note(path):
    return "\n//# vitestCache=" + base64.b64encode(json.dumps([{"id": "1"}, path]).encode()).decode()
# What the process that starts the workers says about the module at PATH. Each is transformed once.
kept = []
def keep(path):
    if path not in kept:
        kept.append(path)
        write(cache + hashlib.sha1(path.encode()).hexdigest(), "x" * 9 + note(path) + "\n//# a map")
def text_of(path):
    # As the runners change it: Vitest what is not from a package, and Node.js what has types.
    text = "x" * (8 if wrong == "a script of another size" else 9)
    if "node_modules" in path.split("/") or wrong == "nothing transformed":
        return text
    if vitest:
        keep(path)
        return "'use strict';async (a)=>{{" + text + note(path) + "\n}}"
    return text + "\n\n//# sourceURL=file://" + path
def functions(size, *more):
    each = [("", 0, size, 1)] + list(more)
    return [{"functionName": name, "ranges": [{"startOffset": a, "endOffset": b, "count": n}]} for name, a, b, n in each]
def cover(n, paths, more=()):
    # MORE has (URL, text, functions) of other scripts. Without a case one function less runs.
    if "NODE_V8_COVERAGE" not in os.environ:  # As in a session of validation/timing.py.
        return
    preload = re.fullmatch('--require "(.*)"', os.environ["NODE_OPTIONS"]).group(1)
    scripts = [("node:fs", None, functions(9))] + list(more)
    for path in [preload] + paths:
        text = text_of(path) if path != preload else "x" * 9
        scripts.append(("file://" + path, text, functions(len(text), ("f", 1, 4, int(cases and wrong != "less that runs")))))
    result = [{"scriptId": str(i), "url": url, "functions": about} for i, (url, _, about) in enumerate(scripts)]
    write(os.environ["NODE_V8_COVERAGE"] + "/coverage-1-1-%d.json" % n, json.dumps({"result": result}))
    said = []
    for i, (url, text, _) in enumerate(scripts):
        if text is not None:
            data = text.encode("utf-16-le")
            digest = hashlib.sha256(data).hexdigest()
            said.append(json.dumps([str(i), url, False, digest]) + "\n")
            with open(os.environ["REDLINE_TEXTS"] + "/" + digest + ".txt", "wb") as f:
                f.write(data)
    write(os.environ["REDLINE_TEXTS"] + "/scripts-1-%d.jsonl" % n, "".join(said))
for n, file in enumerate(files[1:] if wrong == "one test file less" else files):
    paths, types = [os.path.realpath(file)] + loads, []
    if not vitest and wrong != "types removed by nobody":
        count = sum("node_modules" not in path.split("/") for path in paths) - (wrong == "types removed too seldom")
        types = [("node:internal/modules/typescript", None, functions(9, *[(name, 1, 4, count) for name in ("parseTypeScript", "processTypeScriptCode", "stripTypeScriptModuleTypes")]))]
    cover(n, paths, types)
if vitest:  # What starts the workers. It transforms the modules, and loads the reporter in the same way.
    keep(reporter)
    write(cache + "_metadata.json", "{}")
    vite, calls = "async function loadAndTransform(environment, id, url, options, timestamp, mod, resolved) {}", len(kept) + (wrong == "a transformation more")
    if wrong == "another function of that name":
        vite = vite.replace("mod,", "module,")
    if wrong == "one kept from an earlier run":
        os.remove(cache + hashlib.sha1(kept[0].encode()).hexdigest())
        calls -= 1
    cover(999, [], [("file://" + top + "/node_modules/.pnpm/vite@8/node_modules/vite/dist/node/chunks/node.js", vite, functions(len(vite), ("loadAndTransform", 0, len(vite) - 1, calls)))])
state = "failed" if wrong == "a failed test" else "passed"
name = "does something else" if wrong == "another test of the same number" else "works"
report = os.environ["REDLINE_OUTCOMES"] if vitest else next(a.split("=", 1)[1] for a in sys.argv if a.startswith("--test-reporter-destination="))
said, ran = [], cases or wrong == "a case that runs"
for f in files:
    if ran or vitest:
        one = state if ran else "skipped"
        said.append({"path": f, "state": one, "errors": [], "tests": [{"name": name, "state": one, "errors": []}]})
    else:
        said.append({"path": f, "state": "failed", "errors": ["it has no test"], "tests": [{"name": f, "state": "passed", "errors": []}]})
# A case of the file's name looks the same, but for what the file's own process counted.
ran = ran or wrong == "a case of the file's name"
counted = [{"path": f, "success": True, "counts": dict(dict.fromkeys(("tests", "failed", "passed", "cancelled", "skipped", "todo", "topLevel", "suites"), 0), tests=int(ran))} for f in files]
write(report, json.dumps(dict({"reason": state, "unhandled_errors": [], "files": said}, **({} if vitest else {"summaries": counted}))))
sys.exit(state == "failed")
"""
NODE = """#!/bin/sh
case "$1" in -e | --test | --no-opt | --no-warnings | *vite.js | *vitest.mjs) exec '%s' -IS "$(dirname "$0")/../tests.py" "$@" ;; esac
exec '%s' -I "$@"
""" % (sys.executable, sys.executable)
# The files that `test-related` has to run: the edited module's own test, the only other one that loads it, and the rest by path.
RELATED = ["test/shared/album/imported-album.test.ts", "test/t59.test.ts"] + ["test/t%02d.test.ts" % n for n in range(58)]
# Copies what the last argument but two names from ../archives, in place of the registry.
CURL = """#!/bin/sh
place=$(cd "$(dirname "$0")/../../../.." && pwd)
while [ $# -gt 3 ]; do shift; done
exec cp "$place/archives/${1##*/}" "$3"
"""
GIT = """#!/bin/sh
place=$(cd "$(dirname "$0")/../../../.." && pwd)
exec /usr/bin/git -c "url.file://$place/origin/.insteadOf=https://example.invalid/" "$@"
"""
PNPM = STAND_IN + r"""
store = sys.argv[sys.argv.index("--store-dir") + 1]
note([store, os.path.exists(store)])
started("pnpm")
os.makedirs(store)
write("node_modules/.pnpm/dep@1/node_modules/dep/index.d.ts", "export {};\n")
write("node_modules/.pnpm/dep@1/node_modules/dep/unread.js", "x\n" + other("pnpm"))
write("node_modules/.pnpm/dep@1/node_modules/dep/package.json", "{}\n")
write("node_modules/.pnpm/vite@8/node_modules/vite/dist/node/chunks/node.js", "transforms\n")
write("node_modules/.modules.yaml", os.getcwd())
write("node_modules/.bin/dep", os.getcwd())
for home in ("apps/web", "packages/shared-components", "packages/tailwindcss"):
    if os.path.isdir(home):
        os.makedirs(home + "/node_modules")
        os.symlink("../../../node_modules/.pnpm/dep@1/node_modules/dep", home + "/node_modules/dep")
subprocess.run(["/bin/sh", "-ec", other("after-pnpm")], check=True)
"""
NPM = STAND_IN + r"""
note([])
started("npm")
write("node_modules/dep/index.d.ts", "export {};\n" + other("npm"))
"""
# What the stand-ins install, as {path: a file's text or a link's target}. The digests in the pins are made
# from this and not from an installation.
UNREAD = {"node_modules/.pnpm/dep@1/node_modules/dep/index.d.ts": "export {};\n", "node_modules/.pnpm/dep@1/node_modules/dep/unread.js": "x\n", "node_modules/.pnpm/dep@1/node_modules/dep/package.json": "{}\n", "node_modules/.pnpm/vite@8/node_modules/vite/dist/node/chunks/node.js": "transforms\n"}
PACKAGES = {
    "element-web": dict(UNREAD, **{home + "/node_modules/dep": "-> ../../../node_modules/.pnpm/dep@1/node_modules/dep" for home in ("apps/web", "packages/shared-components")}),
    "playwright": {"node_modules/dep/index.d.ts": "export {};\n"},
    "tailwindcss": dict(UNREAD, **{"packages/tailwindcss/node_modules/dep": "-> ../../../node_modules/.pnpm/dep@1/node_modules/dep"}),
}
ORIGINS = {
    "element-web": {
        ".gitignore": "node_modules\nhidden*\nlib\ndist\n", "pnpm-lock.yaml": "lockfileVersion: '9.0'\n\nimporters:\n\n  .: {}\n\n  apps/web:\n    dependencies:\n      dep:\n        version: 1\n\n  'packages/shared-components':\n    dependencies: {}\n\npackages:\n\n  dep@1:\n    resolution: {}\n",
        "apps/web/tsconfig.json": "{\n  // A comment, with \"quotes\".\n  \"include\": [\"./src/**/*.ts\"], /* more */\n}\n", "apps/web/@types/global.d.ts": "export {};\n",
        "apps/web/src/a.ts": "import { b } from './b';\nexport const who = \"Anonymous\";\nimport { n } from '@element-hq/web-shared-components/numbers';\n", "apps/web/src/b.ts": "// @ts-expect-error\nexport const b = __VERSION__;\n",
        **{"apps/web/src/t%02d.test.ts" % n: "// A test.\n" for n in range(61)}, "packages/shared-utils/README.md": "\n", "packages/module-api/README.md": "\n",
        "apps/web/src/i18n/strings/en_EN.json": '{"one": "1"}\n', "packages/shared-components/src/index.ts": "export const s = _t('two');\n", "packages/shared-components/src/i18n/strings/en_EN.json": '{"two": "2"}\n'},
    "playwright": {
        ".gitignore": "node_modules\ngenerated\n", "package-lock.json": '{"packages": {"": {}, "packages/core": {}, "node_modules/dep": {}}}\n', "tsconfig.json": "{}\n",
        "packages/core/src/a.ts": "import { source } from './generated/x';\nimport { b } from './b';\n", "packages/core/src/b.ts": "export const b = 1;\n"},
    "tailwindcss": {".gitignore": "node_modules\n", "pnpm-lock.yaml": "lockfileVersion: '9.0'\n", "packages/tailwindcss/src/a.ts": "export {};\n"},
}
REFERENCES = ("element-web", "playwright")


def write(path, text, mode=None):
    known_errors.write(path, text)
    if mode:
        os.chmod(path, mode)


def git(home, *args):
    env = {"PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null"}
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid"] + list(args), cwd=home, env=env, check=True, stdout=subprocess.PIPE, universal_newlines=True).stdout.strip()


def sha256(path):
    return c.sha256_file(path)


def digest_of(packages):
    """As docs/calibration.md defines it, worked out without the code under test."""
    lines = sorted((path.encode(), what if what.startswith("-> ") else hashlib.sha256(what.encode()).hexdigest()) for path, what in packages.items())
    return hashlib.sha256(b"".join(what.encode() + b"  " + path + b"\n" for path, what in lines)).hexdigest()


class Checkout:
    """A copy of the small repository, with its tools and both references installed."""

    def __init__(self, place):
        self.place, self.root = place, os.path.join(place, "redline")
        self.state = self.at(".toolchain/calibration")

    def at(self, path):
        return os.path.join(self.root, path)

    def start(self, args, **env):
        return subprocess.run(args, cwd=self.root, env=dict({"PATH": os.environ["PATH"], "HOME": self.place}, **env), stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)

    def python(self, *args, flags=("-B",), **env):
        return self.start([sys.executable] + list(flags) + list(args), **env)

    def shell(self, command):
        subprocess.run(["/bin/sh", "-ec", command], cwd=self.root, check=True)

    def hook(self, **commands):
        """{tool: (at which start, command)}. Counting begins now."""
        for path in glob.glob(os.path.join(self.place, "count-*")):
            os.remove(path)
        write(os.path.join(self.place, "hook.json"), json.dumps(commands))

    def commit(self):
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "all")


def build_template(place):
    at = Checkout(place)
    for path in set(p.MEASURING["calibration"] + p.MEASURING["known-errors"] + ("Makefile", "package.blood", "calibration/baselines.py", "calibration/held_out.py")):
        os.makedirs(os.path.dirname(at.at(path)), exist_ok=True)
        shutil.copy(os.path.join(c.ROOT, path), at.at(path))
    for path, text in ((".gitignore", "/.toolchain/\n/build/\n/results/\nhidden*\n"), ("src/main.blood", "x\n"), ("src/other.blood", "x\n"), ("scripts/a.sh", "x\n")):
        write(at.at(path), text)
    # The small project has other related test files than the real one.
    small = known_errors.read(at.at("validation/validate.py"))
    line = '\n    60: (%d, %d, "%%s")' % p.v.SELECTIONS[60][:2]
    assert small.count(line % p.v.SELECTIONS[60][2]) == 1
    write(at.at("validation/validate.py"), small.replace(line % p.v.SELECTIONS[60][2], line % hashlib.sha256("".join(path + "\n" for path in RELATED).encode()).hexdigest()))
    pins, held_out = c.load("references.json"), c.load("held-out.json")
    for ref in pins["references"] + [held_out["reference"]]:
        home = os.path.join(place, "origin", ref["name"])
        for path, text in ORIGINS[ref["name"]].items():
            write(os.path.join(home, path), text)
        git(home, "init", "-q")
        git(home, "add", ".")
        git(home, "commit", "-qm", "all")
        ref.update(repository="https://example.invalid/" + ref["name"], commit=git(home, "rev-parse", "HEAD"), lockfile_sha256=sha256(os.path.join(home, ref["lockfile"])))
        installed = dict({name: "0" * 64 for name in c.PLATFORMS}, **{HERE: digest_of(PACKAGES[ref["name"]])})
        if ref is held_out["reference"]:
            write(at.at("calibration/expected/tailwindcss.json"), json.dumps({"commit": ref["commit"], "installed_sha256": installed}))
        else:
            ref["installed_sha256"] = installed
    for path, text in (("blood-0.0.22/blood", BLOOD), ("typescript-7.1.2/lib/tsc", TSC), ("node-24.24.0/bin/git", GIT), ("node-24.24.0/bin/curl", CURL), ("node-24.24.0/bin/node", NODE), ("node-24.24.0/tests.py", TESTS), ("typescript-7.1.2/lib/lib.d.ts", "\n")):
        write(at.at(".toolchain/" + path), text, 0o755)
    os.mkdir(os.path.join(place, "archives"))
    for managers, name, program, text in ((pins["package_managers"], "pnpm", "pnpm", PNPM), (pins["package_managers"], "npm", "bin/npm-cli.js", NPM), (held_out["package_managers"], "pnpm", "bin/pnpm.mjs", PNPM)):
        packed, version = os.path.join(place, "packed", program), managers[name]["version"]
        write(packed, text, 0o755)
        archive = "%s-%s.tgz" % (name, version)
        subprocess.run(["tar", "-czf", os.path.join(place, "archives", archive), "-C", place, "packed"], check=True)
        managers[name] = {"version": version, "any": dict({"url": "https://example.invalid/" + archive, "sha256": sha256(os.path.join(place, "archives", archive)), "installed_sha256": c.tree_sha256(os.path.join(place, "packed"))},
                                                          **({"script": program} if program.endswith(".mjs") else {}))}
        shutil.rmtree(os.path.join(place, "packed"))
    write(at.at("calibration/references.json"), json.dumps(pins))
    write(at.at("calibration/held-out.json"), json.dumps(held_out))
    os.makedirs(at.state)
    git(at.root, "init", "-q")
    for args in (["make", "build"], [sys.executable, "-I", "calibration/calibrate.py", "fetch"], [sys.executable, "-I", "calibration/calibrate.py", "accept"]):
        done = at.start(args)
        if done.returncode:
            raise AssertionError(done.stdout + done.stderr)
    at.commit()


def setUpModule():
    global TEMPLATE
    tmp = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(tmp.cleanup)
    TEMPLATE = os.path.join(os.path.realpath(tmp.name), "template")
    build_template(TEMPLATE)


OLD = "an older result\n"
MAKE = {"calibration": "calibrate", "known-errors": "calibrate-errors"}
PROGRAM = {"calibration": ("calibration/calibrate.py", "measure"), "known-errors": ("calibration/known_errors.py",)}
OBSERVED = {"calibration": c.OBSERVED_SCHEMA, "known-errors": known_errors.OBSERVED_SCHEMA}
PROBLEM = {"calibration": p.calibration_problem, "known-errors": known_errors.problem}


class Real(unittest.TestCase):
    def each(self, cases, check):
        """CHECK for every case, each in a copy of its own, several at a time. They share this process, so
        CHECK must not patch or change a module."""
        def one(case):
            with tempfile.TemporaryDirectory() as tmp:
                place = os.path.join(os.path.realpath(tmp), "place")
                shutil.copytree(TEMPLATE, place, symlinks=True)
                check(Checkout(place), case)
        with concurrent.futures.ThreadPoolExecutor(min(8, os.cpu_count() or 1)) as pool:
            for case, done in [(case, pool.submit(one, case)) for case in cases]:
                with self.subTest(case=case):
                    done.result()

    def result(self, at, kind, make=False, args=(), **env):
        """The result that a new run writes, or what it said when it left the older one as it was."""
        path = at.at("results/%s.json" % kind)
        write(path, OLD)
        done = at.start(["make", MAKE[kind], "CALIBRATE=--allow-busy"] + list(args), **env) if make else at.python(*(PROGRAM[kind] + ("--allow-busy",)), **env)
        self.assertLessEqual(set(os.listdir(at.at("results"))), {"calibration.json", "known-errors.json"})  # Nothing half-written.
        with open(path, "rb") as f:
            data = f.read()
        if data == OLD.encode():
            self.assertNotEqual(done.returncode, 0, done.stdout)
            return done.stderr
        result = p.v.parse(data)
        # The stand-in compiler takes hardly any CPU time, so that one limit says nothing here.
        missed = [r["measure"] for r in result["against_primary"]["generated"] if not r["within"]] if kind == "calibration" else []
        self.assertEqual(done.returncode != 0, bool(missed), done.stderr)
        self.assertIsNone(PROBLEM[kind](result))
        for name, digest in result["provenance"]["files"].items():
            self.assertEqual(sha256(at.at(name)), digest)
        self.assertNotIn(at.place, data.decode())
        for name in REFERENCES:
            self.assertEqual(git(os.path.join(at.state, name), "status", "--porcelain", "--untracked-files=all"), "?? apps/web/tsconfig.redline.json" if name == "element-web" else "")
        return result

    def refused(self, at, kind, why, **more):
        said = self.result(at, kind, **more)
        self.assertIsInstance(said, str)
        self.assertRegex(said, why)

    def changed(self, result):
        source = result["provenance"]["source"]
        self.assertEqual(source["changed_files"], bool(source["changed"]) or source["added_files"])
        return source["changed"], source["added_files"]


class Whole(Real):
    def test_both_recipes_in_an_unchanged_checkout_whatever_the_environment_says(self):
        def check(at, kind):
            decoy = os.path.join(at.place, "origin", "playwright")
            hostile = {"GIT_DIR": decoy + "/.git", "GIT_WORK_TREE": decoy, "GIT_INDEX_FILE": "/nonexistent", "GIT_OBJECT_DIRECTORY": "/nonexistent", "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.worktree", "GIT_CONFIG_VALUE_0": decoy}
            result = self.result(at, kind, make=True, **hostile)
            origin = result["provenance"]
            self.assertEqual(self.changed(result), ([], False))
            self.assertEqual((origin["source"]["commit"], origin["source"]["source_tree"]), (git(at.root, "rev-parse", "HEAD"), git(at.root, "rev-parse", "HEAD:src")))
            self.assertEqual(origin["build"]["compiler"], {"version": "0.0.22", "sha256": sha256(at.at(".toolchain/blood-0.0.22/blood")), "overridden": False})
            for name, path in (("build/redline", "build/redline"), ("typescript/lib/tsc", ".toolchain/typescript-7.1.2/lib/tsc")):
                self.assertEqual(origin["executables"][name], sha256(at.at(path)))
            self.assertEqual(origin["tools"]["typescript"], {"version": "7.1.2", "sha256": c.tree_sha256(at.at(".toolchain/typescript-7.1.2"))})
            element = origin["projects"][0]
            self.assertEqual([x["path"] for x in element["config"]], ["apps/web/tsconfig.redline.json", "apps/web/tsconfig.json"])
            self.assertEqual({k: element["installed"][k] for k in ("basis", "platform", "sha256", "roots", "files", "links")}, {"basis": "pinned", "platform": HERE, "sha256": digest_of(PACKAGES["element-web"]), "roots": ["apps/web/node_modules", "node_modules", "packages/shared-components/node_modules"], "files": 6, "links": 2})
            for name, args in (("calibrate.py", ["show", "results/calibration.json"]), ("known_errors.py", ["show", "results/known-errors.json"])):
                shown = at.python("calibration/" + name, *args)
                self.assertEqual(shown.returncode == 0, os.path.exists(at.at(args[1])), shown.stderr)
                if name == "calibrate.py":
                    shown_calibration = shown.stdout
                if shown.returncode == 0:
                    self.assertIn("were the pinned ones for %s, before and after" % HERE, shown.stdout)
                    self.assertNotIn("independent record", shown.stdout)
                    self.assertNotIn("not recorded", shown.stdout)
            if kind == "calibration":
                self.assertEqual([x["name"] for x in origin["projects"]], ["element-web", "generated", "playwright"])
                self.assertEqual(sorted(r["order"] for x in result["projects"] for r in x["runs"]), list(range(36)))
                part = result["part_c"]
                self.assertEqual((part["enforced"], part["verdict"], [(s["project"], s["chosen"], s["eligible"], s["passed"]) for s in part["selections"]]),
                                 (False, "would fail", [("element-web", "sha256", 61, 60), ("generated", "sha256", 62, 60), ("generated", "workload", 61, 60)]))
                self.assertEqual([f["path"] for f in part["selections"][2]["files"]], RELATED)
                for s in part["selections"]:
                    vitest = s["project"] == "element-web"
                    own = 1 + vitest
                    for run, cases in ((s, 1), (s["no_case"], 0)):
                        for f in run["files"]:
                            self.assertEqual(f["scripts"], {"own": own, "package": 1, "environment": 0, "test": 1, "test_support": 0, "runner": 0, "built_in": 1 + (not vitest)})
                            self.assertEqual([f[k]["package"] for k in ("loaded_units", "executed_units", "functions_run")], [9, 9 - 3 * (not cases), cases])
                            self.assertEqual((f["loaded_units"]["own"] - f["executed_units"]["own"], f["functions_run"]["own"]), (3 * own * (not cases), own * cases))
                        every = {"own": [[60, own]], "package": [[60, 1]], "environment": [], "test": [[1, 60]], "test_support": [], "runner": []}
                        self.assertEqual(run["loaded_by"], every)
                        self.assertEqual(run["transformations"], {"by": "vitest", "count": 62, "scripts": 62, "loads": 180, "by_file": None} if vitest else {"by": "node", "count": 120, "scripts": 61, "loads": 120, "by_file": [2] * 60})
                        self.assertEqual(run["shared"]["own"], {"scripts": own, "by_every_file": own, "by_half": own, "by_one_file": 0, "loads": 60 * own, "evaluations": 60 * own})
                    self.assertEqual({(f["cases_run"], f["cases_found"]) for f in s["no_case"]["files"]}, {(0, 1 if vitest else None)})
                    self.assertEqual([f["path"] for f in s["no_case"]["files"]], [f["path"] for f in s["files"]])
                    self.assertEqual([(f["scripts"]["own"], f["executed_units"]["own"], f["functions_run"]["own"]) for f in s["added_by_cases"]["files"]], [(0, 3 * own, own)] * 60)
                self.assertEqual((part["root_units"], [s["observed_only"] for s in part["selections"]]), (32, [["executed_units", "functions_run"], [], []]))
                self.assertIn("**Observed only for element-web:**", shown_calibration)
                self.assertIn("**in evaluation mode**", shown_calibration)
            else:
                self.assertEqual(origin["projects"][0]["corrections"]["files"], ["apps/web/@types/redline.d.ts", "apps/web/src/a.ts", "apps/web/src/b.ts", "apps/web/src/i18n/strings/en_EN.json", "apps/web/tsconfig.redline.json"])
                self.assertEqual([[x["errors"] for x in q["versions"]] for q in result["projects"]], [[5, 0], [1, 0]])
        self.each(["calibration", "known-errors"], check)

    def test_comparing_files_does_not_make_the_measuring_process_bigger(self):
        """On Linux what it starts would seem to need more memory."""
        script = """if True:
            import resource, sys
            sys.path.insert(0, "calibration")
            import calibrate as c
            p = c.program("calibration/provenance.py")
            peak = lambda: resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)
            before = peak()
            def work():
                return len(bytearray(200 << 20))
            assert p.apart(work) == 200 << 20
            def fail():
                raise c.Stop("said there")
            try:
                p.apart(fail)
            except c.Stop as e:
                assert str(e) == "said there"
            else:
                raise AssertionError
            assert peak() - before < 20 << 20, peak() - before
        """

        def check(at, _):
            done = at.python("-c", script)
            self.assertEqual(done.returncode, 0, done.stderr)
        self.each([None], check)

    def test_a_missed_limit_fails_and_still_writes_every_run(self):
        def check(at, _):
            write(at.at("src/main.blood"), "light\n")
            for args in (["make", "build"], [sys.executable, "-I", "calibration/calibrate.py", "accept"]):
                self.assertEqual(at.start(args).returncode, 0)
            at.commit()
            result = self.result(at, "calibration", make=True)
            self.assertFalse(result["generated_passes"])
            self.assertIn("Types per 1,000 lines", [r["measure"] for r in result["against_primary"]["generated"] if not r["within"]])
            self.assertEqual([len(x["runs"]) for x in result["projects"]], [12] * 3)
        self.each([None], check)


class Changed(Real):
    # What was done, the names that the result gives, and whether it says that files were added.
    STABLE = [
        ("echo >> src/main.blood", ["src/main.blood"], False), ("echo >> package.blood; echo '#' >> Makefile", ["Makefile", "package.blood"], False), ("echo >> calibration/provenance.py", ["calibration/provenance.py"], False),
        ("git update-index --assume-unchanged scripts/a.sh; echo >> scripts/a.sh", ["scripts/a.sh"], False), ("git update-index --skip-worktree validation/validate.py; echo >> validation/validate.py", ["validation/validate.py"], False),
        ("rm src/other.blood", ["src/other.blood"], False), ("chmod +x src/other.blood", ["src/other.blood"], False), ("echo x > src/secret-plan.blood", [], True), ("echo x > src/hidden-plan.blood", [], True),
        ("git rm -q --cached calibration/provenance.py; git commit -qm x", ["calibration/provenance.py"], False),
    ]

    def test_changes_that_stay_the_same_are_named_and_added_files_are_not(self):
        def check(at, case):
            command, names, added = case
            at.shell("git config user.name t; git config user.email t@example.invalid; " + command)
            for kind in MAKE if "provenance" in command else ["calibration"]:
                result = self.result(at, kind, make=True)
                self.assertEqual(self.changed(result), (names, added))
                self.assertNotIn("-plan", json.dumps(result))
            said = at.python("calibration/calibrate.py", "show", "results/calibration.json").stdout
            self.assertIn("**Measured with changes that are not committed: %s.**" % ", ".join(names + ["added files"] * added), said)
        self.each(self.STABLE, check)

    # Done before, and then during the timed runs.
    DRIFT = [
        ("", "echo >> src/main.blood"), ("echo >> src/main.blood", "echo >> src/main.blood"), ("echo x > src/new.blood", "echo >> src/new.blood"), ("echo x > src/hidden.blood", "echo >> src/hidden.blood"),
        ("git update-index --assume-unchanged src/main.blood", "echo >> src/main.blood"), ("git update-index --skip-worktree Makefile; echo >> Makefile", "echo >> Makefile"),
        ("", "echo x > src/new.blood"), ("", "echo x > scripts/hidden"), ("", "rm src/other.blood"), ("", "chmod 600 src/other.blood"), ("", "rm src/other.blood; ln -s main.blood src/other.blood"), ("", "chmod 000 src/other.blood"),
        ("", "echo >> package.blood"), ("", "echo >> scripts/a.sh"), ("", "echo >> calibration/provenance.py"), ("", "echo >> calibration/references.json"), ("", "echo >> calibration/element-web.tsconfig.json"), ("", "echo >> calibration/expected/playwright.json"),
        ("", "git -c user.name=t -c user.email=t@example.invalid commit -q --allow-empty -m more"),
        ("", "echo '#' >> build/redline"), ("", "echo x > .toolchain/typescript-7.1.2/lib/more.d.ts"), ("", "echo x > .toolchain/node-24.24.0/extra"), ("", "rm build/built-from.json"),
        ("", "echo x >> .toolchain/calibration/element-web/node_modules/.pnpm/dep@1/node_modules/dep/unread.js"), ("", "echo x >> .toolchain/calibration/element-web/node_modules/.modules.yaml"),
        ("", "echo x > .toolchain/calibration/element-web/packages/shared-components/node_modules/new.js"), ("", "rm .toolchain/calibration/element-web/apps/web/node_modules/dep; ln -s ../../../node_modules/.pnpm/../.pnpm/dep@1/node_modules/dep .toolchain/calibration/element-web/apps/web/node_modules/dep"),
        ("", "cd .toolchain/calibration/element-web/node_modules/.pnpm/dep@1/node_modules/dep; cp package.json package.json_pacquet-stage_1_2_3"),
        ("", "chmod 755 .toolchain/calibration/playwright/node_modules/dep/index.d.ts"), ("", "echo x > .toolchain/calibration/playwright/packages/core/note.txt"),
        ("", "cd .toolchain/calibration/element-web; git update-index --assume-unchanged pnpm-lock.yaml; echo >> pnpm-lock.yaml"), ("", "echo >> .toolchain/calibration/element-web/apps/web/tsconfig.redline.json"),
    ]

    def test_any_change_during_the_runs_leaves_the_older_result(self):
        def check(at, case):
            kind, (before, during) = case
            at.shell(before or ":")
            self.assertEqual(at.start(["make", "noted-build"]).returncode, 0)
            # Late among the timed runs, so that nothing but the last look can notice it.
            at.hook(tsc=(35, during))
            self.refused(at, kind, "changed|not what was verified|not the pinned ones for|cannot be read|include a link|not built from|not Redline's|not in the pinned commit|leads out")
        self.each([("calibration", case) for case in self.DRIFT] + [("known-errors", case) for case in self.DRIFT if "unread" in case[1] or "main.blood" in case[1] or "commit" in case[1]], check)


class Programs(Real):
    def stand_in(self, at, path, source=None):
        """A file that says that it ran, and then does the same as SOURCE."""
        text = "open(%r, 'w').close()\n" % at.at("ran")
        if source:
            with open(source, encoding="utf-8") as f:
                text += "__file__ = %r\n" % source + f.read().replace("from __future__ import annotations", "")
        write(at.at(path), text)

    def test_another_module_or_package_of_the_same_name_is_not_run(self):
        import fractions
        paths = ["calibration/fractions.py", "validation/fractions.py", "fractions.py", "calibration/validate.py", "calibration/provenance/__init__.py", "calibration/calibrate/__init__.py", "validation/calibrate.py", "provenance.py"]

        def check(at, kind):
            for path in paths:
                self.stand_in(at, path, fractions.__file__ if "fractions" in path else None)
            result = self.result(at, kind, PYTHONPATH=os.pathsep.join(["", at.at("calibration"), "validation", "."]))
            self.assertFalse(os.path.exists(at.at("ran")))
            self.assertEqual(self.changed(result), ([], False))
        self.each(MAKE, check)

    def test_a_program_that_is_not_recorded_leaves_no_result(self):
        import fractions

        def check(at, case):
            kind, late = case
            if late:
                # Loaded only when everything has been timed.
                path, mark = ("calibration/calibrate.py", "        load_at_end = os") if kind == "calibration" else ("calibration/known_errors.py", "    result = {")
                with open(at.at(path)) as f:
                    text = f.read()
                self.assertEqual(text.count(mark), 1)
                write(at.at(path), text.replace(mark, "%ssys.path.insert(0, %r); import late\n%s" % (re.match(" *", mark).group(), at.at("other"), mark)))
                write(at.at("other/late.py"), "")
                return self.refused(at, kind, "not recorded: other/late.py")
            self.stand_in(at, "other/fractions.py", fractions.__file__)
            self.refused(at, kind, "not recorded: other/fractions.py", PYTHONPATH=at.at("other"))
        self.each([(kind, late) for kind in MAKE for late in (False, True)], check)

    def test_an_old_compiled_copy_is_never_run(self):
        """Python trusts such a copy without comparing it to the source."""
        script = "import py_compile, sys; py_compile.compile(sys.argv[1], invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)"

        def check(at, kind):
            for path in p.PROGRAMS:
                with open(at.at(path)) as f:
                    text = f.read()
                write(at.at(path), "raise SystemExit('an old copy ran')\n")
                self.assertEqual(at.python("-c", script, path, flags=()).returncode, 0)
                write(at.at(path), text)
            self.assertIn("an old copy ran", at.python("-c", "import sys; sys.path.insert(0, 'calibration'); import calibrate").stderr)
            self.result(at, kind)
        self.each(MAKE, check)


class Counting(Real):
    """What the tests load, as part of a calibration and alone."""

    def test_wrong_outcomes_and_counts_leave_the_older_result(self):
        def check(at, case):
            wrong, why = case
            write(os.path.join(at.place, "other-tests"), wrong)
            self.refused(at, "calibration", why)
            alone = at.python("calibration/calibrate.py", "count")
            self.assertEqual(alone.returncode, 1)
            self.assertRegex(alone.stderr, why)
        self.each([("one more script", "do not load what is recorded"), ("an unknown script", "fits no class: unknown.js"), ("one test file less", "no coverage for"), ("a failed test", "exited with 1"), ("a script of another size", "do not load what is recorded(.|\n)*loaded_units"), ("less that runs", "generated, by sha256(.|\n)*functions_run"), ("another test of the same number", "do not load what is recorded(.|\n)*outcomes_sha256")], check)

    def test_a_run_without_a_case_that_is_not_one(self):
        def check(at, case):
            when, wrong, why = case
            write(os.path.join(at.place, "other-tests" + when), wrong)
            done = at.python("calibration/calibrate.py", "count")
            self.assertEqual(done.returncode, 1)
            self.assertRegex(done.stderr, why)
            if wrong == "a case that runs":
                self.refused(at, "calibration", why)
        none = "-without-a-case"
        # What is wrong in any run stops a calibration in the same way. That is shown once.
        self.each([(none, "a case that runs", "without a case the tests exited with 0, and did not only load the selected files: src/t"), (none, "a failed test", "did not only load|without a case the tests exited"), (none, "another test of the same number", "without a case running, other cases were found"),
                   (none, "a case of the file's name", "generated: a case ran, or a test file did not say that none did"), (none, "one test file less", "no coverage for"), (none, "one more script", "without a case: (.|\n)*do not load|do not load what is recorded(.|\n)*without a case: "),
                   # And how often something was transformed, in either run.
                   *[(when, wrong, why) for when in ("", none) for wrong, why in (("a transformation more", "Vite transformed 64 modules, and Vitest kept 63"), ("one kept from an earlier run", "a module that was not transformed in this run"), ("another function of that name", "how often Vite transformed a module is not clear"),
                                                                                ("types removed by nobody", "generated: it is not known how often"), ("types removed too seldom", "generated: Node.js removed types from fewer scripts"), ("nothing transformed", "it is not clear whether a script was transformed|Vite transformed|not transformed in this run|do not load"))]], check)

    def test_a_change_while_the_tests_run(self):
        def check(at, during):
            at.hook(tests=(6, during))
            self.refused(at, "calibration", "changed|not the pinned ones for|not what was used")
        self.each(["echo x >> %snode_modules/.pnpm/dep@1/node_modules/dep/unread.js" % References.ELEMENT, "echo >> src/main.blood", "echo >> calibration/loaded_scripts.py", "echo >> calibration/held_out.py", "echo >> calibration/outcomes-reporter.mjs", "echo >> calibration/node-outcomes-reporter.mjs", "echo >> calibration/script-texts.cjs", "echo >> calibration/source-map-comments.cjs", "echo >> calibration/expected/scripts.json"], check)

    # In the copy of element-web, which only exists while the tests run.
    COPY = "cd \"$AT\"; while ! [ -e pnpm-lock.yaml ]; do cd ..; done; "
    UNREAD = "node_modules/.pnpm/dep@1/node_modules/dep/unread.js"
    # (when, what is done to a project, why it is refused). The counts and outcomes stay the same.
    TAMPERED = [
        ({"tests": 1}, COPY + "echo x >> " + UNREAD, "copy of element-web is not what was verified: " + UNREAD), ({"tests": 1}, COPY + "echo >> apps/web/src/a.ts", "not what was verified: apps/web/src/a.ts"),
        ({"tests": 1}, COPY + "rm " + UNREAD, "not what was verified: " + UNREAD), ({"tests": 1}, COPY + "chmod 600 " + UNREAD, "not what was verified: " + UNREAD), ({"tests": 1}, COPY + "echo x > node_modules/new.js", "not what was verified: node_modules/new.js"),
        ({"tests": 1}, COPY + "echo x >> packages/shared-utils/lib/made.js", "not what was verified: packages/shared-utils/lib/made.js"), ({"tests": 1}, COPY + "echo x > packages/shared-utils/lib/more.js", "not what was verified: packages/shared-utils/lib/more.js"),
        ({"tests": 1}, COPY + "rm packages/shared-utils/node_modules/@typescript/old; ln -s ../../src packages/shared-utils/node_modules/@typescript/old", "not what was verified: packages/shared-utils/node_modules/@typescript/old"),
        ({"tests": 1}, COPY + "mkdir node_modules/.vitest-cache; ln -s ../dep node_modules/.vitest-cache/link", "what Vitest kept of a module cannot be read"), ({"tests": 1}, COPY + "mkdir node_modules/.vitest-cache; ln -s ../dep node_modules/.vitest-cache/_metadata.json", "what Vitest kept of a module cannot be read"),
        ({"tests": 1}, COPY + "mkdir node_modules/.vitest-cache; mkfifo node_modules/.vitest-cache/%s" % ("b" * 40), "what Vitest kept of a module cannot be read"), ({"tests": 2}, COPY + "mkdir node_modules/.vitest-cache; ln -s ../../pnpm-lock.yaml node_modules/.vitest-cache/%s" % ("b" * 40), "what Vitest kept of a module cannot be read"),
        ({"build": 3}, COPY + "ln -s nowhere node_modules/.vitest-cache", "build ran its tests"), ({"tests": 1}, COPY + "mkdir .git; echo x > .git/config", "not what was verified: .git/config"),
        ({"build": 1}, COPY + "echo x >> " + UNREAD, "not what was verified: " + UNREAD), ({"build": 3}, COPY + "echo >> pnpm-lock.yaml", "not what was verified: pnpm-lock.yaml"), ({"build": 2}, COPY + "echo x > packages/module-api/made.js", "not what was verified: packages/module-api/made.js"),
        ({"build": 2}, COPY + "mkdir packages/module-api/lib; ln -s ../src packages/module-api/lib/link", "build made a link"), ({"build": 3}, COPY + "mkdir node_modules/.vitest-cache", "build ran its tests"),
        ({"tests": 2}, COPY + "echo x >> " + UNREAD, "copy of element-web is not what was verified: " + UNREAD), ({"tests": 2}, COPY + "echo x > packages/shared-utils/lib/more.js", "not what was verified: packages/shared-utils/lib/more.js"),
        # What another run kept is not only looked for before: whatever is there and not of this run is noticed.
        ({"tests": 2}, COPY + "mkdir node_modules/.vitest-cache; printf 'x\\n//# vitestCache=W3siaWQiOiIxIn0sIi9hIl0=' > node_modules/.vitest-cache/%s" % ("a" * 40), "what Vitest kept of a module cannot be read"),
        ({"tests": 3}, "cd \"$AT/..\"; echo x >> node_modules/dep/index.d.ts", "generated project changed"), ({"tests": 4}, "cd \"$AT/..\"; echo x >> node_modules/dep/index.d.ts", "generated project changed"), ({"tests": 6}, "cd \"$AT/..\"; echo x > repo/more.ts", "generated project is not what its commit holds"), ({"tests": 5}, "cd \"$AT/..\"; echo >> repo/src/b.ts", "generated project is not what its commit holds"),
        # What it was copied from.
        ({"tests": 4}, "cd .toolchain/calibration/*/*/repo/..; echo x >> node_modules/dep/index.d.ts", "generated project changed"), ({"tests": 5}, "cd .toolchain/calibration/*/*/repo/..; echo >> repo/src/b.ts", "generated project is not what its commit holds"),
    ]

    def test_a_change_to_the_very_files_that_the_tests_use(self):
        def check(at, case):
            when, during, why = case
            [(tool, start)] = when.items()
            at.hook(**{tool: (start, during)})
            self.refused(at, "calibration", why)
        self.each(self.TAMPERED, check)

    def test_nothing_is_accepted_from_changed_files(self):
        def check(at, case):
            when, during, why = case
            [(tool, start)] = when.items()
            before = p.tree(at.at("calibration"), "it")
            at.hook(**{tool: (start, during)})
            done = at.python("calibration/calibrate.py", "accept")
            self.assertEqual(done.returncode, 1, done.stdout)
            self.assertRegex(done.stderr, why)
            self.assertEqual(p.tree(at.at("calibration"), "it"), before)
        self.each(self.TAMPERED, check)

    def test_a_copy_that_is_not_the_original_is_never_run(self):
        def check(at, command):
            write(at.at(".toolchain/node-24.24.0/bin/cp"), "#!/bin/sh\nset -e\n/bin/cp \"$@\"\necho x >> \"$3/%s\"\n" % self.UNREAD, 0o755)
            before = p.tree(at.at("calibration"), "it")
            at.hook()
            done = at.python("calibration/calibrate.py", command)
            self.assertEqual(done.returncode, 1, done.stdout)
            self.assertIn("the copy of element-web is not what was verified: " + self.UNREAD, done.stderr)
            self.assertEqual([os.path.exists(os.path.join(at.place, "count-" + tool)) for tool in ("build", "tests")], [False, False])
            self.assertEqual(p.tree(at.at("calibration"), "it"), before)
        self.each(["count", "accept", "accept-generated"], check)

    def test_a_copy_of_the_generated_project_that_is_not_the_original_is_never_run(self):
        def check(at, command):
            write(at.at(".toolchain/node-24.24.0/bin/cp"), "#!/bin/sh\nset -e\n/bin/cp \"$@\"\ncase \"$3\" in */generated) echo x >> \"$3/node_modules/dep/index.d.ts\" ;; esac\n", 0o755)
            at.hook()
            done = at.python("calibration/calibrate.py", command)
            self.assertEqual(done.returncode, 1, done.stdout)
            self.assertIn("the copy of the generated project changed", done.stderr)
            with open(os.path.join(at.place, "count-tests")) as f:
                self.assertEqual(f.read(), "2")  # Only element-web's.
        self.each(["count", "accept", "accept-generated"], check)

    def test_the_place_of_the_copies_is_private_short_and_gone_afterwards(self):
        def check(at, case):
            fails, during = case
            seen = os.path.join(at.place, "seen")
            at.hook(tests=(3, "cd \"$AT/../..\"; pwd -P > '%s'; ls -ld . >> '%s'; %s" % (seen, seen, during)))
            done = at.python("calibration/calibrate.py", "count")
            self.assertEqual(done.returncode != 0, fails, done.stderr)
            with open(seen) as f:
                place, mode = f.read().splitlines()
            self.assertRegex(place, "^(/private)?/var/tmp/redline-*[a-z0-9_]{8}$")
            self.assertEqual((len(place), mode[:10]), (32, "drwx------"))
            self.assertFalse(os.path.lexists(place))
            self.assertNotIn(place, done.stdout)
        self.each([(False, "true"), (True, "exit 1"), (True, "echo x >> generated/node_modules/dep/index.d.ts")], check)

    def test_alone_it_times_and_writes_nothing(self):
        def check(at, _):
            self.assertEqual(at.start(["make", "noted-build"]).returncode, 0)
            at.hook()
            # Without Git's own files, as `git status` refreshes its index.
            look = lambda: [{name: about for name, about in p.tree(at.at(path), "it", skip=None).items() if ".git" not in name.split("/")} for path in ("calibration", ".toolchain", "src")]
            before = look()
            done = at.python("calibration/calibrate.py", "count")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn("Exactly the recorded counts. Nothing was timed", done.stdout)
            self.assertIn("| CPU time of 60 test files | not measured | not measured | factor of 1.5 | **missing evidence** |", done.stdout)
            self.assertEqual(look(), before)
            self.assertFalse(os.path.exists(at.at("results")))
            with open(os.path.join(at.place, "count-tsc")) as f:
                self.assertEqual(f.read(), "2")  # Its counts and its files, for the generated project alone.
        self.each([None], check)

    def test_a_changed_generator_is_recorded_without_touching_the_references(self):
        def check(at, _):
            write(at.at("src/main.blood"), "light\n")
            self.assertEqual(at.start(["make", "noted-build"]).returncode, 0)
            before = p.tree(at.at("calibration"), "it")
            recorded = json.loads(known_errors.read(at.at("calibration/expected/scripts.json")))["selections"]
            refused = at.python("calibration/calibrate.py", "count")
            self.assertEqual(refused.returncode, 1)
            self.assertIn("generated is not the project that was calibrated", refused.stderr)
            self.assertEqual(p.tree(at.at("calibration"), "it"), before)
            done = at.python("calibration/calibrate.py", "accept-generated")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn("Recorded for the generated project alone. Nothing was timed.", done.stdout)
            after = p.tree(at.at("calibration"), "it")
            self.assertEqual({path for path in set(before) | set(after) if before.get(path) != after.get(path)}, {"expected/generated.json", "expected/scripts.json"})
            now = json.loads(known_errors.read(at.at("calibration/expected/scripts.json")))["selections"]
            self.assertEqual(json.dumps(now[0]), json.dumps(recorded[0]))
            self.assertTrue(all(a["commit"] != b["commit"] for a, b in zip(now[1:], recorded[1:])))
            self.assertEqual(at.python("calibration/calibrate.py", "count").returncode, 0)
        self.each([None], check)

    def test_what_is_wrong_is_never_recorded_for_the_generated_project(self):
        def check(at, case):
            broken, change, why, tests = case
            path = at.at("calibration/expected/scripts.json")
            said = json.loads(known_errors.read(path))
            change(said["selections"])
            write(path, json.dumps(said))
            self.assertEqual(at.start(["make", "noted-build"]).returncode, 0)
            before = p.tree(at.at("calibration"), "it")
            at.hook(**({"tsc": (1, broken)} if broken else {}))
            done = at.python("calibration/calibrate.py", "accept-generated")
            self.assertEqual(done.returncode, 1, done.stdout)
            self.assertRegex(done.stderr, why)
            self.assertEqual(p.tree(at.at("calibration"), "it"), before)
            self.assertEqual(os.path.exists(os.path.join(at.place, "count-tests")), tests)
        same = lambda selections: None
        self.each([
            # The compiler finds the same error both times, which `describe` accepts from a reference.
            ("echo \"import { z } from './missing';\" >> \"$AT/src/a.ts\"", same, "does not pass its type check: the compiler exited with 2 and reported 1 errors", False),
            (None, lambda x: x[0].update(eligible=1), "because a reference does not load what is recorded", True), (None, lambda x: x[0]["files"][0]["scripts"].update(own=9), "because a reference does not load what is recorded", True),
            (None, lambda x: x.pop(0), "because other selections", True), (None, lambda x: x.pop(), "because other selections", True), (None, lambda x: x[1].update(chosen="other"), "because other selections", True),
        ], check)

    def test_an_element_web_that_is_not_the_pinned_one_is_never_run(self):
        def check(at, _):
            at.hook()
            at.shell("echo x >> %snode_modules/.pnpm/dep@1/node_modules/dep/unread.js" % References.ELEMENT)
            done = at.python("calibration/calibrate.py", "count")
            self.assertEqual(done.returncode, 1)
            self.assertIn("not the pinned ones", done.stderr)
            self.assertFalse(os.path.exists(os.path.join(at.place, "count-tests")))
        self.each([None], check)

    def test_a_result_from_before_the_counts_can_still_be_shown(self):
        def check(at, _):
            result = self.result(at, "calibration")
            old, unsized, unpaired = uncounted(result, c.UNCOUNTED_SCHEMA), without_sizes(result), without_pairs(result)
            path = "results/calibration.json"
            # With sizes, but only of the runs with cases, as `git show 5256750` wrote it. Part C says the same.
            write(at.at(path), json.dumps(unpaired))
            shown = at.python("calibration/calibrate.py", "show", path)
            self.assertEqual(shown.returncode, 0, shown.stderr)
            self.assertIn("Loaded size, in", shown.stdout)
            self.assertNotIn("Initialization", shown.stdout)
            self.assertNotIn("Transformations", shown.stdout)
            write(at.at(path), json.dumps(result))
            newer = at.python("calibration/calibrate.py", "show", path).stdout
            self.assertTrue(newer.startswith(shown.stdout.rstrip("\n")))
            self.assertIn("| Transformations | 62 | 62 | 120 | 120 | 120 | 120 |", newer)
            for wrong in (dict(unpaired, schema=c.SCHEMA), dict(result, schema=c.UNPAIRED_SCHEMA), dict(unpaired, schema=c.UNSIZED_SCHEMA), dict(unsized, schema=c.UNPAIRED_SCHEMA), dict(unpaired, part_c=result["part_c"]), dict(result, part_c=unpaired["part_c"])):
                self.assertIsNotNone(p.calibration_problem(wrong))
            # With the numbers of scripts but without sizes, as `git show e5d6ec9` wrote it.
            write(at.at(path), json.dumps(unsized))
            shown = at.python("calibration/calibrate.py", "show", path)
            self.assertEqual(shown.returncode, 0, shown.stderr)
            self.assertIn("| Loaded size of own modules, median | not measured | not measured | factor of 1.5 | **missing evidence** |", shown.stdout)
            self.assertNotIn("Loaded size, in", shown.stdout)
            self.assertNotIn("| Test files |", shown.stdout)
            files = result["provenance"]["files"]
            for wrong in (dict(unsized, schema=c.SCHEMA), dict(result, schema=c.UNSIZED_SCHEMA), dict(unsized, part_c=result["part_c"]), dict(result, part_c=unsized["part_c"]), dict(unsized, provenance=result["provenance"]), dict(unsized, schema=c.UNCOUNTED_SCHEMA),
                          dict(result, provenance=dict(result["provenance"], files={**files, "calibration/unnamed-scripts.cjs": "0" * 64})), dict(result, provenance=dict(result["provenance"], files={k: x for k, x in files.items() if "source-map" not in k}))):
                self.assertIsNotNone(p.calibration_problem(wrong))
            write(at.at(path), json.dumps(old))
            shown = at.python("calibration/calibrate.py", "show", path)
            self.assertEqual(shown.returncode, 0, shown.stderr)
            self.assertIn("were the pinned ones", shown.stdout)
            self.assertNotIn("Part C", shown.stdout)
            # Neither kind passes for the other.
            for wrong in (dict(old, part_c=result["part_c"]), dict(old, schema=c.SCHEMA), dict(result, schema=c.UNCOUNTED_SCHEMA)):
                self.assertIsNotNone(p.calibration_problem(wrong))
        self.each([None], check)


def filled(run):
    """The recorded rows of one run, with some number for all that is not recorded."""
    return [dict(f, scripts=dict(f["scripts"], built_in=1), **{k: f["evaluations"] for k in run["observed_only"]}) for f in run["files"]]


def without_pairs(result):
    """The same result as the programs wrote it before they ran the tests without a case."""
    result = copy.deepcopy(result)
    result["schema"] = c.UNPAIRED_SCHEMA
    result["provenance"]["files"]["calibration/expected/scripts.json"] = "0" * 64
    for s in result["part_c"]["selections"]:
        for k in ("loaded_by", "transformations", "shared", "no_case", "added_by_cases"):
            del s[k]
    return result


def without_sizes(result):
    """The same result as the programs wrote it before they counted sizes. Its record was another one."""
    result, sizes = without_pairs(result), ("loaded_units", "executed_units", "functions_run")
    result["schema"], files, part = c.UNSIZED_SCHEMA, result["provenance"]["files"], result["part_c"]
    for path in ("calibration/script-texts.cjs", "calibration/source-map-comments.cjs"):
        del files[path]
    files.update({"calibration/unnamed-scripts.cjs": "0" * 64, "calibration/expected/scripts.json": "0" * 64})
    del part["root_units"]
    for s in part["selections"]:
        del s["observed_only"]
        for at in [s["percentiles"]] + s["files"]:
            for k in sizes:
                del at[k]
    for row in part["limits"]:
        if row["measure"].startswith("Loaded size"):
            row.update(value=None, primary=None, verdict="missing evidence")
    return result


def uncounted(result, schema):
    """The same result as the programs wrote it before they counted scripts."""
    result = copy.deepcopy(result)
    result["schema"] = schema
    del result["part_c"]
    for path in p.COUNTING:
        del result["provenance"]["files"][path]
    return result


class Builds(Real):
    def test_a_source_that_changes_during_the_build_or_before_the_measurement(self):
        def check(at, case):
            kind, hook, why = case
            at.hook(**hook)
            self.refused(at, kind, why, make=True)
        edit = "echo >> src/main.blood"
        # The second start of the compiler is after build/redline was made. `fetch` starts Redline first.
        self.each([(kind, hook, why) for kind in MAKE for hook, why in (({"blood": (2, edit)}, "changed during the build"), ({"blood": (2, "echo '#' >> .toolchain/blood-0.0.22/blood")}, "changed during the build"))]
                  + [("calibration", {"redline": (1, edit)}, "was not built from"), ("calibration", {"redline": (1, "echo '#' >> build/generate-project")}, "was not built from")], check)

    def test_references_are_fetched_and_checked_by_the_recipe(self):
        def check(at, change):
            shutil.rmtree(os.path.join(at.state, "element-web"))
            os.remove(os.path.join(at.state, "element-web.installed.json"))
            at.hook(pnpm=(1, change or ":"))
            if change:
                return self.refused(at, "calibration", "was not built from", make=True)
            self.assertEqual(self.changed(self.result(at, "calibration", make=True)), ([], False))
        self.each([None, "echo >> src/main.blood"], check)

    def test_a_build_that_nobody_noted_is_unknown(self):
        def check(at, _):
            self.assertEqual(at.start(["make", "noted-build"]).returncode, 0)
            self.assertEqual(at.start(["make", "build"]).returncode, 0)
            self.assertIsNone(self.result(at, "calibration")["provenance"]["build"])
            self.assertIn("by which compiler build/redline was built is not recorded", at.python("calibration/calibrate.py", "show", "results/calibration.json").stdout)
        self.each([None], check)

    def test_another_compiler_is_said_and_not_named(self):
        def check(at, _):
            shutil.copy(at.at(".toolchain/blood-0.0.22/blood"), at.at("build/private-blood"))
            result = self.result(at, "calibration", make=True, args=["BLOOD=" + at.at("build/private-blood")])
            self.assertEqual(result["provenance"]["build"]["compiler"], {"version": None, "sha256": sha256(at.at("build/private-blood")), "overridden": True})
            self.assertNotIn("private-blood", json.dumps(result))
        self.each([None], check)


class References(Real):
    ELEMENT, PLAYWRIGHT = ".toolchain/calibration/element-web/", ".toolchain/calibration/playwright/"
    WRONG = [
        ("mkdir -p E/apps/desktop/node_modules/x; echo > E/apps/desktop/node_modules/x/a.js", "where its lockfile has none: apps/desktop/node_modules"), ("mkdir -p P/packages/node_modules; echo > P/packages/node_modules/a.js", "where its lockfile has none"),
        ("ln -s /usr E/node_modules/out", "leads out"), ("ln -s ../../../../.. E/node_modules/out", "leads out"), ("ln -s ../.git/config E/node_modules/out", "leads out"), ("ln -s $PWD/E/node_modules/.pnpm E/node_modules/same", "leads out"),
        ("mv P/node_modules P/packages/core/node_modules; ln -s packages/core/node_modules P/node_modules", "not a directory with packages"), ("rm -rf P/node_modules", "not a directory with packages"), ("mkfifo P/node_modules/pipe", "neither a file"),
        ("echo x > E/apps/web/src/more.ts", "not in the pinned commit: apps/web/src/more.ts"), ("echo x > E/apps/web/src/hidden.ts", "not in the pinned commit"), ("mv P/.git P/git; ln -s git P/.git", "directory of its own"),
        ("cd E; git update-index --assume-unchanged .gitignore; echo >> .gitignore", "changed files"), ("cd E; git update-index --skip-worktree pnpm-lock.yaml; echo >> pnpm-lock.yaml", "changed files"),
        ("mv P/ .toolchain/moved; ln -s ../moved .toolchain/calibration/playwright", "directory of its own"), ("sed -i.old 's/v1.66.1/v1.66.2/' calibration/references.json; rm calibration/references.json.old", "not installed as references.json says"),
        ("ln -s main.blood src/link.blood", "include a link: src/link.blood"), ("mv src real; ln -s real src", "include a link: src"), ("rm calibration/expected/playwright.json", "missing: calibration/expected/playwright.json"), ("rm -rf .git", "git failed|Git checkout"),
        ("mkdir ../outer; git -C .. init -q; rm -rf .git", "Git checkout"),
        # Packages that were wrong all along. That they do not change would show nothing.
        ("echo x >> E/node_modules/.pnpm/dep@1/node_modules/dep/unread.js", "element-web: the installed packages are not the pinned ones"), ("rm E/node_modules/.pnpm/dep@1/node_modules/dep/unread.js", "not the pinned ones"),
        ("echo x > E/packages/shared-components/node_modules/new.js", "not the pinned ones"), ("rm E/packages/shared-components/node_modules/dep", "not the pinned ones"), ("echo x >> P/node_modules/dep/index.d.ts", "playwright: the installed packages are not the pinned ones"),
        ("rm E/apps/web/node_modules/dep; ln -s ../../../node_modules/.pnpm/../.pnpm/dep@1/node_modules/dep E/apps/web/node_modules/dep", "not the pinned ones"), ("rm E/apps/web/node_modules/dep; cp -R E/node_modules/.pnpm/dep@1/node_modules/dep E/apps/web/node_modules/dep", "not the pinned ones"),
    ]
    PINS = [(None, "does not pin"), ({}, "does not pin"), ({"Plan9 mips": "0" * 64}, "not a SHA-256 for each supported"), (dict({HERE: digest_of(PACKAGES["playwright"])}, **{"Plan9 mips": "0" * 64}), "not a SHA-256 for each supported"),
            ({HERE: "0" * 63}, "not a SHA-256"), ({HERE: digest_of(PACKAGES["playwright"]).upper()}, "not a SHA-256"), ({HERE: digest_of(PACKAGES["playwright"]) + "\n"}, "not a SHA-256"), ({HERE: None}, "not a SHA-256"), ("0" * 64, "not a SHA-256"),
            ({name: "0" * 64 for name in c.PLATFORMS if name != HERE}, "no installed packages are pinned for " + HERE), ({name: "0" * 64 for name in c.PLATFORMS}, "not the pinned ones for " + HERE)]

    def test_without_the_right_pin_nothing_is_measured_accepted_or_downloaded(self):
        def check(at, case):
            pin, why = case
            pins = json.loads(known_errors.read(at.at("calibration/references.json")))
            pins["references"][1].pop("installed_sha256")
            pins["references"][1].update({} if pin is None else {"installed_sha256": pin})
            write(at.at("calibration/references.json"), json.dumps(pins))
            at.hook()
            expected = p.tree(at.at("calibration"), "it", skip=None)
            for kind in MAKE:
                self.refused(at, kind, why)
            for command in ("accept",) if "not the pinned" in why else ("accept", "fetch"):
                done = at.python("calibration/calibrate.py", command)
                self.assertEqual(done.returncode, 1)
                self.assertRegex(done.stderr, why)
            self.assertEqual(p.tree(at.at("calibration"), "it", skip=None), expected)
            for tool in ("tsc", "pnpm", "npm"):
                self.assertFalse(os.path.exists(os.path.join(at.place, "count-" + tool)))
        self.each(self.PINS, check)

    def test_a_stamp_neither_vouches_for_packages_nor_is_lost_when_a_pin_is_added(self):
        def check(at, _):
            with open(at.at(".toolchain/calibration/element-web.installed.json")) as f:
                self.assertNotIn("installed_sha256", json.load(f)["reference"])
            at.shell("echo x >> %snode_modules/.pnpm/dep@1/node_modules/dep/unread.js" % self.ELEMENT)
            self.assertIn("element-web already installed", at.python("calibration/calibrate.py", "fetch").stdout)
            self.refused(at, "calibration", "not the pinned ones", make=True)
            self.assertEqual(at.python("calibration/calibrate.py", "accept").returncode, 1)
        self.each([None], check)

    def test_another_c_library_is_another_platform(self):
        for library, supported in (("glibc 2.39", True), ("", False), (None, False), (ValueError("unknown"), False)):
            with mock.patch.object(c.platform, "system", lambda: "Linux"), mock.patch.object(c.platform, "machine", lambda: "x86_64"), mock.patch.object(c.os, "confstr", side_effect=[library]):
                self.assertEqual(c.this_platform() in c.PLATFORMS, supported)

    def test_the_real_pins_cover_every_platform(self):
        for ref in c.load("references.json")["references"]:
            self.assertEqual(set(ref["installed_sha256"]), set(c.PLATFORMS))
            for name in c.PLATFORMS:
                with mock.patch.object(c, "this_platform", lambda: name):
                    self.assertEqual(c.pinned_packages(ref), (name, ref["installed_sha256"][name]))

    def test_what_is_wrong_from_the_start_is_refused_before_anything_runs(self):
        def check(at, case):
            command, why = case
            at.shell(re.sub(r"\bP/", self.PLAYWRIGHT, re.sub(r"\bE/", self.ELEMENT, command)).replace("cd E;", "cd %s;" % self.ELEMENT))
            at.hook()
            for kind in MAKE:
                self.refused(at, kind, why)
            self.assertFalse(os.path.exists(os.path.join(at.place, "count-tsc")))
        self.each(self.WRONG, check)

    @unittest.skipIf(os.geteuid() == 0, "root reads everything")
    def test_what_cannot_be_read_is_refused(self):
        def check(at, path):
            at.shell("chmod 000 " + path)
            try:
                self.refused(at, "calibration", "cannot be read|Permission denied")
            finally:
                at.shell("chmod 755 " + path)
        self.each([self.ELEMENT + "node_modules/.pnpm/dep@1/node_modules/dep/unread.js", self.PLAYWRIGHT + "node_modules/dep", "src"], check)

    def test_a_replaced_commit_is_not_believed(self):
        def check(at, _):
            commit = git(at.root, "rev-parse", "HEAD")
            tree = git(at.root, "rev-parse", "HEAD:src")
            at.shell("echo >> src/main.blood")
            at.commit()
            other = git(at.root, "rev-parse", "HEAD")
            git(at.root, "reset", "-q", "--soft", commit)
            git(at.root, "replace", commit, other)
            result = self.result(at, "calibration")
            self.assertEqual((result["provenance"]["source"]["source_tree"], self.changed(result)), (tree, (["src/main.blood"], False)))
        self.each([None], check)


class Baselines(Real):
    def make(self, at):
        """Runs the recipe. Whatever it says, it leaves everything as it was."""
        watched = [at.at(".toolchain"), at.at("calibration"), at.at("results")]
        before = [p.tree(path, "it", skip=None) for path in watched]
        done = at.start(["make", "installed-baselines"])
        self.assertEqual([p.tree(path, "it", skip=None) for path in watched], before)
        self.assertEqual([name for name in os.listdir(at.at(".toolchain")) if name.startswith("baseline-")], [])
        return done, [line.split(" | ") for line in done.stdout.splitlines() if line.startswith("baseline: ")]

    def prepare(self, at):
        """An installation, a result and a record that are not to be touched, or used."""
        write(at.at("results/calibration.json"), OLD)
        at.shell("echo x >> %snode_modules/.pnpm/dep@1/node_modules/dep/unread.js" % References.ELEMENT)
        if os.path.exists(os.path.join(at.place, "installations.jsonl")):
            os.remove(os.path.join(at.place, "installations.jsonl"))
        at.hook()

    def test_two_new_installations_each_with_nothing_in_common(self):
        def check(at, _):
            self.prepare(at)
            done, lines = self.make(at)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertEqual([(line[0], line[1], line[3], line[4]) for line in lines], [("baseline: " + name, HERE, "installed_sha256 " + digest_of(PACKAGES[name]), "is pinned") for name in PACKAGES])
            with open(os.path.join(at.place, "installations.jsonl")) as f:
                found = [json.loads(line) for line in f]
            self.assertEqual(len(found), 6)
            for n in range(4):  # The project, the package manager, the home directory and the cache.
                self.assertEqual(len({one[n] for one in found}), 6)
            self.assertEqual(len({one[5] for one in found if len(one) > 5}), 4)  # The package store: npm has none.
            for one in found:
                state = os.path.dirname(os.path.dirname(one[2]))
                self.assertTrue(state.startswith(at.at(".toolchain/baseline-")))
                self.assertTrue(all(path.startswith(state + os.sep) for path in one[:4] + one[5:6]))
                self.assertEqual((one[4], one[6:]), ([], [False] if len(one) > 5 else []))  # Empty, and no store yet.
            self.assertFalse(os.path.exists(os.path.join(at.place, "count-tsc")))
        self.each([None], check)

    def test_different_installations_give_no_digest(self):
        def check(at, case):
            tool, start, names = case
            self.prepare(at)
            at.hook(**{tool: (start, "echo x > ../other-" + tool)})
            done, lines = self.make(at)
            self.assertNotEqual(done.returncode, 0)
            for name, line in zip(PACKAGES, lines):
                self.assertEqual("none: two new installations differ" in line[-1], name in names, line)
                self.assertEqual("installed_sha256" in " ".join(line), name not in names)
            self.assertIn("not confirmed", done.stderr)
        # From the second installation of element-web on, the held-out reference is different both times.
        self.each([("pnpm", 2, ["element-web"]), ("npm", 2, ["playwright"]), ("pnpm", 4, ["tailwindcss"])], check)

    def test_a_digest_without_a_pin_or_with_another_is_said_and_not_written(self):
        def check(at, case):
            pin, said = case
            self.prepare(at)
            pins = json.loads(known_errors.read(at.at("calibration/references.json")))
            pins["references"][0]["installed_sha256"] = pin
            write(at.at("calibration/references.json"), json.dumps(pins))
            done, lines = self.make(at)
            self.assertNotEqual(done.returncode, 0)
            self.assertEqual([line[-1] for line in lines], [said, "is pinned", "is pinned"])
            self.assertEqual(lines[0][3], "installed_sha256 " + digest_of(PACKAGES["element-web"]))
            self.assertIn("not confirmed: element-web", done.stderr)
        self.each([(None, "is NOT PINNED YET"), ({}, "is NOT PINNED YET"), ({HERE: "0" * 64}, "is NOT THE PINNED ONE, which is " + "0" * 64)], check)

    def test_the_held_out_reference_keeps_its_own_record(self):
        def check(at, _):
            self.prepare(at)
            record = json.loads(known_errors.read(at.at("calibration/expected/tailwindcss.json")))
            record["installed_sha256"][HERE] = "0" * 64
            write(at.at("calibration/expected/tailwindcss.json"), json.dumps(record))
            done, lines = self.make(at)
            self.assertNotEqual(done.returncode, 0)
            self.assertEqual([line[-1] for line in lines], ["is pinned", "is pinned", "is NOT THE PINNED ONE, which is " + "0" * 64])
        self.each([None], check)

    def test_what_a_package_manager_prints_is_not_repeated(self):
        def check(at, command):
            self.prepare(at)
            at.shell(command)
            done, lines = self.make(at)
            self.assertNotEqual(done.returncode, 0)
            self.assertRegex(lines[1][-1], "^none: ")
            self.assertNotIn("Traceback", done.stdout + done.stderr)
            self.assertNotIn("secret", done.stdout + done.stderr)
        # It fails after it printed something, and another archive is never unpacked.
        self.each(["""echo '{"npm": [1, "echo secret; exit 1"]}' > ../hook.json""", "for archive in ../archives/npm-*; do echo secret >> $archive; done"], check)


class LeftOver(Real):
    """The second copy of a package's file that pnpm sometimes leaves on macOS."""
    DEP = "node_modules/.pnpm/dep@1/node_modules/dep"
    LEAVE = "cd %s; cp package.json package.json_pacquet-stage_$$_1798649547153528000_12\n" % DEP

    def again(self, at, after):
        """Nothing is installed, and the next installation ends with AFTER."""
        write(os.path.join(at.place, "other-after-pnpm"), after)
        shutil.rmtree(at.state)
        os.mkdir(at.state)

    def test_it_is_removed_only_where_it_was_seen(self):
        def check(at, _):
            mac = HERE.startswith("Darwin")
            # Seen beside package.json, LICENSE and lib/index.js.
            self.again(at, self.LEAVE + "cp unread.js unread.js_pacquet-stage_$$_1798654267245985000_1\n")
            done = at.start(["make", "installed-baselines"])
            lines = [line.split(" | ")[-1] for line in done.stdout.splitlines() if line.startswith("baseline: ")]
            # The held-out reference has another pnpm and an installer of its own. There nothing is removed.
            self.assertEqual([line == "is pinned" for line in lines], [mac, True, False], done.stdout + done.stderr)
            self.assertEqual(done.stdout.count("left-over copies removed: 2"), 2 * mac)
            if not mac:
                return self.refused(at, "calibration", "not the pinned ones", make=True)
            self.assertEqual(self.changed(self.result(at, "calibration", make=True)), ([], False))
            self.assertNotIn("_pacquet-stage_", " ".join(p.tree(at.state, "it", skip=None)))
        self.each([None], check)

    def test_other_bytes_and_later_copies_are_not_removed(self):
        def check(at, later):
            self.again(at, "" if later else self.LEAVE + "echo >> package.json_pacquet-stage_$$_1798649547153528000_12\n")
            done = at.python("calibration/calibrate.py", "fetch")
            self.assertEqual(done.returncode, 0, done.stderr)
            if later:
                at.shell("cd .toolchain/calibration/element-web; " + self.LEAVE)
                self.assertIn("already installed", at.python("calibration/calibrate.py", "fetch").stdout)
            for kind in MAKE:
                self.refused(at, kind, "element-web: the installed packages are not the pinned ones", make=kind == "calibration")
            self.assertEqual(sum("_pacquet-stage_" in path for path in p.tree(at.state, "it", skip=None)), 1)
        self.each([False, True], check)

    @unittest.skipIf(os.geteuid() == 0 or not HERE.startswith("Darwin"), "only on macOS, and root can do everything")
    def test_a_failure_leaves_no_stamp(self):
        def check(at, command):
            self.again(at, self.LEAVE + command)
            done = at.python("calibration/calibrate.py", "fetch")
            at.shell("chmod -R u+rwx .toolchain/calibration/element-web")
            self.assertEqual(done.returncode, 1)
            self.assertIn("cannot remove what pnpm left over: Permission denied", done.stderr)
            self.assertNotIn("Traceback", done.stderr)
            self.assertFalse(os.path.exists(os.path.join(at.state, "element-web.installed.json")))
        self.each(["chmod 000 package.json_*", "chmod 000 package.json", "chmod 555 .", "chmod 000 ."], check)

    def test_nothing_else_is_removed(self):
        name = "package.json_pacquet-stage_1_2_3"
        dep = "cd %s; " % self.DEP
        alone = ["cp package.json " + shown for shown in ("package.json_pacquet-stage_1_2", "package.json_pacquet-stage_1_2_3_4", "package.json_pacquet-stage_a_2_3", "package.json_pacquet-stage_1_2_", "package.json_pacquet-stage_1_2_\u0663", "package.json_pacquet-stage_1_2_3.js",
                 "'package.json_pacquet-stage_1_2_3\n'", "Package.json_pacquet-stage_1_2_3", "my-package.json_pacquet-stage_1_2_3", "package.json-pacquet-stage_1_2_3")]
        alone += ["cp index.d.ts index.d.ts_pacquet-stage_1_2_3; echo >> index.d.ts_pacquet-stage_1_2_3", "cp package.json index.d.ts_pacquet-stage_1_2_3", "cp package.json _pacquet-stage_1_2_3", "cp -R . ../dep_pacquet-stage_1_2_3", "mv package.json " + name, "echo x > " + name, "ln -s package.json " + name, "mv package.json " + name + "; ln -s %s package.json" % name, "mkfifo " + name, "mkdir " + name, "rm package.json; mkfifo package.json; echo '{}' > " + name,
                  "mkdir lib; cp package.json lib/" + name, "mkdir lib; ln -s ../package.json lib; cp package.json lib/" + name]
        cases = [dep + command for command in alone]
        copy = "cp %s/package.json %%s; cp %s/package.json %%s/%s" % (self.DEP, self.DEP, name)
        cases += ["mkdir -p %s; " % place + copy % (place, place) for place in ("src", "node_modules/other", "node_modules/.pnpm", "node_modules/.pnpm/dep@1", "node_modules/.pnpm/dep@1/node_modules", "node_modules/.pnpm/dep@1/node_modules/.bin", "node_modules/.pnpm/dep@1/node_modules/@s", "apps/web/node_modules/other")]
        # A package that is a link to one elsewhere.
        cases += ["mkdir -p out/dep; " + copy % ("out/dep", "out/dep") + "; ln -s ../../../../out/dep node_modules/.pnpm/dep@1/node_modules/linked; ln -s ../../out node_modules/.pnpm/out"]
        for command in cases:
            with self.subTest(command=command), tempfile.TemporaryDirectory() as home:
                write(os.path.join(home, self.DEP, "package.json"), "{}\n")
                write(os.path.join(home, self.DEP, "index.d.ts"), "export {};\n")
                subprocess.run(["/bin/sh", "-ec", command], cwd=home, check=True)
                listed = lambda: sorted((at, sorted(ds), sorted(ns)) for at, ds, ns in os.walk(home))
                before = listed()
                self.assertEqual(c.remove_left_over(home), 0)
                self.assertEqual(listed(), before)
                # Those that do belong are removed beside it, and only those.
                package, files = os.path.join(home, "node_modules/.pnpm/a@1/node_modules/@s/a"), ("package.json", "LICENSE", "lib/index.js", "node_modules/in/a.js")
                for file in files:
                    write(os.path.join(package, file), file)
                clean = listed()
                for file in files:
                    write(os.path.join(package, file + "_pacquet-stage_1_2_3"), file)
                self.assertEqual(c.remove_left_over(home), len(files))
                self.assertEqual(listed(), clean)

    def test_nothing_is_removed_through_a_link(self):
        for linked in ("", "node_modules", "node_modules/.pnpm"):
            with self.subTest(linked=linked), tempfile.TemporaryDirectory() as tmp:
                home, outside = os.path.join(tmp, "home"), os.path.join(tmp, "outside")
                for name in ("package.json", "package.json_pacquet-stage_1_2_3"):
                    write(os.path.join(home, self.DEP, name), "{}\n")
                os.rename(os.path.normpath(os.path.join(home, linked)), outside)
                os.symlink(outside, os.path.normpath(os.path.join(home, linked)))
                before = p.tree(outside, "it", skip=None)
                with self.assertRaisesRegex(c.Stop, "not in a directory of its own"):
                    c.remove_left_over(home)
                self.assertEqual(p.tree(outside, "it", skip=None), before)

    def test_only_pnpm_on_macos(self):
        for system, manager, count in (("Darwin", "pnpm", 1), ("Linux", "pnpm", 0), ("Darwin", "npm", 0)):
            with self.subTest(system=system, manager=manager), tempfile.TemporaryDirectory() as state, mock.patch.object(c, "STATE", state), mock.patch.object(c.platform, "system", lambda: system), \
                    mock.patch.object(c, "command", lambda *args, **more: ""), mock.patch.object(c, "package_manager", lambda *args: []), mock.patch.object(c, "remove_left_over", side_effect=[1]) as remove:
                said = c.fetch_reference({"name": "x", "version": "v1", "repository": "", "commit": "", "package_manager": manager}, {manager: {"version": "1"}})
                self.assertEqual((said, remove.call_count), ("x v1 installed" + ", left-over copies removed: 1" * count, count))
                # The next one finds a stamp, and never looks.
                self.assertIn("already installed", c.fetch_reference({"name": "x", "version": "v1", "repository": "", "commit": "", "package_manager": manager}, {manager: {"version": "1"}}))
                self.assertEqual(remove.call_count, count)


class Corrections(Real):
    # During the first correction's runs, or between it and the next.
    CASES = ["echo x >> E/apps/web/src/a.ts", "echo x >> E/packages/shared-components/src/index.ts", "echo '//' >> E/apps/web/tsconfig.redline.json", "echo '//' >> E/apps/web/tsconfig.json", "rm E/apps/web/@types/redline.d.ts",
             "chmod +x E/apps/web/src/a.ts", "rm E/apps/web/src/i18n/strings/en_EN.json; ln -s ../../a.ts E/apps/web/src/i18n/strings/en_EN.json", "echo x > E/apps/web/new.txt", "cd E; git update-index --assume-unchanged apps/web/src/a.ts apps/web/src/b.ts",
             "touch E/.git/index.lock"]

    def test_a_change_that_putting_back_would_hide(self):
        def check(at, case):
            command, start = case
            home = os.path.join(at.state, "element-web")
            at.hook(tsc=(start, re.sub(r"\bE/", References.ELEMENT, command).replace("cd E;", "cd %s;" % References.ELEMENT)))
            harmless = "update-index" in command
            # An index that hides the corrections changes no file, so the runs are sound and it is still put back.
            said = self.result(at, "known-errors")
            self.assertEqual(isinstance(said, dict), harmless, said)
            if not harmless:
                self.assertRegex(said, "changed during the measurement|different errors|exited with|index.lock|No such file")
            self.assertEqual(c.unlike_commit(home, git(os.path.join(at.place, "origin", "element-web"), "rev-parse", "HEAD")), [])
            self.assertFalse(os.path.exists(home + "/apps/web/@types/redline.d.ts"))
            self.assertEqual(sha256(home + "/apps/web/tsconfig.redline.json"), sha256(at.at("calibration/element-web.tsconfig.json")))
        # Start 3 is the first run of the corrected version and 4 the last before the next correction.
        self.each([(command, start) for command in self.CASES for start in ((4,) if "update-index" in command else (3, 4))], check)

    def test_a_correction_that_stops_halfway_is_undone(self):
        def check(at, _):
            home = os.path.join(at.state, "element-web")
            before = p.tree(home, "it")
            edits = known_errors.Edits(home)
            write(os.path.join(home, "apps/web/tsconfig.redline.json"), "{}")
            with self.assertRaisesRegex(c.Stop, "cannot correct tsconfig.redline.json"):
                known_errors.correct_element_web(home, [], edits)
            self.assertTrue(os.path.exists(home + "/apps/web/@types/redline.d.ts"))
            edits.undo()
            after = p.tree(home, "it")
            self.assertEqual({x for x in set(before) | set(after) if before.get(x) != after.get(x)}, {"apps/web/tsconfig.redline.json"})
        self.each([None], check)


class Links(Real):
    """Something of the user's that a link leads to. Nothing may write there."""

    def test_the_configuration_is_never_written_through_a_link(self):
        def check(at, case):
            what, kind = case
            home, outside = os.path.join(at.state, "element-web"), os.path.join(at.place, "outside")
            config = home + "/apps/web/tsconfig.redline.json"
            if what in ("file", "hard link", "dangling"):
                os.remove(config)
                write(outside + "/kept", "mine\n")
                os.link(outside + "/kept", config) if what == "hard link" else os.symlink(outside + ("/kept" if what == "file" else "/new"), config)
            else:
                linked = {"directory": home + "/apps/web", "parent": home + "/apps", "reference": home, "git": home + "/.git"}[what]
                write(config, "mine\n")
                os.rename(linked, outside)
                os.symlink(outside, linked)
            before = p.tree(outside, "it", skip=None)
            if what == "hard link":
                # It gets a file of its own, so the other name keeps what it had.
                self.assertIsInstance(self.result(at, kind), dict)
            else:
                self.refused(at, kind, "not a file of its own|changed files|directory of its own")
            self.assertEqual(p.tree(outside, "it", skip=None), before)
        self.each([(what, "calibration") for what in ("file", "hard link", "dangling", "directory", "parent", "reference", "git")] + [("file", "known-errors"), ("reference", "known-errors")], check)

    def test_a_result_and_a_build_note_are_never_written_through_a_link(self):
        def check(at, kind):
            outside = os.path.join(at.place, "kept")
            write(outside, "mine\n")
            os.makedirs(at.at("results"), exist_ok=True)
            links = ["results/%s.json.new" % kind, "build/building.json", "build/built-from.json"]
            for path in links:
                if os.path.lexists(at.at(path)):
                    os.remove(at.at(path))
                os.symlink(outside, at.at(path))
            done = at.start(["make", MAKE[kind], "CALIBRATE=--allow-busy"])
            result = at.at("results/%s.json" % kind)
            self.assertTrue(os.path.exists(result), done.stderr)
            os.remove(result)
            os.symlink(outside, result)
            at.start(["make", MAKE[kind], "CALIBRATE=--allow-busy"])
            self.assertFalse(os.path.islink(result))
            self.assertEqual(sorted(os.listdir(at.at("results"))), ["%s.json" % kind, "%s.json.new" % kind])
            with open(outside) as f:
                self.assertEqual(f.read(), "mine\n")
        self.each(MAKE, check)

    def test_undoing_does_not_follow_a_directory_that_became_a_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            home, outside = os.path.join(tmp, "home"), os.path.join(tmp, "outside")
            write(home + "/src/a.ts", "old")
            edits = known_errors.Edits(home)
            edits.write(home + "/src/a.ts", "new")
            os.rename(home + "/src", outside)
            os.symlink(outside, home + "/src")
            edits.undo()
            self.assertEqual(known_errors.read(outside + "/a.ts"), "new")

    def test_a_failed_replacement_leaves_the_older_file_and_nothing_else(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp + "/a", "old")
            with mock.patch.object(c.os, "replace", side_effect=OSError), self.assertRaises(OSError):
                c.replace_file(tmp + "/a", b"new")
            self.assertEqual((os.listdir(tmp), known_errors.read(tmp + "/a")), (["a"], "old"))


class Results(Real):
    def test_a_new_result_that_is_not_whole_is_refused(self):
        def check(at, kind):
            whole = self.result(at, kind, make=True)

            def altered(value, *keys):
                result = copy.deepcopy(whole)
                at_ = result
                for key in keys[:-1]:
                    at_ = at_[key]
                if value is None:
                    del at_[keys[-1]]
                else:
                    at_[keys[-1]] = value
                return result
            origin = ("provenance",)
            broken = [altered(None, *keys) for keys in [origin] + [origin + (k,) for k in whole["provenance"]] + [origin + ("files", k) for k in whole["provenance"]["files"]] + [(k,) for k in whole if k != "provenance"]]
            broken += [altered(None, "projects", 0, "runs", 3), altered(None, *origin, "projects", 1), altered(None, *origin, "projects", 0, "installed", "basis"), altered("verified", *origin, "projects", 0, "installed", "basis"), altered("observed", *origin, "projects", 0, "installed", "basis")]
            broken += [altered(None, *origin, "projects", 0, "installed", "platform"), altered("Plan9 mips", *origin, "projects", 0, "installed", "platform"), altered(OBSERVED[kind], "schema")]
            broken += [altered(True, *origin, "source", "changed_files"), altered(["src/x"], *origin, "source", "changed"), altered(["../x"], *origin, "source", "changed"), altered("7.1.3", "typescript"), altered(1, "projects", 0, "runs", 5, "wall_ns" if kind == "calibration" else "user_cpu_ns")]
            broken += [altered(kind, "schema"), altered(4, *origin, "settings", "rounds"), altered("more", "note"), altered("/Users/somebody", "host", "os_version"), [], None, {}]
            for n, result in enumerate(broken):
                self.assertIsNotNone(PROBLEM[kind](result), n)
            path = at.at("results/%s.json" % kind)
            write(path, json.dumps(broken[0]))
            shown = at.python(PROGRAM[kind][0], "show", path)
            self.assertEqual((shown.returncode, shown.stdout), (1, ""))
            self.assertRegex(shown.stderr, "not a sound")
        self.each(MAKE, check)

    def observed(self, result, kind):
        """The same result as the programs wrote it before packages were pinned."""
        result = uncounted(result, OBSERVED[kind]) if kind == "calibration" else dict(copy.deepcopy(result), schema=OBSERVED[kind])
        for project in result["provenance"]["projects"]:
            if project["installed"]:
                del project["installed"]["platform"]
                project["installed"]["basis"] = "observed"
        return result

    def test_an_older_result_can_still_be_shown_and_says_that_its_packages_were_not_compared(self):
        def check(at, kind):
            old = self.observed(self.result(at, kind, make=True), kind)
            old["provenance"]["files"]["calibration/references.json"] = "0" * 64
            path = at.at("results/%s.json" % kind)
            write(path, json.dumps(old))
            shown = at.python(PROGRAM[kind][0], "show", path)
            self.assertEqual(shown.returncode, 0, shown.stderr)
            self.assertIn("has not been checked against an independent record", shown.stdout)
            self.assertNotIn("the pinned ones", shown.stdout)
            for project in (0, -1):
                for changes in ({"basis": "pinned"}, {"platform": HERE}, {"basis": "pinned", "platform": HERE}):
                    new = copy.deepcopy(old)
                    new["provenance"]["projects"][project]["installed"].update(changes)
                    self.assertIsNotNone(PROBLEM[kind](new))
        self.each(MAKE, check)

    def test_packages_of_another_platform_than_the_machine(self):
        def check(at, kind):
            result = self.result(at, kind, make=True)
            # As if the pins had changed since, so that only the platform is left to compare.
            result["provenance"]["files"]["calibration/references.json"] = "0" * 64
            self.assertIsNone(PROBLEM[kind](result))
            result["provenance"]["projects"][-1]["installed"]["platform"] = next(name for name in c.PLATFORMS if name != HERE)
            self.assertIn("those of another platform", PROBLEM[kind](result))
        self.each(MAKE, check)

    def test_what_only_this_machine_can_know(self):
        for value, words, wrong in (("CPU of alice", {"alice"}, True), ("CPU of malice", {"alice"}, False), ("see /home", set(), True)):
            result = {"host": dict(HOST, cpu_model=value), "python": "3.9", "provenance": {"source": {"changed": []}}}
            with mock.patch.object(p.v, "private_words", lambda: words):
                self.assertEqual(p.private_problem(result) is not None, wrong)

    def test_show_refuses_evidence_that_is_missing_or_contradicts_itself(self):
        def swap_orders(r):
            first, second = r["projects"][0]["runs"][0], r["projects"][1]["runs"][0]
            first["order"], second["order"] = second["order"], first["order"]

        def contradict_peak(r):
            # On Linux it can be unknown already.
            r["generator"]["peak_rss_bytes"] = copy.deepcopy(r["generator"]["wall_ns"]) if r["generator"]["peak_rss_bytes"] is None else None

        def fail_all(r, status):
            for q in r["projects"]:
                for run in q["runs"]:
                    if run["exit_status"]:
                        run["exit_status"] = status
        origin = lambda r: r["provenance"]
        def as_observed(r):
            # It names the present pins, so it cannot be of the time before them.
            older = self.observed(r, "calibration" if "generator" in r else "known-errors")
            r.clear()
            r.update(older)
        both = {
            "other packages than the pinned ones": lambda r: origin(r)["projects"][0]["installed"].update(sha256="0" * 64), "packages that were not compared": as_observed,
            "no projects": lambda r: (r["projects"].clear(), origin(r)["projects"].clear()), "projects in another order": lambda r: (r["projects"].reverse(), origin(r)["projects"].reverse()),
            "one project less": lambda r: (r["projects"].pop(), origin(r)["projects"].pop()), "another project": lambda r: (r["projects"][0].update(name="other"), origin(r)["projects"][0].update(name="other")),
            "another commit": lambda r: (r["projects"][0].update({"commit": "1" * 40} if "commit" in r["projects"][0] else {}), origin(r)["projects"][0].update(commit="1" * 40)),
            "no variants": lambda r: origin(r)["settings"]["variants"].clear(), "a variant without its arguments": lambda r: origin(r)["settings"]["variants"][1]["arguments"].clear(), "no arguments": lambda r: origin(r)["settings"]["arguments"].clear(),
            "another time limit": lambda r: origin(r)["settings"].update(timeout_s=1), "no installed packages": lambda r: origin(r)["projects"][0]["installed"]["roots"].clear(), "no installed files": lambda r: origin(r)["projects"][-1]["installed"].update(files=0),
            "no configuration": lambda r: origin(r)["projects"][0]["config"].clear(), "errors but another exit": lambda r: fail_all(r, 1), "errors but a clean exit": lambda r: fail_all(r, 0), "no runs": lambda r: r["projects"][0]["runs"].clear(),
            "runs in another order": lambda r: r["projects"][0]["runs"].reverse(),
        }
        cases = {
            "calibration": dict(both, **{
                "two runs' order swapped": swap_orders, "generator's median": lambda r: r["generator"]["cpu_ns"].update(median=0), "generator's range": lambda r: r["generator"]["wall_ns"].update(max=1), "generator's peak": contradict_peak,
                "a failed generation": lambda r: r["generator"]["runs"][0].update(exit_status=1), "one generation less": lambda r: r["generator"]["runs"].pop(), "another role": lambda r: r["projects"][1].update(role="primary"), "errors not counted": lambda r: r["projects"][0].update(known_errors=0),
                "lines by origin": lambda r: r["projects"][0]["complexity"]["lines_by_origin"].update(own_source=0), "a distribution": lambda r: r["projects"][0]["topology"]["imports_per_source_file"].update(median=9), "a warning left out": lambda r: r["warnings"].clear(),
                "part C enforced": lambda r: r["part_c"].update(enforced=True), "part C in no known mode": lambda r: r["part_c"].update(enforced=0), "part C with 1.0 for 1": lambda r: r["part_c"]["selections"][0]["percentiles"]["scripts"]["own"].update(p50=float(r["part_c"]["selections"][0]["percentiles"]["scripts"]["own"]["p50"])),
                "a count that is true": lambda r: r["part_c"]["selections"][0]["files"][0]["scripts"].update(test=True), "tests that do not add up": lambda r: r["part_c"]["selections"][0]["files"][0].update(passed=2), "other outcomes": lambda r: r["part_c"]["selections"][0]["files"][0].update(outcomes_sha256="0" * 64), "part C passed": lambda r: r["part_c"].update(verdict="would pass"), "a time out of nowhere": lambda r: r["part_c"]["limits"][-1].update(value=1, primary=1, verdict="would pass"),
                "a line of part C less": lambda r: r["part_c"]["limits"].pop(), **{"another " + k: lambda r, k=k: r["part_c"]["selections"][1]["files"][0][k].update(own=2) for k in ("loaded_units", "executed_units", "functions_run")}, "more that ran than was loaded": lambda r: r["part_c"]["selections"][0]["files"][0]["executed_units"].update(package=10),
                "nothing said to be observed only": lambda r: r["part_c"]["selections"][0]["observed_only"].clear(), "more observed only": lambda r: r["part_c"]["selections"][1]["observed_only"].append("functions_run"), "another place": lambda r: r["part_c"].update(root_units=33), "a size without its limit": lambda r: r["part_c"]["limits"][4].update(verdict="missing evidence"), "a size left out": lambda r: r["part_c"]["selections"][0]["files"][0].pop("loaded_units"),
                "a case that ran": lambda r: r["part_c"]["selections"][0]["no_case"]["files"][0].update(cases_run=1), "nothing without a case": lambda r: r["part_c"]["selections"][1].pop("no_case"), "another count without a case": lambda r: r["part_c"]["selections"][1]["no_case"]["files"][0]["loaded_units"].update(own=1), "another difference": lambda r: r["part_c"]["selections"][0]["added_by_cases"]["files"][0]["functions_run"].update(own=-2),
                "another percentile of the differences": lambda r: r["part_c"]["selections"][0]["added_by_cases"]["percentiles"]["functions_run"]["own"].update(p10=0), "another script shared": lambda r: r["part_c"]["selections"][0]["shared"]["own"].update(by_every_file=1), "other scripts shared": lambda r: r["part_c"]["selections"][0]["no_case"]["loaded_by"].update(own=[[40, 3]]),
                "another transformation": lambda r: r["part_c"]["selections"][0]["transformations"].update(count=63), "a transformation in another file": lambda r: r["part_c"]["selections"][1]["transformations"]["by_file"].__setitem__(slice(0, 2), [1, 3]), "Vitest's transformations by file": lambda r: r["part_c"]["selections"][0]["transformations"].update(by_file=[1] * 60),
                "another count": lambda r: r["part_c"]["selections"][1]["files"][0]["scripts"].update(own=2), "another percentile": lambda r: r["part_c"]["selections"][0]["percentiles"]["scripts"]["own"].update(p50=9),
                "a test file less": lambda r: r["part_c"]["selections"][0]["files"].pop(), "a selection less": lambda r: r["part_c"]["selections"].pop(), "counts of another commit": lambda r: r["part_c"]["selections"][0].update(commit="1" * 40)}),
            "known-errors": dict(both, **{
                "no corrected files": lambda r: origin(r)["projects"][0]["corrections"]["files"].clear(), "no known errors": lambda r: r["projects"][0]["versions"][0].update(errors=0), "no types": lambda r: r["projects"][0]["versions"][1].update(types=0),
                "corrected but with errors": lambda r: [run.update(exit_status=2) for run in r["projects"][0]["runs"]]}),
        }

        def check(at, kind):
            whole = self.result(at, kind, make=True)
            show = lambda: at.python(PROGRAM[kind][0], "show", "results/%s.json" % kind)
            self.assertEqual(show().returncode, 0)
            for peak in (None, 1 << 20) if kind == "calibration" else ():
                # Known or not, whatever this system says: sound as it is, and refused once contradicted.
                result = copy.deepcopy(whole)
                for run in result["generator"]["runs"]:
                    run["peak_rss_bytes"] = peak
                result["generator"].update(c.generator_cost(result["generator"]["runs"]))
                for status in (0, 1):
                    write(at.at("results/%s.json" % kind), json.dumps(result))
                    self.assertEqual(show().returncode, status, peak)
                    contradict_peak(result)
            for name, change in cases[kind].items():
                result = copy.deepcopy(whole)
                change(result)
                self.assertNotEqual(json.dumps(result), json.dumps(whole), name)
                write(at.at("results/%s.json" % kind), json.dumps(result))
                shown = show()
                self.assertEqual((shown.returncode, shown.stdout), (1, ""), name)
                self.assertRegex(shown.stderr, "not a sound", name)
        self.each(MAKE, check)

    # They stay as they are, and none is added without its origin.
    FIRST = {
        "2026-12-25-apple-m4-1.json": "a9d70803c3c54f84bcb9b183f825abffbede551e796f38a479779e071288a9f2",
        "2026-12-25-apple-m4-2.json": "2d1ec94fd502d15e3a29fa7feb0562371ab8a89a8190ee536b6e316e2b47c9b9",
        "2026-12-25-apple-m4-generated-1.json": "b4fc754300133f1638a8eee573ca92ad23718a27a82f26be719e10467394231c",
        "2026-12-25-apple-m4-generated-2.json": "8eed1720ab55aad751f65ac6b828ff966b6d7dfd0ac872a86c51f5e20fa4b689",
        "2026-12-25-apple-m4-known-errors.json": "8d7597b4ebf24d86c93cb6035fe4485290f7b80bd8d2fc1d8f8231880b92e430",
    }

    def test_the_first_results_are_unchanged_and_every_later_one_says_where_it_comes_from(self):
        home = os.path.join(c.HERE, "results")
        self.assertLessEqual(set(self.FIRST), set(os.listdir(home)))
        for name in sorted(os.listdir(home)):
            with self.subTest(name=name):
                path = os.path.join(home, name)
                kind = "known-errors" if name.endswith("known-errors.json") else "calibration"
                with open(path, "rb") as f:
                    result = p.v.parse(f.read())
                if name in self.FIRST:
                    self.assertEqual(sha256(path), self.FIRST[name])
                    self.assertIsNotNone(PROBLEM[kind](result))
                    shown = subprocess.run([sys.executable, "-B", os.path.join(c.ROOT, PROGRAM[kind][0]), "show", path], stdout=subprocess.PIPE, check=True, universal_newlines=True).stdout
                    self.assertIn("is not recorded, and cannot be found out now", shown)
                    self.assertIn("| Types | 1,057,061 |", shown)
                else:
                    self.assertIsNone(PROBLEM[kind](result))

    def test_no_older_result_can_show_a_part_c(self):
        """Nothing would check it: the first results are shown as they are."""
        with open(os.path.join(c.HERE, "results", "2026-12-25-apple-m4-generated-2.json"), "rb") as f:
            first = p.v.parse(f.read())
        self.assertEqual(first["schema"], "redline.calibration/2")
        scripts = sys.modules.get("loaded_scripts") or c.program("calibration/loaded_scripts.py")
        counted = c.load("expected", "scripts.json")["selections"]
        for run in [run for s in counted for run in (s, s["no_case"])]:
            run["files"] = filled(run)
        part = scripts.part_c(counted)
        part.update(enforced=True, verdict="would pass", limits=[dict(row, verdict="would pass") for row in part["limits"]])
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "calibration.json")
            for schema in c.FIRST_SCHEMAS + (c.OBSERVED_SCHEMA, c.UNCOUNTED_SCHEMA, c.UNSIZED_SCHEMA, c.UNPAIRED_SCHEMA, c.SCHEMA):
                for added in (part, None):
                    with self.subTest(schema=schema, added=added is not None):
                        write(path, json.dumps(dict(first, schema=schema, part_c=added)))
                        shown = subprocess.run([sys.executable, "-B", os.path.join(c.HERE, "calibrate.py"), "show", path], stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
                        self.assertEqual((shown.returncode, shown.stdout), (1, ""))
                        self.assertIn("not a sound calibration result", shown.stderr)

    def test_real_figures_fit_the_new_schemas(self):
        """The first results with a made-up origin: the stand-ins alone would not show that a specification is too narrow."""
        scripts = sys.modules.get("loaded_scripts") or c.program("calibration/loaded_scripts.py")
        for name in ("2026-12-25-apple-m4-generated-1.json", "2026-12-25-apple-m4-generated-2.json", "2026-12-25-apple-m4-known-errors.json"):
            with self.subTest(name=name), open(os.path.join(c.HERE, "results", name), "rb") as f:
                result = p.v.parse(f.read())
                kind = "known-errors" if name.endswith("known-errors.json") else "calibration"
                digest = "a" * 64
                projects = [{"name": q["name"], "commit": q.get("commit", "b" * 40), "lockfile_sha256": None if q["name"] == "generated" else digest, "packages_sha256": result["generator"]["packages_sha256"] if q["name"] == "generated" else None,
                             "config": [{"path": "tsconfig.json", "sha256": digest}], "installed": None if q["name"] == "generated" else {"basis": "pinned", "platform": "Darwin arm64", "roots": ["node_modules"], "files": 1, "links": 0, "sha256": digest},
                             "corrections": {"files": ["a.ts"], "sha256": digest} if kind == "known-errors" else None} for q in result["projects"]]
                for q, about in zip(result["projects"], projects):
                    about["lockfile_sha256"] = q.get("lockfile_sha256", about["lockfile_sha256"])
                result.update(schema=c.SCHEMA if kind == "calibration" else known_errors.SCHEMA, date="2026-12-25", node="24.24.0", python="3.9.6", provenance={
                    "source": {"commit": "b" * 40, "source_tree": "c" * 40, "changed_files": False, "changed": [], "added_files": False}, "build": None, "files": {path: digest for path in p.MEASURING[kind]},
                    "executables": {path: digest for path in p.STARTED[kind] + ("typescript/lib/tsc",)}, "tools": {"typescript": {"version": "7.1.2", "sha256": digest}, "node": {"version": "24.24.0", "sha256": digest}}, "projects": projects,
                    "settings": (c if kind == "calibration" else known_errors).settings(False)})
                if kind == "calibration":
                    commits, counted = {q["name"]: q["commit"] for q in result["projects"]}, c.load("expected", "scripts.json")["selections"]
                    for s in counted:
                        s.update(commit=commits[s["project"]], files=filled(s), no_case=dict(s["no_case"], files=filled(s["no_case"])))
                    result["part_c"] = json.loads(json.dumps(scripts.part_c(counted)))
                    self.assertIsNone(PROBLEM[kind](uncounted(result, c.UNCOUNTED_SCHEMA)))
                    self.assertIsNone(PROBLEM[kind](without_sizes(result)))
                    self.assertIsNone(PROBLEM[kind](without_pairs(result)))
                    self.assertIn("Together: **would fail**.", c.to_markdown(result))
                self.assertIsNone(PROBLEM[kind](result))

    def test_a_compiler_configuration_with_comments(self):
        text = '\ufeff{"a": "x // y, }", // c\n "b": [1, 2,], /* , } */ "extends": ["./base", "./c.json"],}'
        self.assertEqual(json.loads(p.without_comments(text[1:])), {"a": "x // y, }", "b": [1, 2], "extends": ["./base", "./c.json"]})
        with tempfile.TemporaryDirectory() as tmp:
            write(tmp + "/app/tsconfig.json", text)
            write(tmp + "/app/base.json", '{"extends": "../root.json"}')
            write(tmp + "/app/c.json", '{"extends": "../root.json"}')
            write(tmp + "/root.json", "{}")
            self.assertEqual([x["path"] for x in p.configurations(tmp, "app/tsconfig.json")], ["app/tsconfig.json", "app/base.json", "app/c.json", "root.json"])
            for extends in ("../../out.json", "some-package/tsconfig.json", "./missing.json"):
                write(tmp + "/root.json", json.dumps({"extends": extends}))
                with self.assertRaises(c.Stop):
                    p.configurations(tmp, "app/tsconfig.json")


if __name__ == "__main__":
    unittest.main()
