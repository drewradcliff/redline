#!/usr/bin/env python3
"""Measures how much the references' known compiler errors change what a type check costs.

usage: known_errors.py [--allow-busy]
       known_errors.py show FILE        print a result as Markdown

Corrects the cause of every error in the installed references, with the fewest changes that do it,
and times both versions in turn. Then it puts the files back and checks that the reference is again
exactly the expected one. Writes results/known-errors.json. docs/calibration.md has the findings.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if __name__ == "__main__":
    # Python looks beside the program first, so a file here could replace one of its own modules.
    sys.path[:] = [p for p in sys.path if os.path.realpath(p) not in {os.path.realpath(d) for d in (HERE, ROOT, os.path.join(ROOT, "validation"))}]
import collections
import datetime
import hashlib
import json
import platform
import re
import types


def program(path):
    """`calibrate.program`, to load calibrate.py itself."""
    at = os.path.join(ROOT, path)
    with open(at, "rb") as f:
        data = f.read()
    module = types.ModuleType(os.path.basename(path)[:-len(".py")])
    module.__file__, module.RAN_SHA256 = at, hashlib.sha256(data).hexdigest()
    sys.modules[module.__name__] = module
    exec(compile(data, at, "exec", dont_inherit=True), module.__dict__)
    return module


c = program("calibration/calibrate.py")

SCHEMA = "redline.known-errors/3"
# Says which packages were installed, but had no independent record to compare them with.
OBSERVED_SCHEMA = "redline.known-errors/2"
# The result of 2026-12-25. It does not say which programs measured, and nothing can tell now.
FIRST_SCHEMA = "redline.known-errors/1"
ROUNDS = 8
KINDS = ("as calibrated", "corrected")
DECLARATION_OFF = ["--declaration", "false"]


def read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


class Edits(collections.OrderedDict):
    """{path: text} of every file that a correction writes, noted before it is written, with what was
    there. So a correction that stops halfway can be undone too."""

    def __init__(self, home):
        super().__init__()
        self.home, self.originals = home, {}

    def write(self, path, text):
        if path not in self:
            self.originals[path] = None
            if os.path.lexists(path):
                with open(path, "rb") as f:
                    self.originals[path] = f.read()
        self[path] = text
        write(path, text)

    def undo(self):
        for path, data in self.originals.items():
            if not c.in_place(self.home, path):
                continue  # A directory became a link. What it leads to is not touched, and the check that follows fails.
            if os.path.islink(path) or data is None and os.path.lexists(path):
                os.remove(path)
            if data is None:
                try:
                    os.rmdir(os.path.dirname(path))  # Only a directory that is left empty goes.
                except OSError:
                    pass
            elif not os.path.isfile(path) or read_bytes(path) != data:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "wb") as f:
                    f.write(data)


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def replace(edits, path, old, new):
    text = read(path)
    if text.count(old) != 1:
        raise c.Stop("cannot correct %s: expected one %r" % (os.path.basename(path), old))
    edits.write(path, text.replace(old, new))


def add_missing(target, source):
    for key, value in source.items():
        if isinstance(value, dict) and isinstance(target.get(key), dict):
            add_missing(target[key], value)
        else:
            target.setdefault(key, value)


def correct_element_web(home, errors, edits):
    app, shared = os.path.join(home, "apps/web"), os.path.join(home, "packages/shared-components/src")
    # 114 errors: the shared components' text is checked against the application's list of keys.
    keys = os.path.join(app, "src/i18n/strings/en_EN.json")
    merged = json.loads(read(keys))
    add_missing(merged, json.loads(read(os.path.join(shared, "i18n/strings/en_EN.json"))))
    edits.write(keys, json.dumps(merged, indent=4, ensure_ascii=False) + "\n")
    # Two: a constant that the package's build defines.
    edits.write(os.path.join(app, "@types/redline.d.ts"), "declare const __VERSION__: string;\n")
    # Two: another entry point of the shared components, which would normally be built first.
    main = '"@element-hq/web-shared-components": ['
    replace(edits, os.path.join(app, "tsconfig.redline.json"), main, '"@element-hq/web-shared-components/numbers": ["../../packages/shared-components/src/core/utils/numbers.ts"],\n            ' + main)
    for error in errors:
        where, code = error.split(" ")
        name, line = re.match(r"(.+)\((\d+),", where).groups()
        path = os.path.join(app, name)
        if code == "TS2820":  # Two: a value that this compiler wants in lower case.
            replace(edits, path, '"Anonymous"', '"anonymous"')
        elif code == "TS2578":  # Four: an error was expected here, and this compiler finds none.
            lines = read(path).split("\n")
            lines[int(line) - 1] = lines[int(line) - 1].replace("@ts-expect-error", "expected an error")
            edits.write(path, "\n".join(lines))


def correct_playwright(home, errors, edits):
    """All 13 errors are scripts that Playwright's build generates."""
    for error in errors:
        importer = os.path.join(home, error.split("(")[0])
        for name in re.findall(r"from '(\.[^']*/generated/[^']+)'", read(importer)):
            path = os.path.normpath(os.path.join(os.path.dirname(importer), name)) + ".ts"
            if not os.path.exists(path):
                edits.write(path, "export const source: string = '';\n")


CORRECT = {"element-web": correct_element_web, "playwright": correct_playwright}


def versions_of(runs, facts, errors):
    """What the runs of each version come to. FACTS are the compiler's counts, in the order of KINDS."""
    def cpu(kind, off):
        return c.statistics([r["user_cpu_ns"] + r["system_cpu_ns"] for r in runs if (r["kind"], r["declaration_off"], r["warmup"]) == (kind, off, False)])
    return [dict(kind=kind, errors=errors if n == 0 else 0, **{k: facts[n][k] for k in ("lines", "types", "instantiations", "live_heap_bytes")},
                 cpu_ns=cpu(kind, False), cpu_ns_declaration_off=cpu(kind, True)) for n, kind in enumerate(KINDS)]


def measure(ref, record):
    record.require_state(ref)  # First, because describing it puts Redline's configuration back.
    args, cwd, expected, _, _ = c.describe(ref)
    if c.differences(expected, c.load("expected", ref["name"] + ".json")):
        raise c.Stop("%s is not the project that was calibrated: run `make calibrate`" % ref["name"])
    home, runs, facts = os.path.join(c.STATE, ref["name"]), [], {}
    edits = Edits(home)

    def put_back():
        try:
            c.command(["git", "checkout", "-q", "--", "."], home)
        finally:
            edits.undo()  # Git's index can be told to overlook a file, so this does not rely on it.
        c.check_reference(ref)

    def one(corrected, extra):
        """Every run goes through here, warmups and diagnostics too, so none can count by mistake."""
        sample, text = c.run(args + extra, cwd)
        if corrected:
            c.require_answer("%s, corrected" % ref["name"], sample, text, 0, [])
        else:
            c.require_answer("%s, as calibrated" % ref["name"], sample, text, expected["exit_status"], expected["errors"])
        return sample, text
    try:
        CORRECT[ref["name"]](home, expected["errors"], edits)
        record.note_corrections(ref, edits)
        now = True

        def switch(corrected):
            # Before putting anything back, which would hide any other change.
            record.require_state(ref, edits if now else None)
            put_back()
            if corrected:
                for path, text in edits.items():
                    write(path, text)
        for n in range(1 + ROUNDS):
            for corrected in ((False, True) if n % 2 else (True, False)):
                switch(corrected)
                now = corrected
                for off in (False, True):
                    sample, _ = one(corrected, DECLARATION_OFF if off else [])
                    runs.append(dict(kind=KINDS[corrected], declaration_off=off, warmup=n == 0, **sample))
                if n == 0:
                    facts[corrected] = c.parse_diagnostics(one(corrected, ["--extendedDiagnostics"])[1])
        record.require_state(ref, edits if now else None)
    finally:
        put_back()
    if c.differences(c.describe(ref)[2], expected):
        raise c.Stop("%s was not put back: delete .toolchain/calibration/%s*" % (ref["name"], ref["name"]))
    return {"name": ref["name"], "versions": versions_of(runs, facts, len(expected["errors"])), "runs": runs}


def problem(result):
    """Why a new result is not whole or contradicts itself, or None."""
    if not isinstance(result, dict) or result.get("schema") not in (SCHEMA, OBSERVED_SCHEMA):
        return "the schema is not %s" % SCHEMA
    p = sys.modules["provenance"]
    v = p.v
    try:
        version = dict({k: v.WHOLE for k in ("errors", "lines", "types", "instantiations", "live_heap_bytes")}, kind=v.WORDS, cpu_ns=p.STATISTICS, cpu_ns_declaration_off=p.STATISTICS)
        spec = dict(p.COMMON, schema=re.compile("|".join(map(re.escape, (SCHEMA, OBSERVED_SCHEMA)))), allowed_busy=v.BOOLEAN, projects=[{"name": v.WORDS, "versions": [version], "runs": [dict(p.SAMPLE, kind=v.WORDS, declaration_off=v.BOOLEAN, warmup=v.BOOLEAN)]}])
        wrong = v.mismatch({k: x for k, x in result.items() if k != "provenance"}, spec, "result") or p.origin_problem(result, "known-errors", result["schema"] == OBSERVED_SCHEMA)
        if wrong:
            return wrong
        if result["provenance"]["settings"] != settings(result["allowed_busy"]):
            return "the settings are not those of the record"
        for project in result["projects"]:
            runs, versions = project["runs"], project["versions"]
            want = [(KINDS[corrected], off, n == 0) for n in range(1 + ROUNDS) for corrected in ((False, True) if n % 2 else (True, False)) for off in (False, True)]
            if [(r["kind"], r["declaration_off"], r["warmup"]) for r in runs] != want:
                return "%s does not have every run in its order" % project["name"]
            if any(r["exit_status"] != (0 if r["kind"] == KINDS[True] else c.WITH_ERRORS) for r in runs):
                return "%s: a run did not exit as its version should" % project["name"]
            if len(versions) != len(KINDS) or not versions[0]["errors"] or not all(x[k] for x in versions for k in ("lines", "types", "instantiations", "live_heap_bytes")) or not all(x[k]["median"] for x in versions for k in ("cpu_ns", "cpu_ns_declaration_off")):
                return "%s: a figure that cannot be zero is" % project["name"]
            if versions != versions_of(runs, versions, versions[0]["errors"]):
                return "%s: the summary does not follow from the runs" % project["name"]
    except (AttributeError, KeyError, TypeError, IndexError):
        return "a part is missing or of another kind"
    return None


def to_markdown(result):
    out = [line for note in c.origin_notes(result) for line in (note, "")]
    for p in result["projects"]:
        old, new = p["versions"]
        out += ["| %s | %d errors | Corrected | Change |" % (p["name"], old["errors"]), "|---|---|---|---|"]
        for label, key, form in (("Types", "types", "{:,.0f}".format), ("Type instantiations", "instantiations", "{:,.0f}".format), ("Compiler memory", "live_heap_bytes", lambda v: "{:,.0f} MiB".format(v / 2**20))):
            out.append("| %s | %s | %s | %+.1f%% |" % (label, form(old[key]), form(new[key]), 100 * (new[key] / old[key] - 1)))
        for label, key in (("CPU time", "cpu_ns"), ("CPU time, declaration check off", "cpu_ns_declaration_off")):
            show = lambda s: "%.2f s (%.2f–%.2f)" % (s["median"] / 1e9, s["min"] / 1e9, s["max"] / 1e9)
            out.append("| %s | %s | %s | %+.1f%% |" % (label, show(old[key]), show(new[key]), 100 * (new[key]["median"] / old[key]["median"] - 1)))
        out.append("")
    return "\n".join(out)


def show(path):
    with open(path, encoding="utf-8") as f:
        result = json.load(f)
    if not isinstance(result, dict) or result.get("schema") != FIRST_SCHEMA:
        c.program("calibration/provenance.py")
        wrong = problem(result)
        if wrong:
            raise c.Stop("not a sound known-errors result: %s" % wrong)
    print(to_markdown(result))


def settings(allow_busy):
    """A result with other ones is not comparable, so changing any of them needs a new schema."""
    return {"allow_busy": allow_busy, "rounds": ROUNDS, "warmup_rounds": 1, "generations": None, "timeout_s": c.TIMEOUT_S, "quiet_wait_s": c.QUIET_WAIT_S, "arguments": c.OUTPUT,
            "variants": [{"kind": kind, "arguments": extra} for kind in KINDS for extra in ([], DECLARATION_OFF)]}


def main(args):
    if len(args) == 2 and args[0] == "show":
        show(args[1])
        return 0
    if args not in ([], ["--allow-busy"]):
        sys.stderr.write(__doc__)
        return 2
    provenance = c.program("calibration/provenance.py")
    # Before waiting, because reading every installed file is work too.
    record = provenance.Record("known-errors", settings(bool(args)))
    host, load = c.wait_until_quiet(bool(args))
    projects = [measure(ref, record) for ref in c.load("references.json")["references"]]
    result = {"schema": SCHEMA, "date": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d"), "host": host, "typescript": "7.1.2", "node": "24.24.0", "python": platform.python_version(),
              "load_average_at_start": load, "allowed_busy": bool(args), "provenance": record.finish(), "projects": projects}
    provenance.write("known-errors.json", c.to_json(result), problem)
    print("\n" + to_markdown(result))
    print("Wrote results/known-errors.json, with every raw run.")
    return 0


def start(args):
    try:
        return main(args)
    except c.Stop as e:
        sys.stderr.write("known_errors: %s\n" % e)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    # Once more from its own file, so that the digest is that of the bytes that do the work.
    sys.exit(program("calibration/known_errors.py").start(sys.argv[1:]))
