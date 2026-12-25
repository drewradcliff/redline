#!/usr/bin/env python3
"""Measures how much the references' known compiler errors change what a type check costs.

usage: known_errors.py [--allow-busy]

Corrects the cause of every error in the installed references, with the fewest changes that do it,
and times both versions in turn. Then it puts the files back and checks that the reference is again
exactly the expected one. Writes results/known-errors.json. docs/calibration.md has the findings.
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import calibrate as c

ROUNDS = 8


def read(path):
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def replace(path, old, new):
    text = read(path)
    if text.count(old) != 1:
        raise c.Stop("cannot correct %s: expected one %r" % (os.path.basename(path), old))
    write(path, text.replace(old, new))


def add_missing(target, source):
    for key, value in source.items():
        if isinstance(value, dict) and isinstance(target.get(key), dict):
            add_missing(target[key], value)
        else:
            target.setdefault(key, value)


def correct_element_web(home, errors):
    """Returns the files it adds."""
    app, shared = os.path.join(home, "apps/web"), os.path.join(home, "packages/shared-components/src")
    # 114 errors: the shared components' text is checked against the application's list of keys.
    keys = os.path.join(app, "src/i18n/strings/en_EN.json")
    merged = json.loads(read(keys))
    add_missing(merged, json.loads(read(os.path.join(shared, "i18n/strings/en_EN.json"))))
    write(keys, json.dumps(merged, indent=4, ensure_ascii=False) + "\n")
    # Two: a constant that the package's build defines.
    declared = os.path.join(app, "@types/redline.d.ts")
    write(declared, "declare const __VERSION__: string;\n")
    # Two: another entry point of the shared components, which would normally be built first.
    main = '"@element-hq/web-shared-components": ['
    replace(os.path.join(app, "tsconfig.redline.json"), main, '"@element-hq/web-shared-components/numbers": ["../../packages/shared-components/src/core/utils/numbers.ts"],\n            ' + main)
    for error in errors:
        where, code = error.split(" ")
        name, line = re.match(r"(.+)\((\d+),", where).groups()
        path = os.path.join(app, name)
        if code == "TS2820":  # Two: a value that this compiler wants in lower case.
            replace(path, '"Anonymous"', '"anonymous"')
        elif code == "TS2578":  # Four: an error was expected here, and this compiler finds none.
            lines = read(path).split("\n")
            lines[int(line) - 1] = lines[int(line) - 1].replace("@ts-expect-error", "expected an error")
            write(path, "\n".join(lines))
    return [declared]


def correct_playwright(home, errors):
    """Returns the files it adds. All 13 errors are scripts that Playwright's build generates."""
    added = []
    for error in errors:
        importer = os.path.join(home, error.split("(")[0])
        for name in re.findall(r"from '(\.[^']*/generated/[^']+)'", read(importer)):
            path = os.path.normpath(os.path.join(os.path.dirname(importer), name)) + ".ts"
            if not os.path.exists(path):
                write(path, "export const source: string = '';\n")
                added.append(path)
    return added


CORRECT = {"element-web": correct_element_web, "playwright": correct_playwright}


def measure(ref):
    args, cwd, expected, _, _ = c.describe(ref)
    if c.differences(expected, c.load("expected", ref["name"] + ".json")):
        raise c.Stop("%s is not the project that was calibrated: run `make calibrate`" % ref["name"])
    home, added, runs, facts = os.path.join(c.STATE, ref["name"]), [], [], {}

    def put_back():
        c.command(["git", "checkout", "-q", "--", "."], home)
        for path in added:
            if os.path.exists(path):
                os.remove(path)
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
        added += CORRECT[ref["name"]](home, expected["errors"])
        changed = c.command(["git", "diff", "--name-only"], home).splitlines()
        if ref["config_from"]:
            changed.append(os.path.join(ref["directory"], ref["config"]))
        fixed = {path: read(path) for path in [os.path.join(home, p) for p in changed] + added}

        def switch(corrected):
            put_back()
            if corrected:
                for path, text in fixed.items():
                    write(path, text)
        for n in range(1 + ROUNDS):
            for corrected in ((False, True) if n % 2 else (True, False)):
                switch(corrected)
                for off in (False, True):
                    sample, _ = one(corrected, ["--declaration", "false"] if off else [])
                    runs.append(dict(kind="corrected" if corrected else "as calibrated", declaration_off=off, warmup=n == 0, **sample))
                if n == 0:
                    facts[corrected] = c.parse_diagnostics(one(corrected, ["--extendedDiagnostics"])[1])
    finally:
        put_back()
    if c.differences(c.describe(ref)[2], expected):
        raise c.Stop("%s was not put back: delete .toolchain/calibration/%s*" % (ref["name"], ref["name"]))

    def cpu(kind, off):
        return c.statistics([r["user_cpu_ns"] + r["system_cpu_ns"] for r in runs if (r["kind"], r["declaration_off"], r["warmup"]) == (kind, off, False)])
    versions = [dict(kind=kind, errors=0 if corrected else len(expected["errors"]), **{k: facts[corrected][k] for k in ("lines", "types", "instantiations", "live_heap_bytes")},
                     cpu_ns=cpu(kind, False), cpu_ns_declaration_off=cpu(kind, True)) for corrected, kind in ((False, "as calibrated"), (True, "corrected"))]
    return {"name": ref["name"], "versions": versions, "runs": runs}


def main(args):
    if args not in ([], ["--allow-busy"]):
        sys.stderr.write(__doc__)
        return 2
    host, load = c.wait_until_quiet(bool(args))
    result = {"schema": "redline.known-errors/1", "host": host, "typescript": "7.1.2", "load_average_at_start": load, "allowed_busy": bool(args),
              "projects": [measure(ref) for ref in c.load("references.json")["references"]]}
    write(os.path.join(c.ROOT, "results", "known-errors.json"), c.to_json(result))
    for p in result["projects"]:
        old, new = p["versions"]
        print("\n| %s | %d errors | Corrected | Change |\n|---|---|---|---|" % (p["name"], old["errors"]))
        for label, key, form in (("Types", "types", "{:,.0f}".format), ("Type instantiations", "instantiations", "{:,.0f}".format), ("Compiler memory", "live_heap_bytes", lambda v: "{:,.0f} MiB".format(v / 2**20))):
            print("| %s | %s | %s | %+.1f%% |" % (label, form(old[key]), form(new[key]), 100 * (new[key] / old[key] - 1)))
        for label, key in (("CPU time", "cpu_ns"), ("CPU time, declaration check off", "cpu_ns_declaration_off")):
            show = lambda s: "%.2f s (%.2f–%.2f)" % (s["median"] / 1e9, s["min"] / 1e9, s["max"] / 1e9)
            print("| %s | %s | %s | %+.1f%% |" % (label, show(old[key]), show(new[key]), 100 * (new[key]["median"] / old[key]["median"] - 1)))
    print("\nWrote results/known-errors.json, with every raw run.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except c.Stop as e:
        sys.stderr.write("known_errors: %s\n" % e)
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(130)
