"""Tests for loaded_scripts.py. No network and nothing is timed; the pinned Node.js must be installed
(`make tools`). How it works within a calibration is tested in test_provenance.py."""
import base64
import collections
import copy
import hashlib
import itertools
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
import urllib.parse
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import calibrate as c

s = c.program("calibration/loaded_scripts.py")
TEST = "apps/web/src/a.test.ts"
SNAPSHOT = "apps/web/src/__snapshots__/a.test.ts.snap"
PNPM = "node_modules/.pnpm/"
# A file of element-web and the class it has to get.
FILES = {
    TEST: "test", "apps/web/src/a.ts": "own", "apps/web/src/latest/protest.ts": "own", "apps/web/res/icon.svg": "own", "packages/shared-components/src/x.ts": "own", "packages/shared-components/dist/x.js": "own",
    "packages/shared-utils/lib/x.js": "own", "packages/module-api/lib/x.js": "own", "apps/web/src/test/setup.ts": "test_support", "apps/web/__mocks__/empty.js": "test_support", "apps/web/src/i18n/__mocks__/index.ts": "test_support", SNAPSHOT: "test_support",
    PNPM + "vitest@5/node_modules/vitest/dist/a.js": "runner", PNPM + "m@5/node_modules/@vitest/mocker/a.js": "runner", PNPM + "vite@8/node_modules/vite/a.js": "runner",
    PNPM + "x@1/node_modules/vitest-canvas-mock/a.js": "package", PNPM + "x@1/node_modules/@fetch-mock/vitest/a.js": "package", PNPM + "vitest@5/node_modules/chai/a.js": "package", PNPM + "vite@8/node_modules/vite/node_modules/dep/a.js": "package",
    PNPM + "happy-dom@21/node_modules/happy-dom/a.js": "environment", PNPM + "happy-dom@21/node_modules/ws/a.js": "package", PNPM + "x@1/node_modules/dep/src/test/a.test.ts": "package", "apps/web/node_modules/dep/a.js": "package",
}
BUILT = {path for path in FILES if "/dist/x" in path or "/lib/x" in path}


def write(path, text=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def units(text):
    return len(utf16(text)) // 2


def utf16(text):
    return text.encode("utf-16-le", "surrogatepass")


def text_of(text, module=False):
    return s.Text(hashlib.sha256(utf16(text)).hexdigest(), module)


ANY = "x" * 9  # What stands for the text of a script that has a name.


class Small(unittest.TestCase):
    """A small element-web on the disk, and coverage made up for it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.home, self.coverage = os.path.join(self.tmp, "home"), os.path.join(self.tmp, "coverage")
        for path in FILES:
            write(os.path.join(self.home, path))
        self.texts, self.work = os.path.join(self.tmp, "texts"), os.path.join(self.tmp, "work")
        for path in (self.coverage, self.texts, self.work):
            os.mkdir(path)
        self.project = s.Project("element-web", self.home, [p for p in FILES if "node_modules" not in p.split("/") and p not in BUILT])

    def url(self, path):
        return "file://" + os.path.join(self.home, path)

    def scripts(self, *urls):
        """One evaluation for each URL, and for what notes the unnamed ones. (text,) is a script without a name."""
        size = lambda u: units(u[0]) if isinstance(u, tuple) else len(ANY)
        return [{"scriptId": str(n), "url": "" if isinstance(u, tuple) else u if ":" in u else self.url(u), "functions": [{"functionName": "", "ranges": [{"startOffset": 0, "endOffset": size(u), "count": 1}]}]}
                for n, u in enumerate(urls + ("file://" + s.PRELOAD,))]

    def note(self, scripts, texts=()):
        """What script-texts.cjs notes about them, and their texts by digest. TEXTS are those without a name."""
        said = {x["scriptId"]: dict(texts).get(x["scriptId"], ANY) for x in scripts}
        return {x["scriptId"]: (x["url"], text_of(said[x["scriptId"]])) for x in scripts if not x["url"].startswith("node:")}, {text_of(text): text for text in said.values()}

    def put(self, number, scripts, texts=()):
        with open(os.path.join(self.coverage, "coverage-1-1-%d.json" % number), "w") as f:
            json.dump({"result": scripts}, f)
        notes, known = self.note(scripts, texts)
        for about, text in known.items():
            with open(os.path.join(self.texts, about.sha256 + ".txt"), "wb") as f:
                f.write(utf16(text))
        write(os.path.join(self.texts, "scripts-1-%d.jsonl" % number), "".join(json.dumps([n, url, about.module, about.sha256]) + "\n" for n, (url, about) in notes.items()))

    def load(self, scripts, texts=(), notes=None):
        said, known = self.note(scripts, texts) if notes is None else (notes, dict(texts))
        return s.loaded(self.project, scripts, said, types.SimpleNamespace(lengths={about: units(text) for about, text in known.items()}, read=known.get))[1]

    def loaded(self, *urls):
        urls = (TEST,) + urls
        return self.load(self.scripts(*urls), {str(n): u[0] for n, u in enumerate(urls) if isinstance(u, tuple)})

    def times(self, found):
        return {name: x.times for name, x in found.items()}

    def refused(self, why, *urls):
        with self.assertRaisesRegex(c.Stop, why):
            self.loaded(*urls)


class Classes(Small):
    def test_the_first_class_that_fits(self):
        for path, kind in FILES.items():
            self.assertEqual(self.project.classify(path, TEST), kind, path)
        found = self.loaded(*[p for p in FILES if p != TEST], "node:fs", "node:internal/x")
        want = {name: sum(kind == name for kind in FILES.values()) for name in s.CLASSES}
        self.assertEqual({name: len(found[name]) for name in s.CLASSES}, dict(want, built_in=2))

    def test_what_fits_no_class_stops_the_count(self):
        write(os.path.join(self.home, "apps/web/src/made-up.ts"))
        write(os.path.join(self.home, "packages/playwright-common/lib/x.js"))
        write(os.path.join(self.tmp, "outside.js"))
        os.symlink("a.ts", os.path.join(self.home, "apps/web/src/link.ts"))
        os.symlink("src", os.path.join(self.home, "apps/web/linked"))
        for why, url in (("fits no class: apps/web/src/made-up.ts", "apps/web/src/made-up.ts"), ("fits no class", "packages/playwright-common/lib/x.js"), ("own place", "../outside.js"), ("outside the project", "file://" + self.tmp + "/outside.js"),
                         ("own place", "apps/web/src/missing.ts"), ("own place", "apps/web/src/link.ts"), ("own place", "apps/web/linked/a.ts"), ("own place", "apps/web/src"), ("own place", "apps/web/src/../src/a.ts"),
                         ("neither a file", "data:text/javascript,1"), ("neither a file", "evalmachine.<anonymous>:1"), ("neither a file", "https://example.invalid/a.js"), ("cannot be read", "apps/web/src/%FF.ts"),
                         ("unknown way", "apps/web/src/a.ts?v=1"), ("unknown way", "apps/web/src/a.ts%3Fraw")):
            with self.subTest(url=url):
                self.refused(why, url)

    def test_the_generated_project_has_no_runner_of_its_own(self):
        write(os.path.join(self.home, "node_modules/vitest/a.js"))
        write(os.path.join(self.home, "repo/dist/a.js"))
        project = s.Project("generated", self.home, ["repo/src/a.ts"])
        self.assertEqual([project.classify(p, "repo/test/a.test.ts") for p in ("node_modules/vitest/a.js", "repo/src/a.ts")], ["package", "own"])
        with self.assertRaisesRegex(c.Stop, "fits no class"):
            project.classify("repo/dist/a.js", "repo/test/a.test.ts")
        self.assertEqual(set(s.PROJECTS), {"element-web", "generated"})  # Never the held-out one.


class Evaluations(Small):
    def test_a_script_counts_once_and_each_evaluation_too(self):
        found = self.loaded("apps/web/src/a.ts", "apps/web/src/a.ts", "apps/web/res/icon.svg", "apps/web/res/icon.svg%3Freact")
        self.assertEqual(sorted(self.times(found["own"]).values()), [1, 1, 2])

    def test_the_same_text_evaluated_again_is_counted_at_its_top(self):
        scripts = self.scripts(TEST, "apps/web/src/a.ts", "apps/web/src/a.ts")
        scripts[1]["functions"][0]["ranges"][0]["count"] = 3
        self.assertEqual(list(self.times(self.load(scripts)["own"]).values()), [4])
        inner = {"functionName": "f", "ranges": [{"startOffset": 1, "endOffset": 5, "count": 7}]}
        scripts[1]["functions"].append(inner)
        self.assertEqual(list(self.times(self.load(scripts)["own"]).values()), [4])
        whole = scripts[1]["functions"][0]
        for functions in ([inner], [inner, whole], [dict(whole, functionName="f")], [dict(whole, ranges=[dict(whole["ranges"][0], count=0)])], [dict(whole, ranges=[dict(whole["ranges"][0], startOffset=1)])], [whole, dict(inner, ranges=[{"startOffset": 1, "endOffset": 10, "count": 1}])]):
            scripts[1]["functions"] = functions
            with self.subTest(functions=functions), self.assertRaisesRegex(c.Stop, "how often a script was evaluated"):
                self.load(scripts)

    def test_one_entry_listed_twice_is_not_two(self):
        scripts = self.scripts(TEST, "apps/web/src/a.ts")
        with self.assertRaisesRegex(c.Stop, "a script twice"):
            self.load(scripts + scripts[1:2])

    BROWSER = PNPM + "happy-dom@21/node_modules/happy-dom/a.js"

    def test_text_without_a_name(self):
        made = (s.made("", "return true;"),)
        self.assertEqual(made, ("(function anonymous(\n) {\nreturn true;\n})",))
        found = self.loaded(self.BROWSER, made, made)
        self.assertEqual((len(found["environment"]), sum(self.times(found["environment"]).values())), (2, 3))
        self.refused("without a name fits no class", made)  # No simulated browser that could have made it.
        # V8 counts UTF-16 units: 2 for the face. A carriage return stays one.
        text = "exports[`a`] = `\U0001f600\u00e9\r\n`;\n"
        write(os.path.join(self.home, SNAPSHOT), text)
        self.assertEqual(units(text), len(text) + 1)
        self.assertEqual(self.times(self.loaded((s.made("exports", text),))["test_support"]), {(SNAPSHOT, ""): 1})
        self.project.tracked.remove(SNAPSHOT)
        self.refused("without a name fits no class", (s.made("exports", text),))

    def test_other_text_of_the_same_length_is_not_taken_for_it(self):
        write(os.path.join(self.home, SNAPSHOT), "exports[`a`] = `1`;\n")
        known, others = s.made("", "return true;"), [s.made("", "return null;"), s.made("exports", "exports[`a`] = `2`;\n"), s.made("", "return true;").replace("anonymous", "anonymouz")]
        self.assertEqual(units(others[0]), units(known))
        for other in others:
            with self.subTest(other=other):
                self.refused("without a name fits no class", self.BROWSER, (other,))
                self.refused("without a name fits no class", self.BROWSER, (known,), (other,))  # Nor as one with it.

    def test_a_script_whose_text_is_not_known(self):
        """The note has to be about the same number, URL and length, in the same process or worker."""
        made = s.made("", "return true;")
        scripts = self.scripts(TEST, self.BROWSER, (made,), "apps/web/src/a.ts")
        notes, known = self.note(scripts, {"2": made})
        self.assertEqual(sum(self.times(self.load(scripts, known, notes)["environment"]).values()), 2)
        longer, other = ANY + "x", ANY.replace("x", "y")
        for number in ("0", "2", "3"):
            url, about = notes[number]
            for wrong in (None, (url + "x", about), ("", about) if url else (self.url(TEST), about), (url, text_of(longer))):
                changed = {n: x for n, x in dict(notes, **{number: wrong}).items() if x}
                with self.subTest(number=number, wrong=wrong), self.assertRaisesRegex(c.Stop, "the text of a script is not known"):
                    self.load(scripts, {**known, text_of(longer): longer}, changed)
        # One script, evaluated from two texts of the same length: what ran of one says nothing about the other.
        twice = self.scripts(TEST, "apps/web/src/a.ts", "apps/web/src/a.ts")
        notes, known = self.note(twice)
        notes["2"] = notes["2"][0], text_of(other)
        with self.assertRaisesRegex(c.Stop, "one script had two texts: apps/web/src/a.ts"):
            self.load(twice, {**known, text_of(other): other}, notes)

    def test_what_notes_the_texts_ran_once_and_is_not_counted(self):
        scripts = self.scripts(TEST)
        self.assertEqual({name: len(n) for name, n in self.load(scripts).items() if n}, {"test": 1})
        twice = copy.deepcopy(scripts)
        twice[1]["functions"][0]["ranges"][0]["count"] = 2
        for wrong in (scripts[:1], scripts + [dict(scripts[1], scriptId="7")], twice, [dict(scripts[0], url="node:fs")]):  # Also in a process without a test file.
            with self.assertRaisesRegex(c.Stop, "did not run once in every process"):
                self.load(wrong)

    def test_malformed_coverage(self):
        for scripts in (None, [], {}, [1], [{"url": self.url(TEST)}], [{"url": None, "scriptId": "1"}], self.scripts(TEST) + [{"url": "", "scriptId": "9", "functions": []}]):
            with self.subTest(scripts=scripts), self.assertRaises(c.Stop):
                s.loaded(self.project, scripts, {}, None)

    def test_only_whole_numbers_and_texts_are_evidence(self):
        def change(target, key, value):
            scripts = self.scripts(TEST, "apps/web/src/a.ts", "node:fs")
            function = {"functionName": "f", "ranges": [{"startOffset": 1, "endOffset": 5, "count": 0}]}
            for one in scripts:
                one["functions"].append(copy.deepcopy(function))
            {"script": scripts[1], "built in": scripts[2], "top": scripts[1]["functions"][0]["ranges"][0], "inner": scripts[1]["functions"][1]["ranges"][0], "function": scripts[1]["functions"][1]}[target][key] = value
            return scripts
        self.load(change("inner", "count", 3))
        cases = [(target, key, value) for target in ("top", "inner") for key in ("startOffset", "endOffset", "count") for value in (True, False, -1, 1.0, float("nan"), "1", None)]
        cases += [("inner", "startOffset", 6), ("function", "functionName", None), ("function", "ranges", []), ("function", "ranges", {}), ("script", "functions", []), ("script", "functions", {}), ("script", "scriptId", 1), ("script", "scriptId", True), ("script", "scriptId", "-1"), ("script", "url", None), ("built in", "functions", [])]
        for case in cases:
            with self.subTest(case=case), self.assertRaisesRegex(c.Stop, "malformed"):
                s.loaded(self.project, change(*case), {}, None)


class Processes(Small):
    OTHER = "apps/web/src/b.test.ts"

    def setUp(self):
        super().setUp()
        write(os.path.join(self.home, self.OTHER))
        self.project.tracked.add(self.OTHER)

    def read(self, *files):
        return s.read_coverage(self.project, self.coverage, self.texts, list(files or (self.OTHER, TEST)), self.work)

    def test_one_row_for_each_file_in_the_order_asked_for(self):
        self.put(1, self.scripts(TEST, "apps/web/src/a.ts"))
        self.put(2, self.scripts(self.OTHER))
        # The process that starts the workers. What it loads is not counted, and need not fit a class.
        self.put(0, self.scripts("node:fs", "apps/web/node_modules/.vite-temp/gone.mjs"))
        self.assertEqual([r["scripts"]["own"] for r in self.read()], [0, 1])

    def test_whatever_is_ambiguous_or_missing(self):
        cases = {
            "no coverage for " + self.OTHER: {0: ["node:fs"], 1: [TEST]}, "loaded several test files": {1: [TEST, self.OTHER]}, "two processes or workers ran": {1: [TEST], 2: [self.OTHER], 3: [TEST]},
            "2 processes or workers ran no test file, not 1": {1: [TEST], 2: [self.OTHER], 3: ["node:fs"], 4: ["node:fs"]}, "0 processes or workers ran no test file, not 1": {1: [TEST], 2: [self.OTHER]},
        }
        for why, files in cases.items():
            with self.subTest(why=why):
                for name in os.listdir(self.coverage):
                    os.remove(os.path.join(self.coverage, name))
                for number, urls in files.items():
                    self.put(number, self.scripts(*urls))
                with self.assertRaisesRegex(c.Stop, why):
                    self.read()

    def test_a_file_that_was_not_selected(self):
        self.put(1, self.scripts(TEST))
        self.put(2, self.scripts(self.OTHER))
        with self.assertRaisesRegex(c.Stop, "not selected: " + self.OTHER):
            self.read(TEST)

    def test_files_that_are_not_whole_coverage(self):
        self.put(0, self.scripts("node:fs"))
        self.put(1, self.scripts(TEST))
        for name, text, why in (("coverage-1-1-2.json", '{"result": [', "cannot be read"), ("coverage-1-1-2.json", "[]", "cannot be read"), ("coverage-1-1-2.json.tmp", "{}", "something else"), ("notes", "", "something else")):
            with self.subTest(name=name, text=text):
                write(os.path.join(self.coverage, name), text)
                write(os.path.join(self.texts, "scripts-1-2.jsonl"))
                with self.assertRaisesRegex(c.Stop, why):
                    self.read(TEST)
                os.remove(os.path.join(self.coverage, name))
        self.read(TEST)
        with self.assertRaisesRegex(c.Stop, "no coverage"):
            s.read_coverage(self.project, os.path.join(self.tmp, "nowhere"), self.texts, [TEST], self.work)

    def test_texts_belong_to_their_own_process_and_worker(self):
        made, notes = s.made("", "return true;"), os.path.join(self.texts, "scripts-1-1.jsonl")
        self.put(0, self.scripts("node:fs"))
        self.put(1, self.scripts(TEST, Evaluations.BROWSER, (made,)), {"2": made})
        self.assertEqual(self.read(TEST)[0]["evaluations"]["environment"], 2)
        with open(notes) as f:
            lines = f.read()
        [first, *_] = lines.splitlines(True)
        number, url, module, digest = json.loads(first)
        cases = [(lines + first, "have one number"), (lines[:-3], "cannot be read"), ("", "not known"), (lines.replace(first, ""), "not known"), (lines.replace(digest, "0" * 64), "not the one that was compiled")]
        cases += [(lines + json.dumps(wrong) + "\n", "cannot be read") for wrong in ({}, [], ["9", url, module, None], [9, url, module, digest], ["9", None, module, digest], ["9", url, 0, digest], ["9", url, module, digest[1:]], ["9", url, module, "../" + digest], ["9", url, module, digest, 1])]
        for wrong, why in cases:
            with self.subTest(wrong=wrong[-200:]):
                write(notes, wrong)
                with self.assertRaisesRegex(c.Stop, why):
                    self.read(TEST)
        os.remove(notes)
        write(os.path.join(self.texts, "scripts-1-7.jsonl"), lines)
        with self.assertRaisesRegex(c.Stop, "cannot be read"):
            self.read(TEST)

    def test_a_text_that_is_not_what_was_compiled(self):
        self.put(0, self.scripts("node:fs"))
        self.put(1, self.scripts(TEST))
        path = os.path.join(self.texts, text_of(ANY).sha256 + ".txt")
        self.assertEqual(self.read(TEST)[0]["loaded_units"]["test"], 9)
        for data in (utf16(ANY.replace("x", "y")), utf16(ANY)[:-1], b"", None):
            os.remove(path)
            if data is not None:
                with open(path, "wb") as f:
                    f.write(data)
            else:
                write(path + "x")
            with self.subTest(data=data), self.assertRaisesRegex(c.Stop, "not the one that was compiled"):
                self.read(TEST)
            write(path)

    def test_one_script_counts_once_with_all_that_ran_of_it(self):
        """The size once, what any evaluation ran, and each function once."""
        own = "apps/web/src/a.ts"
        scripts = self.scripts(TEST, own, own, "apps/web/src/latest/protest.ts")
        part = lambda name, *ranges: {"functionName": name, "ranges": [dict(zip(("startOffset", "endOffset", "count"), r)) for r in ranges]}
        scripts[1]["functions"] += [part("f", (0, 4, 1), (2, 3, 0)), part("", (5, 8, 0))]
        scripts[2]["functions"] += [part("f", (0, 4, 1), (1, 2, 0)), part("", (5, 8, 2))]
        scripts[3]["functions"] += [part("f", (0, 4, 0))]
        self.put(0, self.scripts("node:fs"))
        self.put(1, scripts)
        [row] = self.read(TEST)
        self.assertEqual([row[k]["own"] for k in s.MEASURES], [2, 3, 18, 9 + 5, 2])
        self.assertEqual([row[k]["test"] for k in s.MEASURES], [1, 1, 9, 9, 0])
        self.assertEqual([set(row[k]) for k in s.MEASURES], [set(s.CLASSES)] + [set(s.COMPARED)] * 4)
        scripts[2]["functions"][1]["ranges"][1]["endOffset"] = 5
        self.put(1, scripts)
        with self.assertRaisesRegex(c.Stop, "contradict each other in " + own):
            self.read(TEST)


NOTE = "\n//# vitestCache="


def noted(id_, before="a;"):
    """How Vitest keeps the module ID_, and how a worker compiles it."""
    note = NOTE + base64.b64encode(json.dumps([{"file": "2", "id": "1"}, id_, "x"]).encode()).decode()
    return before + note + "\n//# sourceMappingURL=data:x", "'use strict';async (__vite_ssr_import__,require)=>{{" + before + note + "\n}}"


class Together(Small):
    """What several test files of element-web share, and Vitest's one transformation for all of them."""
    OTHER, OWN, PACKAGE, MADE = "apps/web/src/b.test.ts", "apps/web/src/a.ts", PNPM + "x@1/node_modules/dep/a.js", s.made("", "return true;")
    VITE = PNPM + "vite@8/node_modules/vite/dist/node/chunks/node.js"
    PROGRAM = "\U0001f600;" + s.DEFINITION + " }\nfunction loadAndTransformAll() {}"

    def setUp(self):
        super().setUp()
        self.kept = os.path.join(self.home, s.TRANSFORMED)
        write(os.path.join(self.home, self.VITE))
        for path in (self.OTHER, self.PACKAGE):
            write(os.path.join(self.home, path))
        self.project.tracked.add(self.OTHER)
        self.keep(s.h.REPORTER, *map(self.at, (TEST, self.OTHER, self.OWN)))
        # An image is one script, and the component that Vite makes of it another. The first evaluation of one
        # in the second file is followed by another.
        self.both = {1: [TEST, self.OWN, self.PACKAGE, "apps/web/res/icon.svg", Evaluations.BROWSER, (self.MADE,)], 2: [self.OTHER, self.OWN, self.PACKAGE, self.PACKAGE, "apps/web/res/icon.svg%3Freact", Evaluations.BROWSER, (self.MADE,)]}

    def at(self, path):
        return os.path.join(self.home, path)

    def keep(self, *ids):
        for id_ in ids:
            write(os.path.join(self.kept, hashlib.sha1((id_ + str(len(os.listdir(self.kept)) if os.path.isdir(self.kept) else 0)).encode()).hexdigest()), noted(id_)[0])

    def starter(self, calls=4, program=None, name=s.TRANSFORMS, url=None):
        """The process that starts the workers."""
        program = program or self.PROGRAM
        scripts = self.scripts("node:fs", url or self.VITE)
        start, size = units(program[:program.index("async")]) if "async" in program else 1, units(program)
        scripts[1]["functions"] = functions(("", (0, size, 1)), (name, (start, size - 5, calls)), ("loadAndTransformAll", (size - 4, size, 9)))
        return scripts, {"1": program}

    def run_both(self, starter=None, files=None):
        self.put(0, *(starter or self.starter()))
        for n, urls in (files or self.both).items():
            scripts, texts = self.scripts(*urls), {}
            for x, u in zip(scripts, urls):
                text = u[0] if isinstance(u, tuple) else noted(self.at(u))[1] if u in (TEST, self.OTHER, self.OWN) else ANY
                texts[x["scriptId"]], x["functions"][0]["ranges"][0]["endOffset"] = text, units(text)
            self.put(n, scripts, texts)
        together = s.Together(self.project)
        rows = s.read_coverage(self.project, self.coverage, self.texts, [TEST, self.OTHER], self.work, together)
        return rows, together

    def test_the_same_script_in_two_files_is_one(self):
        rows, together = self.run_both()
        self.assertEqual(together.histogram(), {"own": [[1, 2], [2, 1]], "package": [[2, 1]], "environment": [[2, 2]], "test": [[1, 2]], "test_support": [], "runner": []})
        self.assertEqual([r["evaluations"]["package"] for r in rows], [1, 2])  # Again in one process, and still one script.
        self.assertEqual(together.transformations([TEST, self.OTHER], self.kept), {"by": "vitest", "count": 3, "scripts": 3, "loads": 4, "by_file": None})
        self.assertEqual({name: sum(n * x for n, x in times) for name, times in together.histogram().items()}, {name: sum(r["scripts"][name] for r in rows) for name in s.COMPARED})

    def test_a_module_that_two_environments_need_is_transformed_twice(self):
        self.keep(self.at(self.OWN))
        _, together = self.run_both(self.starter(5))
        self.assertEqual(together.transformations([TEST, self.OTHER], self.kept), {"by": "vitest", "count": 4, "scripts": 3, "loads": 4, "by_file": None})

    def test_how_often_vite_transformed_has_to_be_certain(self):
        """The function is known by its file, its name and its whole first line, and what Vitest kept agrees."""
        elsewhere = PNPM + "x@1/node_modules/dep/node_modules/vitest/node_modules/vite/dist/node/chunks/node.js"
        write(self.at(elsewhere.replace("/vite/", "/vites/")))
        twice, notes = self.starter()
        twice[1]["functions"][2]["functionName"] = s.TRANSFORMS
        without = [x for x in self.starter()[0] if "vite" not in x["url"]]
        for starter in (self.starter(program=self.PROGRAM.replace("resolved) {", "resolved) { ").replace("mod,", "mod2,")), self.starter(name="transformRequest"), self.starter(url=elsewhere.replace("/vite/", "/vites/")), (twice, notes), (without, {})):
            with self.subTest(starter=starter), self.assertRaisesRegex(c.Stop, "how often Vite transformed a module is not clear"):
                self.run_both(starter)
        for calls in (0, 3, 5):
            with self.subTest(calls=calls), self.assertRaisesRegex(c.Stop, "Vite transformed %d modules, and Vitest kept 4" % calls):
                self.run_both(self.starter(calls))[1].transformations([TEST, self.OTHER], self.kept)

    def test_what_vitest_kept_has_to_be_of_this_run(self):
        _, together = self.run_both()
        good = lambda: together.transformations([TEST, self.OTHER], self.kept)
        for name in ("CACHEDIR.TAG", "_metadata.json", "_manifest-unit-49e94425.json"):
            write(os.path.join(self.kept, name))
        self.assertEqual(good()["count"], 3)
        path = os.path.join(self.kept, sorted(x for x in os.listdir(self.kept) if s.KEPT.fullmatch(x) and "a.ts" in noted_id(os.path.join(self.kept, x)) )[0])
        with open(path) as f:
            text = f.read()
        elsewhere, unread = noted("/somewhere/a.ts")[0], "cannot be read"
        kept = lambda said, before="a;" + NOTE: before + base64.b64encode(said.encode()).decode()
        own = json.dumps(self.at(self.OWN))
        os.symlink("src", self.at("apps/web/linked"))
        for wrong, why in ((None, "Vitest kept 3"), ("a;", unread), (noted(self.home + "/../elsewhere/a.ts")[0], unread), (noted(self.at("apps/web/src/../src/a.ts"))[0], unread), (noted(self.at("apps/web/linked/a.ts"))[0], unread), (noted("apps/web/src/a.ts")[0], unread), (noted(self.home + "/\0")[0], unread),
                           (kept('[{"id": "1"}, %s]' % own, before=""), unread), (kept('[{"id": "-1"}, %s]' % own), unread), (kept('[{"id": 1}, %s]' % own), unread), (kept('[{"id": "0"}, %s]' % own), unread), (kept('[{"id": "1"}, 5]'), unread), (kept('[{"id": "1"}, null]'), unread), (kept('[{}]'), unread), (kept("[]"), unread), (kept("null"), unread), (kept("[" * 100000), unread), (kept('{"0": {"id": "1"}, "1": %s}' % own), unread), ("a;" + NOTE + "/w==", unread), ("a;" + NOTE + "\u00e9", unread), ("a;" + NOTE + "W3", unread), ("a;" + NOTE + "%%%%", unread), (elsewhere, unread), (noted(self.home + "x/a.ts")[0], unread), ("a;" + NOTE + base64.b64encode(b'{"id": "1"}').decode(), unread), ("a;" + NOTE + base64.b64encode(b'[{"id": "7"}]').decode(), unread),
                           (noted(self.at("apps/web/src/other.ts"))[0], "not transformed in this run"), (noted(s.h.REPORTER)[0], "reporter once")):
            os.remove(path)
            if wrong is not None:
                write(path, wrong)
            with self.subTest(wrong=wrong), self.assertRaisesRegex(c.Stop, why):
                good()
            write(path, text)
        write(os.path.join(self.kept, "more"))
        with self.assertRaisesRegex(c.Stop, unread):
            good()
        with self.assertRaisesRegex(c.Stop, "reporter once"):
            together.transformations([TEST, self.OTHER], self.at("nowhere"))

    def test_only_real_files_in_the_copy_are_opened(self):
        """What is there is not yet compared with what was verified: a link leads anywhere, and a pipe has no end."""
        _, together = self.run_both()
        good, outside = lambda: together.transformations([TEST, self.OTHER], self.kept), os.path.join(self.tmp, "outside")
        path = os.path.join(self.kept, sorted(os.listdir(self.kept))[0])
        opened, real = [], open

        def watching(file, *more, **others):
            opened.append(file)
            return real(file, *more, **others)

        def refused(what):
            opened.clear()
            with self.subTest(what=what), mock.patch("builtins.open", watching), self.assertRaisesRegex(c.Stop, "what Vitest kept of a module cannot be read"):
                good()
            self.assertEqual([x for x in opened if str(x).startswith((self.kept, outside))], [])
        self.assertEqual(good()["count"], 3)
        os.rename(path, outside)  # What it leads to is just what belongs there.
        for name in (path, os.path.join(self.kept, "_metadata.json")):
            for what, make in {"link": lambda: os.symlink(outside, name), "dangling": lambda: os.symlink("nowhere", name), "pipe": lambda: os.mkfifo(name), "directory": lambda: os.mkdir(name)}.items():
                make()
                refused((os.path.basename(name), what))
                os.rmdir(name) if what == "directory" else os.remove(name)
        os.rename(outside, path)
        self.assertEqual(good()["count"], 3)
        for at in (self.kept, os.path.dirname(self.kept)):
            os.rename(at, outside)
            os.symlink(outside, at)
            refused("a link in place of " + os.path.basename(at))
            os.remove(at)
            os.mkfifo(at) if at == self.kept else os.symlink("nowhere", at)
            if at == self.kept:
                refused("a pipe")
            else:
                with self.assertRaisesRegex(c.Stop, "reporter once"):
                    good()
            os.remove(at)
            os.rename(outside, at)
        self.assertEqual(good()["count"], 3)

    def test_a_text_that_only_half_looks_transformed(self):
        whole = noted(self.at(self.OWN))[1]
        self.assertTrue(s.Together(self.project).is_transformed((self.OWN, ""), whole, types.SimpleNamespace(read=str)))
        for text in (whole.replace(NOTE, "\n//# other="), whole + "\n", whole.replace("'use strict';", ""), noted(self.at(self.OWN))[0].partition("\n//# sourceMap")[0] + "\n}}"):
            with self.subTest(text=text), self.assertRaisesRegex(c.Stop, "not clear whether a script was transformed: " + self.OWN):
                s.Together(self.project).is_transformed((self.OWN, ""), text, types.SimpleNamespace(read=str))
        self.assertFalse(s.Together(self.project).is_transformed((self.PACKAGE, ""), "a;", types.SimpleNamespace(read=str)))

    def test_types_are_removed_in_no_worker_of_vitest(self):
        def scripts(*counts, url=s.TYPES):
            return [dict(self.scripts("node:fs")[0], url=url, functions=functions(("", (0, 9, 1)), *[(name, (n + 1, n + 2, count)) for n, (name, count) in enumerate(zip(s.REMOVES, counts))]))]
        vitest, node = s.Together(self.project), s.Together(s.Project("generated", self.home, []))
        nothing = {name: {} for name in s.CLASSES}
        for removed in (scripts(0, 0, 0), scripts(url="node:fs")):
            vitest.see(TEST, removed, {}, nothing, None)
            with self.assertRaisesRegex(c.Stop, "generated: it is not known how often"):
                node.see(TEST, removed, {}, nothing, None)
        with self.assertRaisesRegex(c.Stop, "Node.js removed types as well"):
            vitest.see(TEST, scripts(1, 1, 1), {}, nothing, None)
        node.see(TEST, scripts(3, 3, 3), {}, nothing, None)
        self.assertEqual(node.removed, {TEST: 3})
        for unclear in (scripts(3, 3, 2), scripts(3, 2, 3), scripts(3, 3), scripts(), scripts(3, 3, 3) * 2):
            with self.subTest(unclear=unclear), self.assertRaisesRegex(c.Stop, "how often Node.js removed types is not clear"):
                node.see(TEST, unclear, {}, nothing, None)


def noted_id(path):
    with open(path) as f:
        return base64.b64decode(f.read().partition(NOTE)[2].partition("\n")[0]).decode()


def functions(*said):
    """[(name, (start, end, count), blocks...)] as V8 gives them."""
    return [{"functionName": name, "ranges": [dict(zip(("startOffset", "endOffset", "count"), r)) for r in ranges]} for name, *ranges in said]


def slowly(said):
    """The definition, one character at a time: a character ran if one of the innermost ranges that hold it did.
    A range is inside another if it is a part of it, or if both are the same and its function is smaller."""
    ranges = [(r["startOffset"], r["endOffset"], f["ranges"][0]["startOffset"] - f["ranges"][0]["endOffset"], n, r["count"] > 0) for n, f in enumerate(said) for r in f["ranges"]]
    inside = lambda a, b: a != b and b[0] <= a[0] and a[1] <= b[1] and (a[:2] != b[:2] or a[2:4] > b[2:4])
    out = set()
    for at in range(ranges[0][1]):
        here = [r for r in ranges if r[0] <= at < r[1]]
        if any(r[4] and not any(inside(other, r) for other in here) for r in here):
            out.add(at)
    return out


class WhatRan(unittest.TestCase):
    STATIC, MEMBERS = "<static_initializer>", "<instance_members_initializer>"

    def check(self, said, want, called):
        said = functions(*said)
        self.assertEqual(s.ran(said), (want, set(called)))
        self.assertEqual({n for a, b in want for n in range(a, b)}, slowly(said))

    def test_the_innermost_range_decides(self):
        top = ("", (0, 100, 1))
        self.check([top], [(0, 100)], [])
        self.check([("", (0, 0, 1))], [], [])
        self.check([top, ("f", (10, 50, 0))], [(0, 10), (50, 100)], [])
        # After a branch not taken the function goes on, and in that branch may be another that was.
        self.check([top, ("f", (10, 50, 1), (20, 40, 0), (25, 30, 1))], [(0, 20), (25, 30), (40, 100)], [(10, 50)])
        self.check([top, ("f", (10, 50, 1), (20, 30, 0), (35, 40, 0))], [(0, 20), (30, 35), (40, 100)], [(10, 50)])
        # A function in dead code can run, because it is there before the code around it.
        self.check([top, ("f", (10, 50, 1), (20, 50, 0)), ("g", (30, 40, 3))], [(0, 20), (30, 40), (50, 100)], [(10, 50), (30, 40)])
        self.check([top, ("", (10, 50, 0)), ("", (20, 30, 1))], [(0, 10), (20, 30), (50, 100)], [(20, 30)])
        # Two next to each other, and one that begins with the block around it.
        self.check([top, ("", (10, 20, 0)), ("", (20, 30, 0))], [(0, 10), (30, 100)], [])
        self.check([("", (0, 100, 1), (60, 100, 0)), ("f", (60, 70, 1))], [(0, 70)], [(60, 70)])

    def test_a_function_in_the_place_of_what_is_around_it(self):
        self.check([("", (0, 14, 1)), ("f", (0, 14, 0))], [], [])  # The whole text is one function.
        self.check([("", (0, 14, 1)), ("f", (0, 14, 2))], [(0, 14)], [(0, 14)])
        # `a && (() => 1)`: the right side as a block and the function are the same characters.
        self.check([("", (0, 20, 1), (5, 12, 1)), ("", (5, 12, 0))], [(0, 5), (12, 20)], [])

    def test_the_two_functions_that_set_up_a_class_may_overlap(self):
        for static, members, want in ((1, 1, [(0, 100)]), (1, 0, [(0, 50), (70, 100)]), (0, 1, [(0, 10), (30, 100)]), (0, 0, [(0, 10), (70, 100)])):
            said = [("", (0, 100, 1)), (self.STATIC, (10, 50, static)), (self.MEMBERS, (30, 70, members))]
            self.check(said, want, [(10, 50)] * static + [(30, 70)] * members)
            self.check([said[0], (self.MEMBERS, (10, 50, static)), (self.STATIC, (30, 70, members))], want, [(10, 50)] * static + [(30, 70)] * members)
        # With a method in what both hold, a block, and another such class inside.
        self.check([("", (0, 100, 1)), (self.STATIC, (10, 50, 1), (44, 46, 0)), (self.MEMBERS, (30, 90, 0)), ("m", (35, 40, 0)), ("n", (60, 65, 1))], [(0, 35), (40, 44), (46, 50), (60, 65), (90, 100)], [(10, 50), (60, 65)])
        self.check([("", (0, 100, 1)), (self.STATIC, (10, 60, 0)), (self.MEMBERS, (20, 90, 1)), (self.STATIC, (62, 80, 0)), (self.MEMBERS, (70, 85, 0))], [(0, 10), (20, 62), (85, 100)], [(20, 90)])
        self.check([("", (0, 100, 1)), (self.STATIC, (10, 60, 1)), (self.MEMBERS, (20, 90, 1)), (self.STATIC, (30, 40, 0)), (self.MEMBERS, (35, 45, 0))], [(0, 30), (45, 100)], [(10, 60), (20, 90)])

        # A block that begins where the first one ends, and fills the rest of the second.
        self.check([("", (0, 100, 1)), (self.STATIC, (10, 50, 0)), (self.MEMBERS, (30, 70, 1), (50, 70, 0))], [(0, 10), (30, 50), (70, 100)], [(30, 70)])

    def test_what_does_not_fit_together_has_no_answer(self):
        top = ("", (0, 100, 1))
        for said in ([top, ("f", (10, 50, 1)), ("g", (30, 70, 1))], [top, (self.STATIC, (10, 50, 1)), ("g", (30, 70, 1))], [top, (self.STATIC, (10, 50, 1)), (self.STATIC, (30, 70, 1))], [top, ("f", (10, 50, 1), (30, 60, 1))], [top, ("f", (10, 50, 1), (5, 20, 1))],
                     [top, ("f", (10, 50, 1), (20, 40, 1), (30, 45, 1))], [top, ("f", (10, 50, 1), (20, 40, 1), (20, 40, 0))], [top, ("f", (10, 50, 1), (10, 50, 0))], [top, ("f", (10, 50, 1)), ("g", (10, 50, 1))], [top, ("f", (10, 50, 1)), ("f", (10, 50, 1))],
                     [top, ("f", (10, 50, 0), (20, 30, 1))], [("", (0, 100, 1), (20, 60, 0)), ("f", (50, 70, 1))],
                     # Three that set up classes, each over the next: one class has two at most.
                     [top, (self.STATIC, (10, 50, 0)), (self.MEMBERS, (30, 70, 0)), (self.STATIC, (40, 80, 1))], [top, (self.STATIC, (10, 50, 0)), (self.MEMBERS, (30, 70, 0)), (self.STATIC, (60, 80, 1))], [top, (self.MEMBERS, (10, 50, 1)), (self.STATIC, (30, 70, 1)), (self.MEMBERS, (40, 60, 1))],
                     [top, (self.STATIC, (10, 60, 1)), (self.MEMBERS, (20, 90, 1)), (self.STATIC, (30, 40, 0)), (self.MEMBERS, (35, 65, 0))], [top, (self.STATIC, (10, 50, 1)), (self.MEMBERS, (30, 70, 1)), ("f", (45, 55, 1))],
                     [top, (self.STATIC, (10, 50, 1)), (self.MEMBERS, (30, 70, 0)), ("f", (50, 90, 1))],
                     # A function without any text.
                     [("", (0, 5, 1)), ("fake", (1, 1, 1))], [top, ("f", (100, 100, 0))], [top, ("f", (0, 0, 1))], [("", (0, 0, 1)), ("f", (0, 0, 1))]):
            with self.subTest(said=said):
                self.assertIsNone(s.ran(functions(*said)))

    def test_classes_beside_and_inside_each_other(self):
        top = ("", (0, 100, 1))
        self.check([top, (self.STATIC, (10, 30, 1)), (self.MEMBERS, (20, 40, 0)), (self.STATIC, (40, 60, 0)), (self.MEMBERS, (50, 70, 1))], [(0, 30), (50, 100)], [(10, 30), (50, 70)])  # One ends where the next begins: not an overlap.
        self.check([top, (self.STATIC, (10, 80, 1)), (self.STATIC, (20, 40, 0)), (self.MEMBERS, (30, 50, 0)), (self.MEMBERS, (60, 90, 0))], [(0, 20), (50, 80), (90, 100)], [(10, 80)])
        self.check([top, (self.MEMBERS, (10, 80, 0)), (self.STATIC, (20, 40, 1))], [(0, 10), (20, 40), (80, 100)], [(20, 40)])  # One inside the other.

    def test_any_ranges_have_the_defined_answer_or_none(self):
        """Without any order in them, so most have none."""
        chance, answers = random.Random(2), 0
        for _ in range(20000):
            said = [("", (0, 12, 1))]
            for _ in range(chance.randint(1, 5)):
                a, b = sorted((chance.randint(0, 12), chance.randint(0, 12)))
                did = chance.randint(0, 1)
                said.append((chance.choice((self.STATIC, self.MEMBERS, "f")), (a, b, did)) + ((tuple(sorted((chance.randint(a, b), chance.randint(a, b)))) + (0,),) if chance.random() < 0.3 else ()))
            said = functions(*sorted(said[1:], key=lambda f: (f[1][0], -f[1][1])))
            said = functions(("", (0, 12, 1))) + said
            answer = s.ran(said)
            if answer is not None:
                answers += len(said) > 3
                self.assertEqual({n for a, b in answer[0] for n in range(a, b)}, slowly(said), said)
                self.assertTrue(all(b > a for a, b in answer[1]))
        self.assertGreater(answers, 500)

    def test_against_the_definition_for_many_made_up_scripts(self):
        chance = random.Random(1)

        def fill(start, end, depth, out, blocks):
            """Functions and blocks in START to END, each inside of what is around it."""
            at = start
            while depth and end - at > 3:
                a = chance.randint(at, end - 2)
                b = chance.randint(a + 1, end)
                at = b
                if (a, b) == (start, end):
                    continue
                if blocks is not None and chance.random() < 0.5:
                    blocks.append((a, b, chance.randint(0, 1)))
                    fill(a, b, depth - 1, out, blocks)
                else:
                    out.append(("f%d" % a, [(a, b, chance.randint(0, 1))]))
                    mine = out[-1][1]
                    fill(a, b, depth - 1, out, mine if mine[0][2] else None)
        for _ in range(300):
            out = [("", [(0, 60, 1)])]
            fill(0, 60, 4, out, out[0][1])
            said = functions(*[(name,) + tuple(ranges) for name, ranges in out])
            if len({f["ranges"][0]["startOffset"] * 100 + f["ranges"][0]["endOffset"] for f in said[1:]}) < len(said) - 1 or any(len({(r["startOffset"], r["endOffset"]) for r in f["ranges"]}) < len(f["ranges"]) for f in said):
                continue
            parts, called = s.ran(said)
            self.assertEqual({n for a, b in parts for n in range(a, b)}, slowly(said), said)
            self.assertEqual(len(called), sum(f["ranges"][0]["count"] > 0 for f in said[1:]))
            self.assertTrue(all(a < b for a, b in parts) and all(x[1] < y[0] for x, y in zip(parts, parts[1:])))


class SourceMaps(unittest.TestCase):
    """What is left out of a text. V8 in the pinned Node.js decides what is a comment."""
    MAP = "//# sourceMappingURL=a.js.map"

    def texts(self, *said):
        """{text: what is left out of it}, for (text, whether it is a module)."""
        with tempfile.TemporaryDirectory() as tmp:
            for text, module in said:
                with open(os.path.join(tmp, text_of(text).sha256 + ".txt"), "wb") as f:
                    f.write(utf16(text))
            wanted = {text_of(text, module) for text, module in said}
            found = s.Texts(types.SimpleNamespace(name="x"), tmp, wanted, os.path.realpath(tmp))
            whole = lambda text: utf16(text)
            out = {}
            for text, module in said:
                about = text_of(text, module)
                cut = [whole(text)[2 * a:2 * b].decode("utf-16-le", "surrogatepass") for a, b in found.left_out[about]]
                self.assertEqual(found.size(about), units(text) - sum(map(units, cut)))
                out[text] = cut
            return out

    def test_only_a_source_map_comment_at_the_end(self):
        MAP, data = self.MAP, "//# sourceMappingURL=data:application/json;charset=utf-8;base64," + "QUJD" * 50
        block, wrapped = "/*# sourceMappingURL=a.css.map */", "'use strict';async (__vite_ssr_exports__,require)=>{{%s\n}}"
        url, cache = "//# sourceURL=file:///somewhere/a.ts", "//# vitestCache=W3siZmlsZSI6IjEifV0="
        cases = {
            "a;\n" + MAP: [MAP], "a;\n" + MAP + "\n": [MAP], "a;\r\n" + MAP + "\r\n": [MAP], "a;\n" + MAP + " \t \n\n  ": [MAP + " \t "], "a;\u2028" + MAP + "\u2029": [MAP], "a; " + MAP: [MAP], MAP: [MAP],
            "a;\n" + data: [data], "a;\n" + block: [block], "a;\n" + block + "\r\n": [block], "a;\n//@ sourceMappingURL=a.map": ["//@ sourceMappingURL=a.map"], "a;\n//#sourceMappingURL=": ["//#sourceMappingURL="], "a;\n/*#\n sourceMappingURL=a.map\n*/": ["/*#\n sourceMappingURL=a.map\n*/"],
            # What is not one stays, before it and after it.
            "a;\n" + url: [], "a;\n" + MAP + "\n\n" + url: [MAP], "a;\n" + cache: [], "a;\n" + MAP + "\n// more\n/* and more */": [MAP], "a;\n" + MAP + "\n" + block: [MAP, block], "a;\n// first\n" + MAP: [MAP], "/* a *//*# sourceMappingURL=a.map */": ["/*# sourceMappingURL=a.map */"],
            # Characters of two units, one unit, and half of a pair.
            "'\U0001f600\u00e9';\n" + MAP: [MAP], "a;\n//# sourceMappingURL=\U0001f600.map\n": ["//# sourceMappingURL=\U0001f600.map"], "'\ud83d';\n" + MAP: [MAP],
            # How Vitest puts a module into a function.
            wrapped % ("a;\n" + MAP): [MAP], wrapped % ("a;\n" + data + "\n" + cache): [data], wrapped % ("a;\n" + cache): [], wrapped % MAP: [MAP], wrapped % ("a;\n" + MAP) + "\n": [], wrapped.replace("async", "async function") % MAP: [], "{{\n" + MAP + "\n}}": [],
            # Not at the end.
            MAP + "\na;": [], "a;\n" + MAP + "\nb;\n": [], block + " a": [], MAP + "\na;\n" + block: [block],
            # Not a comment, whatever it looks like.
            "`\n" + MAP + "`": [], "`\n" + MAP + "\n`": [], "'" + MAP + "'": [], '"' + MAP + '"': [], "'/*# sourceMappingURL=a */'": [], "x = /\\/*# sourceMappingURL=a*/": [], "`${1}" + MAP + "`": [], "x = `/*# sourceMappingURL=a*/`": [], "'\\\n" + MAP + "'": [],
            # In another comment, or another comment.
            "a; // see " + MAP: [], "/*\n//# sourceMappingURL=a*/": [], "a\n//*# sourceMappingURL=a*/": [], "//*# sourceMappingURL=a*/": [], "a;\n/" + MAP: [], "a;\n//## sourceMappingURL=a": [], "a;\n// # sourceMappingURL=a": [], "a;\n//# sourceMappingURL=a b": [], "a;\n//# sourcemappingurl=a": [], "a;\n//# sourceMappingURLs=a": [],
            "x = /re//*# sourceMappingURL=a */": ["/*# sourceMappingURL=a */"],
            # Directly after a token that ends with a slash, and lookalikes in which that slash begins a comment.
            "a;/*license*/" + MAP: [MAP], "a;/*license*/" + data + "\n": [data], "x = /ok/" + MAP: [MAP], "x = /ok/" + MAP + "\r\n": [MAP], "x = /[/]\\//" + MAP: [MAP], "x = /ok/" + block: [block], "a;/**/" + block + MAP: [block, MAP], "a;/*/*/" + MAP: [MAP], "a;" + block + MAP: [block, MAP],
            wrapped % ("a;/*license*/" + MAP): [MAP], wrapped % ("x = /ok/" + MAP): [MAP], wrapped % ("a;\n/" + MAP): [], wrapped % ("a\n/" + block): [],
            "x = 1\n/" + MAP: [], "x = 1\n/" + block: [], "/" + MAP: [], "//" + MAP: [], "a;\n//" + block: [], "a;\n///" + MAP: [], "x = /ok//" + MAP: [], "x = /ok/ /" + MAP: [], "x = /ok//" + block: [], "a;/*b*//" + MAP: [], "a;/*b*//" + block: [], "a;/" + MAP + "/g": [], "a;/" + MAP + "\n/* b */": [],
            "x = `/" + MAP + "`": [], "x = '/" + MAP + "'": [], "x = '*/" + MAP + "'": [], "x = /[/*]\\/" + "\\/# sourceMappingURL=a/": [], "/* b /" + MAP + "*/": [], "a;/*b*/ // /" + MAP: [], "x = 1 /" + block + " 2": [], "": [], "\n": [],
        }
        cases = {text.replace("a;", "var a;"): want for text, want in cases.items()}
        self.assertEqual({text: want for text, want in self.texts(*[(text, False) for text in cases]).items() if want != cases[text]}, {})
        # Those that Node.js could load as a module, among them one with what only a module may have.
        modules = {text: want for text, want in cases.items() if "'use strict'" not in text}
        modules.update({"export const a = await 1;\n" + MAP: [MAP], "import a from 'a';\nexport default `\n" + MAP + "`": []})
        self.assertEqual({text: want for text, want in self.texts(*[(text, True) for text in modules]).items() if want != modules[text]}, {})
        self.assertEqual(self.texts(("exports.a = 1; return;\n" + MAP, False)), {"exports.a = 1; return;\n" + MAP: [MAP]})

    def test_a_text_that_v8_does_not_compile_again(self):
        with self.assertRaisesRegex(c.Stop, "cannot be compiled again"):
            self.texts(("export {};\n" + self.MAP, False))

    def test_an_answer_that_makes_no_sense(self):
        text = "a;\n" + self.MAP
        for answer in ("", "{}", "[]", "[[], []]", "[null]", "[[[3]]]", "[[[3, 3]]]", "[[[4, 3]]]", "[[[0, 2]]]", "[[[3, 99]]]", "[[[3, 32], [3, 32]]]", "[[[3.0, 32]]]", "[[[true, 32]]]", "[[[-29, 32]]]"):
            def start(args, *_, **__):
                write(args[-1], answer)
                return 0, ""
            with self.subTest(answer=answer), mock.patch.object(s.h, "start", start), self.assertRaisesRegex(c.Stop, "cannot be found|makes no sense"):
                self.texts((text, False))
        with mock.patch.object(s.h, "start", lambda *_, **__: (1, "why")), self.assertRaisesRegex(c.Stop, "cannot be found:\nwhy"):
            self.texts((text, False))

    def test_only_whole_comments_are_believed(self):
        """Whatever the helper says is held against the text."""
        def checked(text, *spans):
            texts, about = object.__new__(s.Texts), text_of(text)
            texts.project, texts.lengths, texts.data = types.SimpleNamespace(name="x"), {about: units(text)}, lambda _: utf16(text)
            return texts.checked(about, [list(x) for x in spans])
        MAP, block, wrapped = self.MAP, "/*# sourceMappingURL=a.map */", "'use strict';async (a,b)=>{{%s\n}}"

        def at(text, part, start=0):
            n = units(text[:text.index(part, start)])
            return n, n + units(part)
        good = [("a;\n" + MAP, [MAP]), ("a;\n" + MAP + "\r\n\r\n", [MAP]), ("'\U0001f600';\n" + MAP + "\u2028//# sourceURL=\U0001f600\n", [MAP]), ("a;" + block + "\ufeff\n" + MAP, [block, MAP]), (wrapped % ("a;\n" + MAP + "\n//# vitestCache=x"), [MAP]), ("'\ud83d';" + block, [block])]
        for text, parts in good:
            spans = [at(text, part) for part in parts]
            with self.subTest(text=text):
                self.assertEqual(checked(text, *spans), spans)
            for n, (a, b) in enumerate(spans):
                # Every other beginning or end: only a part of it, or something besides.
                others = [(x, y) for x in range(max(0, a - 4), b) for y in (b, a + 24) if (x, y) != (a, b) and x < y] + [(a, y) for y in range(a + 1, units(text) + 2) if y != b]
                for other in others:
                    with self.subTest(text=text, other=other), self.assertRaisesRegex(c.Stop, "makes no sense"):
                        checked(text, *(spans[:n] + [other] + spans[n + 1:]))
        a, b = at("a;" + block + MAP, block), at("a;" + block + MAP, MAP)
        for spans in ((b, a), (a,), (a, a), (a, b, b), ((a[0], b[1]),)):  # Another order, one left out, one twice, both as one.
            with self.subTest(spans=spans), self.assertRaisesRegex(c.Stop, "makes no sense"):
                checked("a;" + block + MAP, *spans)
        for text in ("a;\n" + MAP + "\nb;", "a;" + block + "b;", "a;\n" + MAP + "\n}}", wrapped % ("a;\n" + MAP + "\n}}"), "a;\n" + MAP + "\n/* open", "a;\n" + MAP + "\n\x1c", "a;\n" + MAP + " b"):
            with self.subTest(text=text), self.assertRaisesRegex(c.Stop, "makes no sense"):
                checked(text, at(text, block if block in text else MAP))

    def test_what_ran_of_a_comment_does_not_count(self):
        about, texts = text_of("x"), object.__new__(s.Texts)
        texts.lengths, texts.left_out = {about: 100}, {about: [(50, 60), (70, 80)]}
        for parts, want in ((None, 80), ([(0, 100)], 80), ([], 0), ([(0, 50)], 50), ([(0, 55)], 50), ([(55, 75)], 10), ([(50, 60)], 0), ([(52, 58)], 0), ([(40, 52), (58, 90)], 10 + 10 + 10), ([(80, 100)], 20)):
            self.assertEqual(texts.size(about, parts), want, parts)


class Place(unittest.TestCase):
    def test_its_length_is_always_the_same_and_it_goes_again(self):
        places = set()
        for _ in range(3):
            with self.assertRaisesRegex(ValueError, "stop"), s.short_place() as place:
                s.require_short(place)
                places.add(place)
                self.assertEqual((len(place), os.path.realpath(place), os.stat(place).st_mode & 0o777, "file://" + urllib.parse.quote(place)), (32, place, 0o700, "file://" + place))
                write(os.path.join(place, "a/b"))
                raise ValueError("stop")
            self.assertFalse(os.path.lexists(place))
        self.assertEqual(len(places), 3)

    def test_where_it_cannot_have_that_length(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            for name in ("a" * 40, "\u00e9"):
                os.mkdir(os.path.join(tmp, name))
                with mock.patch.object(s, "SHARED", os.path.join(tmp, name)), mock.patch.object(s, "ROOT_UNITS", len(tmp) + 30), self.assertRaisesRegex(c.Stop, "too long or has other characters"):
                    s.short_place()
                self.assertEqual(os.listdir(os.path.join(tmp, name)), [])
            os.symlink(tmp, os.path.join(tmp, "link"))
            for length, wrong in ((len(tmp) + 1, tmp), (len(tmp) + 1, tmp + "/"), (len(tmp) + 5, os.path.join(tmp, "link")), (len(tmp) + 2, os.path.join(tmp, "\u00e9"))):
                with mock.patch.object(s, "ROOT_UNITS", length), self.assertRaisesRegex(c.Stop, "not the intended one"):
                    s.require_short(wrong)

    def test_what_node_js_and_the_tools_would_find_above_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            place = os.path.join(os.path.realpath(tmp), "a", "b")
            os.makedirs(os.path.join(place, "node_modules"))  # In it, and not above it.
            write(os.path.join(tmp, "a", "notes.json"))
            s.require_alone(place)
            for name in ("node_modules", "package.json", ".npmrc", ".env.local", "tsconfig.base.json", "vite.config.mts", "postcss.config.cjs", ".postcssrc", ".browserslistrc", "babel.config.json", "vitest.workspace.ts", ".git"):
                for at in (tmp, os.path.join(tmp, "a")):
                    write(os.path.join(at, name))
                    with self.subTest(name=name), self.assertRaisesRegex(c.Stop, "could change what the tests load"):
                        s.require_alone(place)
                    os.remove(os.path.join(at, name))
            s.require_alone(place)

    def test_other_letter_case_is_no_way_around_it(self):
        """Where the file system does not tell them apart, Node.js finds these as well."""
        with tempfile.TemporaryDirectory() as tmp:
            place = os.path.join(os.path.realpath(tmp), "place")
            os.mkdir(place)
            for name in ("NODE_MODULES", "Node_Modules", "Package.JSON", "TSConfig.json", ".NPMRC", "Vite.Config.TS", ".Git", ".ENV"):
                os.mkdir(os.path.join(tmp, name))
                with self.subTest(name=name), self.assertRaisesRegex(c.Stop, "has %s, which could change" % name):
                    s.require_alone(place)
                if os.path.exists(os.path.join(tmp, name.swapcase())):  # Such a file system, as on most Macs.
                    self.assertTrue(os.path.exists(os.path.join(tmp, name.lower())))
                os.rmdir(os.path.join(tmp, name))
            s.require_alone(place)


class Selections(unittest.TestCase):
    def test_a_sample_goes_by_the_hash_of_the_path(self):
        paths = ["test/%d.test.ts" % n for n in range(70)]
        chosen = s.sample("x", paths[::-1])
        self.assertEqual((len(chosen), chosen), (60, s.sample("x", paths)))
        with self.assertRaisesRegex(c.Stop, "only 59"):
            s.sample("x", paths[:59])

    def test_the_workloads_own_files(self):
        far = "test/z/far.test.ts"
        files = {s.EDITED: "", s.EDITED_TEST: "", "src/near.ts": 'import {\n  a,\n} from "./shared/album/imported-album.ts";\n', "src/type.ts": 'import type { A } from "./shared/album/imported-album.ts";\n', "src/index.ts": 'export * from "./near.ts";\n',
                 "test/z/near.test.ts": 'import { near } from "../../src/near.ts";\n', far: 'import { x } from "../../src/index.ts";\n', "test/a.test.ts": 'import { t } from "../src/type.ts";\n', s.ENTRY_TEST: 'import "../src/near.ts";\n'}
        files.update({"test/b%02d.test.ts" % n: "" for n in range(70)})
        # What prepares the tests is no test, even if it loads the module.
        files.update({"test/setup/page.ts": 'import { near } from "../../src/near.ts";\n', "test/setup/a.ts": ""})
        want = [s.EDITED_TEST, "test/z/near.test.ts", far, "test/a.test.ts"] + ["test/b%02d.test.ts" % n for n in range(56)]
        with mock.patch.dict(s.v.SELECTIONS, {60: (0, 0, s.h.paths_sha256(want))}):
            self.assertEqual(s.related(files), want)
        with self.assertRaisesRegex(c.Stop, "not the recorded ones"):
            s.related(files)

    def test_the_recorded_files_are_those_that_the_workload_runs(self):
        recorded = c.load("expected", "scripts.json")["selections"][2]
        self.assertEqual(s.h.paths_sha256([f["path"] for f in recorded["files"]]), s.v.SELECTIONS[60][2])
        self.assertEqual((recorded["commit"], recorded["paths_sha256"], recorded["passed"]), (s.v.COMMIT, s.v.SELECTIONS[60][2], s.v.SELECTIONS[60][0]))

    def test_a_published_run_ran_the_files_of_the_project_that_it_had(self):
        with open(os.path.join(c.ROOT, "validation", "results", "2026-12-26-mac-m4-mix-1", "attempt-05.json")) as f:
            related = json.load(f)["tests"]["related"]
        self.assertEqual((related["cases"], s.h.paths_sha256(related["paths"])), (s.v.LIGHT.selections[60][0], s.v.LIGHT.selections[60][2]))


def pair(selections, without=lambda f: f):
    """The same with a run without a case, whose rows are what WITHOUT makes of each, and what files share: the
    first files load the first scripts of a class."""
    for x in selections:
        vitest = x["project"] == "element-web"

        def together(files):
            times = {name: collections.Counter(n for f in files for n in range(f["scripts"][name] if name != "test" else 0)) for name in s.COMPARED}
            loaded_by = dict({name: sorted([n, scripts] for n, scripts in collections.Counter(found.values()).items()) for name, found in times.items()}, test=[[1, 60]])
            loads = sum(f["scripts"]["test"] for f in files)
            return {"loaded_by": loaded_by, "transformations": {"by": "vitest" if vitest else "node", "count": loads, "scripts": 60, "loads": loads, "by_file": None if vitest else [1] * 60}}
        bare = [dict({k: v for k, v in without(copy.deepcopy(f)).items() if k not in ("passed", "not_run", "outcomes_sha256")}, cases_run=0, cases_found=f["passed"] + f["not_run"] if vitest else None) for f in x["files"]]
        x.update(together(x["files"]), no_case=dict(together(bare), observed_only=list(x["observed_only"]), files=bare))
    return selections


def filled(selections):
    """What is recorded, with some number for all that is not."""
    for x in selections:
        for run in [x, x["no_case"]] if "no_case" in x else [x]:
            for f in run["files"]:
                f["scripts"]["built_in"] = 1
                for k in run["observed_only"]:
                    f[k] = dict(f["evaluations"])
    return selections


class Pairs(unittest.TestCase):
    """What the cases add, and what files share. No limit is about either."""

    def paired(self):
        def without(f):
            if f["scripts"]["own"] > 1:  # Not in the third selection.
                f["scripts"]["own"] -= 1
                f["evaluations"]["own"] -= 1
                f["executed_units"]["package"] += 7  # A runner that does more for a case that it skips.
            return f
        return pair(Limits().selections(), without)

    def test_the_cases_are_the_run_with_them_minus_the_one_without(self):
        [first, *_] = s.part_c(self.paired())["selections"]
        more = first["added_by_cases"]
        self.assertEqual([f["path"] for f in more["files"]], [f["path"] for f in first["files"]])
        for f in more["files"]:
            self.assertEqual((f["scripts"]["own"], f["evaluations"]["own"], f["executed_units"]["package"], f["loaded_units"]["own"]), (1, 1, -7, 0))
        self.assertEqual(more["percentiles"]["executed_units"][s.TOGETHER], dict.fromkeys(("p10", "p25", "p50", "p75", "p90"), -7))
        self.assertEqual(first["no_case"]["percentiles"]["scripts"]["own"]["p50"], first["percentiles"]["scripts"]["own"]["p50"] - 1)
        # The percentile of the differences, which is not the difference of the percentiles.
        found = self.paired()
        for n, f in enumerate(found[0]["files"]):
            f["loaded_units"]["own"], found[0]["no_case"]["files"][n]["loaded_units"]["own"] = 1000 + n, 1000 + (n * 7) % 60
        want = sorted(n - (n * 7) % 60 for n in range(60))
        got = s.part_c(found)["selections"][0]["added_by_cases"]["percentiles"]["loaded_units"]["own"]
        self.assertEqual(got, {"p%d" % p: want[p * 59 // 100] for p in s.PERCENTILES})
        self.assertLess(got["p10"], 0)

    def test_what_files_share_at_its_edges(self):
        x = self.paired()[0]
        x["loaded_by"].update(own=[[1, 4], [2, 3], [29, 5], [30, 7], [59, 1], [60, 2]], package=[[30, 1], [60, 10]], environment=[[1, 2], [29, 1]])
        about = s.shared(x)
        loads = 4 + 6 + 29 * 5 + 210 + 59 + 120
        evaluations = lambda *names: sum(f["evaluations"][name] for f in x["files"] for name in names)
        self.assertEqual(about["own"], {"scripts": 22, "by_every_file": 2, "by_half": 10, "by_one_file": 4, "loads": loads, "evaluations": evaluations("own")})
        self.assertEqual(about[s.TOGETHER], {"scripts": 14, "by_every_file": 10, "by_half": 11, "by_one_file": 2, "loads": 661, "evaluations": evaluations("package", "environment")})
        self.assertEqual(about["runner"], dict.fromkeys(about["own"], 0))
        self.assertNotIn("built_in", about)

    def test_no_limit_and_no_older_figure_changes(self):
        alone, both = s.part_c(Limits().selections()), s.part_c(self.paired())
        self.assertEqual({k: x for k, x in both.items() if k != "selections"}, {k: x for k, x in alone.items() if k != "selections"})
        for a, b in zip(alone["selections"], both["selections"]):
            self.assertEqual(a, {k: b[k] for k in a})
        old, new = s.markdown(alone), s.markdown(both)
        self.assertTrue(new.startswith(old))
        self.assertIn("**Only to show where the counts come from: no limit applies to anything from here on.**", new[len(old):])
        self.assertIn("| Packages, with the simulated browser | -7 / -7 / -7 / -7 / -7 |", new)
        self.assertIn("| Own modules | +1 / +1 / +1 / +1 / +1 | +1 / +1 / +1 / +1 / +1 | 0 / 0 / 0 / 0 / 0 |", new)
        self.assertEqual(s.raw(both["selections"]), self.paired())
        self.assertEqual(s.raw(alone["selections"]), Limits().selections())

    def test_a_result_that_contradicts_itself(self):
        commits, part = {"element-web": "a" * 40, "generated": "a" * 40}, None

        def problem(change):
            found = self.paired()
            for x in found:
                x["files"] = [dict(f, path="test/%s.test.ts" % n) for f, n in zip(x["files"], sorted(range(60), key=lambda n: hashlib.sha256(b"test/%d.test.ts" % n).hexdigest()))]
                for f, bare in zip(x["files"], x["no_case"]["files"]):
                    bare["path"] = f["path"]
                x["paths_sha256"] = s.h.paths_sha256([f["path"] for f in x["files"]])
            change(found)
            return s.problem(s.part_c(found), commits, "0" * 64)
        self.assertIsNone(problem(lambda x: None))
        bare = lambda x, n=0: x[n]["no_case"]
        cases = {
            "other test files ran": [lambda x: bare(x)["files"].reverse(), lambda x: bare(x)["files"].pop(), lambda x: bare(x).update(observed_only=[])],
            "a case ran, or other cases": [lambda x: bare(x)["files"][3].update(cases_run=1), lambda x: bare(x)["files"][3].update(cases_found=2), lambda x: bare(x)["files"][3].update(cases_found=None), lambda x: bare(x, 1)["files"][3].update(cases_found=1), lambda x: bare(x, 1)["files"][3].update(cases_found=0)],
            "without a case contradict each other": [lambda x: bare(x)["files"][3]["scripts"].update(test=0), lambda x: bare(x)["files"][3]["executed_units"].update(own=10 ** 9)],
            "share do not add up": [lambda x: x[0]["loaded_by"]["own"].append([60, 1]), lambda x: x[1]["loaded_by"]["own"].insert(0, [0, 1]), lambda x: bare(x, 2)["loaded_by"]["test"].clear(), lambda x: x[0]["loaded_by"].update(test=[[1, 30], [1, 30]]), lambda x: x[0]["loaded_by"].update(test=[[61, 1]]), lambda x: x[0]["loaded_by"].update(environment=[[1, 60]] + [[2, 0]])],
            "no test files can share": [lambda x: x[0]["loaded_by"].update(environment=[[20, 3]], runner=[]) or [f["scripts"].update(environment=15 * (n < 4)) or f["evaluations"].update(environment=15 * (n < 4)) or f["loaded_units"].update(environment=9 * (n < 4)) or f["executed_units"].update(environment=0) or f["functions_run"].update(environment=0) for n, f in enumerate(x[0]["files"])]],
            "loaded by another one": [lambda x: x[0]["loaded_by"].update(test=[[60, 1]]), lambda x: bare(x)["loaded_by"].update(test=[[60, 1]]), lambda x: x[1]["loaded_by"].update(test=[[1, 58], [2, 1]])],
            "transformations contradict": [lambda x: x[0]["transformations"].update(by="node"), lambda x: x[0]["transformations"].update(by_file=[1] * 60), lambda x: x[1]["transformations"].update(by_file=None), lambda x: x[0]["transformations"].update(scripts=0), lambda x: x[0]["transformations"].update(count=59), lambda x: x[0]["transformations"].update(loads=59)],
            "transformations of the test files": [lambda x: x[1]["transformations"]["by_file"].pop(), lambda x: x[1]["transformations"].update(count=61), lambda x: x[1]["transformations"].update(by_file=[0, 2] + [1] * 58), lambda x: x[1]["transformations"].update(loads=61)],
            "more was transformed and loaded": [lambda x: x[0]["transformations"].update(loads=10 ** 9)],
            "allowed value|expected fields|not a list": [lambda x: bare(x)["files"][3].update(cases_run=False), lambda x: bare(x)["files"][3].update(passed=0), lambda x: bare(x)["files"][3]["scripts"].update(own=-1), lambda x: x[0].update(more=1), lambda x: x[0]["loaded_by"].update(built_in=[]), lambda x: x[0]["loaded_by"].update(test=[[1, 60.0]]), lambda x: x[0]["transformations"].update(by="other"), lambda x: bare(x)["files"][3].pop("functions_run") and None or bare(x)["files"][3].update(functions_run=[])],
        }
        for why, changes in cases.items():
            for n, change in enumerate(changes):
                with self.subTest(why=why, n=n):
                    try:
                        self.assertRegex(problem(change) or "nothing", why)
                    except (AttributeError, KeyError, TypeError, IndexError):  # `calibration_problem` says this about it.
                        self.assertIn(why, ("allowed value|expected fields|not a list", "other test files ran"))


class Recorded(unittest.TestCase):
    """What is recorded, changed so that it cannot be true. A result says itself which record it goes by, so all
    of this has to be found without comparing it with one."""

    def problem(self, n, run, change):
        found = filled(c.load("expected", "scripts.json")["selections"])
        commits = {x["project"]: x["commit"] for x in found}
        change(found[n]["no_case"] if run else found[n])
        return s.problem(s.part_c(found), commits, "0" * 64)

    def test_impossible_reports(self):
        about = lambda **more: lambda x: x["transformations"].update(more)

        def moved(n):
            """All but one transformation of file N to the other of the first two. They add up as before."""
            def change(x):
                by_file = x["transformations"]["by_file"]
                by_file[1 - n], by_file[n] = by_file[0] + by_file[1] - 1, 1
            return change

        def spread(x):
            # As many loads as before, but fewer scripts in all than the largest file loads.
            every, rest = divmod(sum(n * scripts for n, scripts in x["loaded_by"]["own"]), 60)
            self.assertLess(every + 1, max(f["scripts"]["own"] for f in x["files"]))
            x["loaded_by"]["own"] = [[rest, 1], [60, every]]

        def one_more_script(x):
            x["transformations"]["scripts"] += 1

        def one_more_load(x):
            loads = x["transformations"]["loads"] + 1
            x["transformations"].update(loads=loads, count=loads, by_file=[loads - 59] + [1] * 59)
        often, share, more, each = "loaded so often", "no test files can share", "than was loaded", "cannot have loaded so many"
        cases = [(0, lambda x: x["loaded_by"].update(test=[[60, 1]]), "loaded by another one"), (0, about(scripts=1), often), (0, about(scripts=673), often), (0, about(scripts=3800, count=3800), often), (0, about(loads=1291), often), (0, about(loads=173413), more), (0, about(scripts=5000, count=5000), more),
                 (1, moved(0), each), (1, moved(1), each), (1, about(scripts=1), often), (1, one_more_script, more), (1, spread, share), (2, about(scripts=1), often), (2, one_more_script, more), (2, one_more_load, more)]
        for run in (False, True):
            for n in range(3):
                self.assertIsNone(self.problem(n, run, lambda x: None))
            for i, (n, change, why) in enumerate(cases):
                with self.subTest(run=run, case=i):
                    self.assertRegex(self.problem(n, run, change) or "nothing", why)

    def test_any_number_of_scripts_is_checked_without_listing_them(self):
        many = 10 ** 12

        def bounded(*args):
            self.assertLessEqual(len(range(*args)), 10 ** 4)
            return range(*args)

        def add(x):
            x["loaded_by"]["package"][-1][1] += many  # Those that every file loads.
            for f in x["files"]:
                f["scripts"]["package"] += many
                f["evaluations"]["package"] += many

        def add_and(**about):
            return lambda x: add(x) or x["transformations"].update(about)
        with mock.patch.object(s, "range", bounded, create=True):
            for run in (False, True):
                for n in range(3):
                    with self.subTest(run=run, n=n):
                        self.assertIsNone(self.problem(n, run, add))
                with self.subTest(run=run):
                    self.assertIsNone(self.problem(0, run, add_and(scripts=many, count=many, loads=60 * many)))
                    self.assertRegex(self.problem(0, run, add_and(scripts=many, count=many, loads=60 * many + 1)) or "nothing", "loaded so often")
                    self.assertRegex(self.problem(0, run, add_and(scripts=2 * many, count=2 * many, loads=60 * many)) or "nothing", "than was loaded")

    def test_the_bounds_are_those_of_the_scripts_one_by_one(self):
        for times in itertools.product(range(4), repeat=3):
            pairs = [(n, scripts) for n, scripts in zip((1, 2, 5), times)]
            each = [n for n, scripts in pairs for _ in range(scripts)]
            for k in range(len(each) + 1):
                self.assertEqual((s.loads_of(k, pairs), s.loads_of(k, pairs[::-1])), (sum(each[:k]), sum(each[len(each) - k:])))

    def test_an_older_record_has_no_run_without_a_case(self):
        old = c.load("expected", "scripts.json")["selections"]
        for x in old:
            for k in ("no_case", "loaded_by", "transformations"):
                del x[k]
        part = s.part_c(filled(old))
        self.assertIsNone(s.problem(part, {x["project"]: x["commit"] for x in old}, "0" * 64, with_pairs=False))

    def test_types_can_be_removed_more_often_than_scripts_are_loaded(self):
        for run in (False, True):
            for n in (1, 2):
                with self.subTest(run=run, n=n):
                    self.assertIsNone(self.problem(n, run, lambda x: x["transformations"].update(count=5 * x["transformations"]["count"], by_file=[5 * k for k in x["transformations"]["by_file"]])))

    def test_sharing_is_possible_just_when_some_files_could_do_it(self):
        """Against trying out every way in which four files can load up to three scripts."""
        def rows(each):
            return {"files": [{"scripts": dict(dict.fromkeys(s.COMPARED, 0), test=1, own=n)} for n in each], "transformations": {"by": "vitest", "count": 4, "scripts": 4, "loads": 4, "by_file": None}}
        subsets = [[f for f in range(4) if bits >> f & 1] for bits in range(1, 16)]
        possible = set()
        for size in range(4):
            for chosen in itertools.combinations_with_replacement(subsets, size):
                possible.add((tuple(sum(f in x for x in chosen) for f in range(4)), tuple(sorted(map(len, chosen)))))
        with mock.patch.object(s, "SAMPLE", 4):
            for each in itertools.product(range(4), repeat=4):
                for size in range(4):
                    for times in itertools.combinations_with_replacement(range(1, 5), size):
                        run = dict(rows(each), loaded_by=dict({name: [] for name in s.COMPARED}, test=[[1, 4]], own=sorted([n, k] for n, k in collections.Counter(times).items())))
                        self.assertEqual(s.together_problem(run, "vitest") is None, (each, times) in possible, (each, times))


class Limits(unittest.TestCase):
    def selections(self, own=(100, 100), package=(100, 100), light=0, sized=True):
        """Three selections. `own` and `package` are the median and the 90th percentile of the second, against 100."""
        def files(own, package, light):
            # Rank 29 is the median and rank 53 the 90th percentile. A light file has 0 or 99 own modules.
            row = lambda n: {"own": 99 if n < light else own[n >= 40], "package": package[n >= 40] - 1, "environment": 1, "test": 1, "test_support": 0, "runner": 0, "built_in": 1}
            size = lambda n, times: {k: x * times for k, x in row(n).items() if k != "built_in"}
            return [dict({"path": "test/%d.test.ts" % n, "passed": 1, "not_run": 0, "outcomes_sha256": "c" * 64, "scripts": row(n), "evaluations": size(n, 1)}, **({"loaded_units": size(n, 10), "executed_units": size(n, 5), "functions_run": size(n, 2)} if sized else {})) for n in range(60)]
        about = lambda project, chosen, *more: {"project": project, "chosen": chosen, "commit": "a" * 40, "eligible": 60, "test_files": 60, "paths_sha256": "b" * 64, "passed": 60, "not_run": 0, **({"observed_only": list(s.PROJECTS[project]["observed_only"])} if sized else {}), "files": files(*more)}
        return [about("element-web", "sha256", (200, 200), (100, 100), 0), about("generated", "sha256", own, package, light), about("generated", "workload", (1, 1), (1, 1), 0)]

    def verdicts(self, **more):
        return {row["measure"]: row["verdict"] for row in s.part_c(self.selections(**more))["limits"]}

    def test_each_known_line_at_its_edge(self):
        for measure, name, at, edge in (("Own modules, median", "own", 0, 200), ("Own modules, 90th percentile", "own", 1, 200), ("Package scripts, median", "package", 0, 100), ("Package scripts, 90th percentile", "package", 1, 100)):
            low = -(-2 * edge // 3)  # The first whole number that is not below two thirds.
            for value, want in ((low - 1, "would fail"), (low, "would pass"), (edge * 3 // 2, "would pass"), (edge * 3 // 2 + 1, "would fail")):
                with self.subTest(measure=measure, value=value):
                    values = {"own": [200, 200], "package": [100, 100]}
                    values[name] = [min(value, edge), value] if at else [value, edge]
                    self.assertEqual(self.verdicts(**values)[measure], want)
        same = {"own": (200, 200), "package": (100, 100)}
        self.assertEqual([self.verdicts(light=n, **same)["Share of light tests"] for n in (0, 6, 7)], ["would pass", "would pass", "would fail"])

    def test_the_two_lines_about_size_at_their_edges(self):
        """element-web's medians are 2,000 and 1,000 units. Packages and environment are added up for each file."""
        for measure, name, edge in (("Loaded size of own modules, median", "own", 2000), ("Loaded size of package scripts, median", "package", 1000)):
            for value, want in ((-(-2 * edge // 3) - 1, "would fail"), (-(-2 * edge // 3), "would pass"), (edge * 3 // 2, "would pass"), (edge * 3 // 2 + 1, "would fail")):
                found = self.selections(own=(200, 200))
                for n, f in enumerate(found[1]["files"]):
                    f["loaded_units"][name] = (0 if n < 29 else value if n == 29 else 9999) if name == "own" else 0
                    if name == "package":
                        # Neither class alone has this median, and the medians of the two do not add up to it.
                        f["loaded_units"].update(package=0 if n < 29 else n % 2 * value, environment=0 if n < 29 else (n + 1) % 2 * value)
                part = s.part_c(found)
                row = next(row for row in part["limits"] if row["measure"] == measure)
                with self.subTest(measure=measure, value=value):
                    self.assertEqual((row["value"], row["primary"], row["verdict"]), (value, edge, want))

    def test_exactly_ten_points_apart_is_within_them(self):
        limit = next(passes for measure, _, _, passes, _ in s.LINES if measure == "Share of light tests")
        for few in range(55):
            for a, b in ((few, few + 6), (few + 6, few)):
                self.assertTrue(limit(a, b), (a, b))
            self.assertFalse(few + 7 <= 60 and (limit(few, few + 7) or limit(few + 7, few)), few)
        # Among them those that differ by more in floating point.
        self.assertGreater(100 * 20 / 60 - 100 * 14 / 60, 10)
        light = [dict(x, files=[dict(f, scripts=dict(f["scripts"], own=0 if n < few else 200)) for n, f in enumerate(x["files"])]) for x, few in zip(self.selections(), (20, 14, 0))]
        row = next(row for row in s.part_c(light)["limits"] if row["measure"] == "Share of light tests")
        self.assertEqual(row, {"measure": "Share of light tests", "value": 14, "primary": 20, "of": 60, "limit": "10 points", "verdict": "would pass"})

    def test_what_is_not_measured_is_said_and_never_passes(self):
        missing = ["CPU time of 5 test files", "CPU time of 15 test files", "CPU time of 60 test files"]
        part = s.part_c(self.selections(own=(200, 200)))
        self.assertEqual([row["measure"] for row in part["limits"]], [measure for measure, *_ in s.LINES])
        self.assertEqual(len(s.LINES), 10)
        self.assertEqual({row["measure"]: row["verdict"] for row in part["limits"] if row["verdict"] != "would pass"}, dict.fromkeys(missing, "missing evidence"))
        self.assertTrue(all(row["value"] is None and row["primary"] is None for row in part["limits"] if row["measure"] in missing))
        self.assertEqual((part["enforced"], part["verdict"]), (False, "missing evidence"))
        self.assertEqual(s.part_c(self.selections())["verdict"], "would fail")
        # A result from before the sizes says so about them.
        old = s.part_c(self.selections(own=(200, 200), sized=False))
        self.assertEqual([row["measure"] for row in old["limits"] if row["verdict"] == "missing evidence"], ["Loaded size of own modules, median", "Loaded size of package scripts, median"] + missing)
        self.assertEqual((old["verdict"], "root_units" in old, part["root_units"]), ("missing evidence", False, 32))
        self.assertNotIn("Loaded size, in", s.markdown(old))
        self.assertEqual(s.unmet(dict(part, enforced=True)), missing)

    def test_both_modes(self):
        part = s.part_c(self.selections())
        self.assertIs(s.ENFORCED, False)
        self.assertEqual(s.unmet(part), [])
        enforced = dict(part, enforced=True)
        self.assertIn("Own modules, median", s.unmet(enforced))
        # A line that only says that it passes does not: it needs numbers that are within the limit.
        said = dict(enforced, limits=[dict(row, verdict="would pass") for row in part["limits"]], verdict="would pass")
        self.assertEqual(s.unmet(said), [row["measure"] for row in part["limits"] if row["verdict"] != "would pass"])
        every = dict(said, limits=[dict(row, value=30, primary=30) for row in said["limits"]])
        self.assertEqual(s.unmet(every), [])
        for key in ("value", "primary"):
            for nothing in (None, True, "30", float("nan"), float("inf"), 0):
                self.assertEqual(len(s.unmet(dict(every, limits=[dict(row, **{key: nothing}) for row in every["limits"]]))), 10, (key, nothing))
        self.assertEqual(len(s.unmet(dict(every, limits=every["limits"] * 2))), 10)
        for odd in (0, None, 1):  # Only a real False turns it off.
            self.assertEqual(len(s.unmet(dict(part, limits=[], enforced=odd))), 10)
        for n, (measure, *_) in enumerate(s.LINES):  # Missing altogether, or without evidence.
            self.assertEqual(s.unmet(dict(every, limits=every["limits"][:n] + every["limits"][n + 1:])), [measure])
            self.assertEqual(s.unmet(dict(every, limits=every["limits"][:n] + [dict(every["limits"][n], verdict="missing evidence")] + every["limits"][n + 1:])), [measure])
        self.assertEqual(len(s.unmet(dict(enforced, limits=[]))), 10)
        self.assertEqual([s.together(x) for x in ([], ["would pass"], ["would pass", "missing evidence"], ["missing evidence", "would fail"])], ["missing evidence", "would pass", "missing evidence", "would fail"])

    def test_the_present_project_meets_two_lines_and_would_fail_five(self):
        counted = filled(c.load("expected", "scripts.json")["selections"])
        part = s.part_c(counted)
        self.assertEqual({row["measure"]: (row["value"], row["primary"]) for row in part["limits"][:4]},
                         {"Own modules, median": (1297, 748), "Own modules, 90th percentile": (1298, 767), "Package scripts, median": (138, 2563), "Package scripts, 90th percentile": (138, 2586)})
        self.assertEqual([row["verdict"] for row in part["limits"]], ["would fail"] * 4 + ["would pass", "would fail", "would pass"] + ["missing evidence"] * 3)
        self.assertEqual((part["enforced"], part["verdict"], s.unmet(part)), (False, "would fail", []))
        self.assertEqual({row["measure"]: (row["value"], row["primary"]) for row in part["limits"][4:6]}, {"Loaded size of own modules, median": (8824134, 6309040), "Loaded size of package scripts, median": (78869, 12164306)})
        shown = s.markdown(part)
        self.assertEqual(shown.count("**Observed only for element-web:** repeated runs of the same files differed"), 6)
        self.assertIn("Together: **would fail**.", shown)
        self.assertIn("| Share of light tests | 14 of 60 (23%) | 10 of 60 (17%) | 10 points | would pass |", shown)
        self.assertIn("| Own modules | 12 / 110 / 748 / 753 / 767 | 24 / 1,297 / 1,297 / 1,298 / 1,298 |", shown)

        def reverse(value):
            return {k: reverse(x) for k, x in reversed(list(value.items()))} if isinstance(value, dict) else [reverse(x) for x in value] if isinstance(value, list) else value
        self.assertEqual(s.markdown(reverse(part)), shown)  # The order of the keys in a file says nothing.
        self.assertEqual([x["paths_sha256"][:8] for x in counted], ["c032e5ef", "56d0d39c", "4db6cd81"])


class Accepting(unittest.TestCase):
    """What `calibrate.py accept-generated` may record."""

    def setUp(self):
        self.recorded = c.load("expected", "scripts.json")["selections"]
        self.counted = filled(copy.deepcopy(self.recorded))

    def test_only_the_generated_project_changes(self):
        for x in self.counted[1:]:
            x.update(commit="0" * 40, passed=1)
        got = c.accepted(s, self.counted, self.recorded)
        self.assertEqual(got[0], self.recorded[0])
        self.assertEqual(got[1:], s.compared(self.counted[1:]))
        self.assertEqual([x["commit"] for x in got[1:]], ["0" * 40] * 2)

    def test_a_reference_that_differs_stops_it(self):
        for change in (lambda x: x["files"][3]["scripts"].update(own=1), lambda x: x.update(commit="0"), lambda x: x["no_case"]["files"].pop(), lambda x: x["transformations"].update(count=1)):
            counted = copy.deepcopy(self.counted)
            change(counted[0])
            with self.assertRaisesRegex(c.Stop, "nothing was recorded, because a reference does not load"):
                c.accepted(s, counted, self.recorded)

    def test_missing_added_or_moved_selections_stop_it(self):
        for change in (lambda x: x.pop(0), lambda x: x.pop(1), lambda x: x.pop(), lambda x: x.append(x[2]), lambda x: x.reverse(), lambda x: x[1].update(chosen="other"), lambda x: x.clear()):
            for changed in ("counted", "recorded", "both"):
                counted, recorded = copy.deepcopy(self.counted), copy.deepcopy(self.recorded)
                for selections in [counted] * (changed != "recorded") + [recorded] * (changed != "counted"):
                    change(selections)
                with self.subTest(changed=changed), self.assertRaisesRegex(c.Stop, "nothing was recorded, because other selections"):
                    c.accepted(s, counted, recorded)

    def test_a_generated_project_with_errors_stops_it(self):
        c.require_no_errors({"exit_status": 0, "errors": []})
        for status, errors in ((2, ["src/a.ts(1,1) TS2322"]), (1, []), (0, ["src/a.ts(1,1) TS2322"]), (None, [])):
            with self.assertRaisesRegex(c.Stop, "does not pass its type check"):
                c.require_no_errors({"exit_status": status, "errors": errors})


class Expected(unittest.TestCase):
    def test_every_difference_is_named(self):
        want = c.load("expected", "scripts.json")["selections"]
        counted = filled(copy.deepcopy(want))  # What that adds is not compared.
        self.assertEqual(s.differences(counted, want), [])
        self.assertEqual([x["observed_only"] for x in want], [["executed_units", "functions_run"], [], []])
        self.assertTrue(all((k in f) == (k not in x["observed_only"]) for x in want for f in x["files"] for k in s.MEASURES))
        path = want[1]["files"][3]["path"]
        for change, why in ((lambda x: x[1]["files"][3]["scripts"].update(own=1), path), (lambda x: x[1]["files"][3]["evaluations"].update(package=99), path), *[(lambda x, k=k: x[1]["files"][3][k].update(own=1), path) for k in s.SIZES], (lambda x: x[0]["files"][5]["loaded_units"].update(runner=1), want[0]["files"][5]["path"]), (lambda x: x[1].update(observed_only=["executed_units"]), "observed_only"), (lambda x: x[0].update(observed_only=[]), want[0]["files"][5]["path"]), (lambda x: x[0]["files"][5].update(outcomes_sha256="0" * 64), want[0]["files"][5]["path"]), (lambda x: x[1]["files"][3].update(passed=0), path), (lambda x: x[2].update(passed=1), "workload: passed: found 1, expected 1505"),
                            (lambda x: x[1]["no_case"]["files"][3]["scripts"].update(own=1), "without a case: " + path), (lambda x: x[0]["no_case"]["files"][5]["loaded_units"].update(own=1), "without a case: " + want[0]["files"][5]["path"]), (lambda x: x[0]["no_case"]["files"][5].update(cases_found=0), "without a case: "), (lambda x: x[0]["no_case"]["files"].reverse(), "without a case: the test files are in another order"),
                            (lambda x: x[2]["transformations"].update(count=1), "workload: transformations: "), (lambda x: x[2]["no_case"]["transformations"].update(count=1), "without a case: transformations: "), (lambda x: x[0]["loaded_by"]["own"].pop(), "loaded_by"), (lambda x: x[0].pop("no_case"), "without a case: "),
                            (lambda x: x[0].update(paths_sha256="0"), "paths_sha256"), (lambda x: x[0].update(commit="0"), "commit"), (lambda x: x[0]["files"].pop(), "expected"), (lambda x: x[0]["files"].reverse(), "another order"), (lambda x: x.pop(), "other selections"), (lambda x: x.reverse(), "other selections")):
            found = copy.deepcopy(counted)
            change(found)
            self.assertIn(why, "\n".join(s.differences(found, want)))
        for nothing in (None, {}, []):
            self.assertEqual(s.differences(counted, nothing), ["other selections are recorded"])


class RealNode(unittest.TestCase):
    """The pinned Node.js, its runner and V8's own coverage, without a network."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = os.path.realpath(tmp.name)
        self.repo, self.work, self.coverage, self.texts = (os.path.join(self.home, name) for name in ("repo", "work", "coverage", "texts"))
        os.mkdir(self.work)
        os.mkdir(self.texts)
        self.files = {
            "package.json": '{"type": "module"}', "src/a.ts": 'import type { B } from "./b.ts";\nexport const a: number = 1;\nexport type C = B;\n', "src/b.ts": "export type B = string;\n",
            "src/twice.cjs": "module.exports = 1;\n",
            "test/one.test.ts": 'import { it } from "node:test";\nimport { a } from "../src/a.ts";\nimport dep from "dep";\nit("adds", () => { if (a + dep !== 3) throw new Error(); });\n',
            "test/two.test.ts": 'import { it } from "node:test";\nimport { createRequire } from "node:module";\nconst require = createRequire(import.meta.url);\nrequire("../src/twice.cjs");\ndelete require.cache[require.resolve("../src/twice.cjs")];\nrequire("../src/twice.cjs");\nit("works", () => {});\nit.skip("later", () => {});\n'}
        for path, text in self.files.items():
            write(os.path.join(self.repo, path), text)
        write(os.path.join(self.home, "node_modules/dep/index.js"), "export default 2;\n")
        write(os.path.join(self.home, "node_modules/dep/package.json"), '{"type": "module", "exports": "./index.js"}')
        self.project = s.Project("generated", self.home, ["repo/" + path for path in self.files])

    def run_tests(self, *files):
        return s.run_node(self.repo, list(files), self.work, s.watched(self.coverage, self.texts))[0]

    def run_no_case(self, *files):
        return s.run_node(self.repo, list(files), self.work, s.watched(self.coverage, self.texts), {})

    def read(self, *files):
        return s.read_coverage(self.project, self.coverage, self.texts, ["repo/" + path for path in files], self.work)

    def add(self, path, text, tracked=True):
        write(os.path.join(self.repo, path), text)
        if tracked:
            self.project.tracked.add("repo/" + path)

    def test_types_are_not_loaded_and_a_second_evaluation_shows(self):
        found = self.run_tests("test/one.test.ts", "test/two.test.ts")
        self.assertEqual([(found[path]["passed"], found[path]["not_run"]) for path in ("test/one.test.ts", "test/two.test.ts")], [(1, 0), (1, 1)])
        one, two = self.read("test/one.test.ts", "test/two.test.ts")
        self.assertEqual([(r["scripts"]["own"], r["evaluations"]["own"], r["scripts"]["package"], r["scripts"]["test"]) for r in (one, two)], [(1, 1, 1, 1), (1, 2, 0, 1)])
        self.assertGreater(one["scripts"]["built_in"], 50)

    def test_without_a_case_everything_but_the_cases_runs(self):
        self.add("src/late.ts", "export const late: number = 1;\n")
        self.add("test/three.test.ts", """import { after, before, describe, it } from "node:test";
            const works = (): void => {};
            describe("a", () => { before(async () => { await import("../src/late.ts"); }); it("b", works); it("c", async (t) => { await t.test("inner", works); }); it.skip("d", works); it.todo("e"); });
            it("f", works);\n""")
        rows = {}
        for run in (self.run_tests, self.run_no_case):
            found = run("test/one.test.ts", "test/three.test.ts")
            together = s.Together(self.project)
            paths = ["repo/test/one.test.ts", "repo/test/three.test.ts"]
            rows[run] = s.read_coverage(self.project, self.coverage, self.texts, paths, self.work, together), together.histogram(), together.transformations(paths)
            shutil.rmtree(self.coverage)
        self.assertEqual(found, dict.fromkeys(("test/one.test.ts", "test/three.test.ts")))  # How many it has is not known.
        (one, three), shared, transformed = rows[self.run_tests]
        (one_, three_), shared_, transformed_ = rows[self.run_no_case]
        self.assertEqual(({k: one[k] for k in ("scripts", "loaded_units")}, one["functions_run"]["test"] - one_["functions_run"]["test"]), ({k: one_[k] for k in ("scripts", "loaded_units")}, 1))
        self.assertEqual((three["scripts"]["own"], three_["scripts"]["own"]), (1, 0))  # What only a hook of a group loads belongs to its cases.
        self.assertEqual((shared["own"], shared_["own"]), ([[1, 2]], [[1, 1]]))
        self.assertEqual((transformed, transformed_), ({"by": "node", "count": 4, "scripts": 4, "loads": 4, "by_file": [2, 2]}, {"by": "node", "count": 3, "scripts": 3, "loads": 3, "by_file": [2, 1]}))

    def test_types_are_removed_as_often_as_node_js_did_it(self):
        """Without a `type`, Node.js removes them once more only to see what kind of module it is."""
        os.remove(os.path.join(self.repo, "package.json"))
        self.run_no_case("test/one.test.ts")
        together = s.Together(self.project)
        s.read_coverage(self.project, self.coverage, self.texts, ["repo/test/one.test.ts"], self.work, together)
        about = together.transformations(["repo/test/one.test.ts"])
        self.assertEqual((about["scripts"], about["loads"]), (2, 2))
        self.assertGreater(about["count"], 2)

    def test_types_removed_from_many_modules_are_all_counted(self):
        """V8's coverage can miss calls of a function that it has optimized, which needs some hundred modules."""
        many = 900
        for n in range(many):
            self.add("src/many/m%d.ts" % n, "export const n: number = %d;\n" % n)
        self.add("src/many.ts", "".join('import "./many/m%d.ts";\n' % n for n in range(many)))
        self.add("test/three.test.ts", 'import { it } from "node:test";\nimport "../src/many.ts";\nit("works", () => {});\n')
        self.run_tests("test/three.test.ts")
        together = s.Together(self.project)
        s.read_coverage(self.project, self.coverage, self.texts, ["repo/test/three.test.ts"], self.work, together)
        self.assertEqual(together.transformations(["repo/test/three.test.ts"]), {"by": "node", "count": many + 2, "scripts": many + 2, "loads": many + 2, "by_file": [many + 2]})

    def test_only_the_untimed_coverage_gets_the_arguments_for_exact_counts(self):
        seen, start = [], s.h.start

        def noted(args, cwd, work, extra=None):
            seen.append((args, extra))
            return start(args, cwd, work, extra=extra)
        watched = s.watched(self.coverage, self.texts)
        with mock.patch.object(s.h, "start", noted):
            s.run_node(self.repo, ["test/one.test.ts"], self.work, watched)
            s.run_node(self.repo, ["test/one.test.ts"], self.work, watched, {})
            s.run_node(self.repo, ["test/one.test.ts"], self.work, {})
        # As validation/timing.py calls it, and also if that ever asked for coverage.
        s.run_node(self.repo, ["test/one.test.ts"], self.work, {}, start=noted)
        s.run_node(self.repo, ["test/one.test.ts"], self.work, watched, start=noted)
        self.assertEqual([args[:4] for args, _ in seen[:2]], [[s.h.NODE, "--no-opt", "--no-maglev", "--test"]] * 2)
        for args, _ in seen[2:]:
            self.assertEqual(args[:2], [s.h.NODE, "--test"])
            self.assertFalse(set(s.EXACT_CALLS) & set(args))
        for _, extra in seen[2:4]:
            self.assertFalse({"NODE_OPTIONS", "NODE_V8_COVERAGE", "REDLINE_TEXTS"} & set(extra))

    def test_an_argument_that_node_js_does_not_know_stops_the_count(self):
        with mock.patch.object(s, "EXACT_CALLS", ["--no-such-argument"]), self.assertRaisesRegex(c.Stop, "reported nothing"):
            self.run_tests("test/one.test.ts")

    def test_a_case_is_never_taken_for_none(self):
        """Node.js reports a file without one just as it reports a case that has the file's path as its name."""
        path = "test/three.test.ts"
        self.add(path, 'import { it } from "node:test";\nit("%s", () => {});\n' % path)
        self.assertEqual(self.run_no_case(path), {path: None})
        with mock.patch.object(s, "NO_CASE", ""), self.assertRaisesRegex(c.Stop, "a case ran, or a test file did not say that none did"):  # Matches every name.
            self.run_no_case(path)
        self.add(path, 'import { it } from "node:test";\nit("other", () => {});\n')
        with mock.patch.object(s, "NO_CASE", ""), self.assertRaisesRegex(c.Stop, "did not only load the selected files: " + path):
            self.run_no_case(path)
        for text in ('import { it } from "node:test";\nit("a", () => {});\nsetTimeout(() => { throw new Error("late"); }, 5);\n', 'import { it } from "node:test";\nit("a", () => {});\nprocess.on("exit", () => { process.exitCode = 3; });\n', "throw new Error();\n", "export {};\n"):
            self.add(path, text)
            with self.subTest(text=text), self.assertRaisesRegex(c.Stop, "without a case the tests exited with 1|did not say that none did"):
                self.run_no_case("test/one.test.ts", path)

    def test_other_outcomes_with_the_same_totals_are_others(self):
        text = 'import { describe, it } from "node:test";\ndescribe("a", () => { it("x", () => {}); it.%s("y", () => {}); describe("b", () => { it("z", () => {}); }); });\nit("%s", async (t) => { await t.test("inner", () => {}); });\n'
        seen = []
        for kind, name in (("skip", "last"), ("todo", "last"), ("skip", "other"), ("skip", "last")):
            self.add("test/three.test.ts", text % (kind, name))
            seen.append(self.run_tests("test/three.test.ts")["test/three.test.ts"])
        self.assertEqual([(x["passed"], x["not_run"]) for x in seen], [(4, 1)] * 4)
        digests = [x["outcomes_sha256"] for x in seen]
        self.assertEqual((len(set(digests)), digests[0]), (3, digests[3]))
        lines = ['passed\t"a > b > z"\n', 'passed\t"a > x"\n', 'passed\t"last"\n', 'passed\t"last > inner"\n', 'skipped\t"a > y"\n']
        self.assertEqual(digests[0], s.hashlib.sha256("".join(sorted(lines)).encode()).hexdigest())

    def test_a_process_that_a_test_starts_is_not_overlooked(self):
        self.add("test/three.test.ts", 'import { it } from "node:test";\nimport { execFileSync } from "node:child_process";\nit("starts one", () => { execFileSync(process.execPath, ["-e", "0"]); });\n')
        self.run_tests("test/three.test.ts")
        with self.assertRaisesRegex(c.Stop, "1 processes or workers ran no test file, not 0"):
            self.read("test/three.test.ts")

    def test_the_simulated_page_and_the_setup_file_have_classes_of_their_own(self):
        for name, text in (("page-kit", "export const open = () => 1;\n"), ("view-kit", 'import { open } from "page-kit";\nexport const show = open;\n')):
            write(os.path.join(self.home, "node_modules", name, "index.js"), text)
            write(os.path.join(self.home, "node_modules", name, "package.json"), '{"type": "module", "exports": "./index.js"}')
        self.add("test/setup/page.ts", 'import { open } from "page-kit";\nopen();\n')
        self.add("test/three.test.ts", 'import "./setup/page.ts";\nimport { it } from "node:test";\nimport { show } from "view-kit";\nit("shows", () => { show(); });\n')
        self.run_tests("test/three.test.ts")
        scripts = self.read("test/three.test.ts")[0]["scripts"]
        self.assertEqual({name: scripts[name] for name in ("own", "package", "environment", "test", "test_support")}, {"own": 0, "package": 1, "environment": 1, "test": 1, "test_support": 1})

    MAKES = 'import { it } from "node:test";\nimport "happy-dom";\nit("makes it", () => { %s });\n'

    def test_text_made_into_code_is_told_apart_by_every_character(self):
        write(os.path.join(self.home, "node_modules/happy-dom/index.js"), "export {};\n")
        write(os.path.join(self.home, "node_modules/happy-dom/package.json"), '{"type": "module", "exports": "./index.js"}')
        environment = dict(s.PROJECTS["generated"], environment=("happy-dom",))
        for body, why in (("return true;", None), ("return null;", "without a name fits no class")):
            with self.subTest(body=body), mock.patch.object(self.project, "rules", environment):
                self.add("test/three.test.ts", self.MAKES % ("new Function(%s)(); debugger;" % json.dumps(body)))
                self.run_tests("test/three.test.ts")
                if why:
                    with self.assertRaisesRegex(c.Stop, why):
                        self.read("test/three.test.ts")
                else:
                    self.assertEqual(self.read("test/three.test.ts")[0]["scripts"]["environment"], 2)
                shutil.rmtree(self.coverage)

    def test_a_snapshot_is_recognized_with_its_odd_characters(self):
        text = "// \U0001f600 \u00e9 \u2028\r\nreturn 1;"
        self.add("test/__snapshots__/three.test.ts.snap", text)
        self.add("test/three.test.ts", 'import { it } from "node:test";\nit("makes it", () => { new Function("exports", %s)(); });\n' % json.dumps(text))
        self.run_tests("test/three.test.ts")
        self.assertEqual(self.read("test/three.test.ts")[0]["scripts"]["test_support"], 1)

    MAPPED = "export const used = (a: number) => a > 1 ? \"\U0001f600\" : `no`;\nexport class Shape {\n  static sides = 1;\n  name = \"\";\n  area() { return 0; }\n  static make() { return new Shape(); }\n  size = 2;\n}\nexport function unused() { return 1; }\n//# sourceMappingURL=mapped.ts.map\r\n"
    TESTS_IT = 'import { it } from "node:test";\nimport { used, Shape } from "../src/mapped.ts";\nit("works", () => { used(2); %sShape.make(); });\n'

    def test_sizes_are_those_of_the_text_that_v8_compiled(self):
        """Without types, with what Node.js adds to it, and not the bytes on the disk."""
        self.add("src/mapped.ts", self.MAPPED)
        self.add("test/three.test.ts", self.TESTS_IT % "")
        self.run_tests("test/three.test.ts")
        [row] = self.read("test/three.test.ts")
        left = self.MAPPED.replace("(a: number)", "(a        )").replace("//# sourceMappingURL=mapped.ts.map", "")
        compiled = left + "\n\n//# sourceURL=file://" + os.path.join(self.repo, "src/mapped.ts")
        self.assertEqual(row["loaded_units"]["own"], units(compiled))
        self.assertNotEqual(units(compiled), len(self.MAPPED.encode()))
        dead = [": `no`", "area() { return 0; }", "export function unused() { return 1; }"]
        ran = units(compiled) - sum(map(units, dead)) + units("export ")
        self.assertEqual(row["executed_units"]["own"], ran)
        # `used`, `make` and what sets up the static and the other fields.
        self.assertEqual(row["functions_run"]["own"], 4)
        self.assertEqual(row["loaded_units"]["package"], units("export default 2;\n") * row["scripts"]["package"])

    def test_the_length_of_the_path_counts_and_repeated_runs_agree(self):
        """Node.js writes the whole path into what it removed types from. So every project is counted in a
        place whose path has a fixed length."""
        seen = {}
        for name in ("a", "b", "a" * 31):
            home = os.path.join(self.home, name)
            shutil.copytree(self.repo, os.path.join(home, "repo"))
            shutil.copytree(os.path.join(self.home, "node_modules"), os.path.join(home, "node_modules"))
            with mock.patch.multiple(self, repo=os.path.join(home, "repo"), project=s.Project("generated", home, self.project.tracked)):
                self.run_tests("test/one.test.ts", "test/two.test.ts")
                seen[name] = self.read("test/one.test.ts", "test/two.test.ts")
            shutil.rmtree(self.coverage)
        self.assertEqual(seen["a"], seen["b"])
        for short, long in zip(seen["a"], seen["a" * 31]):
            for k in ("scripts", "evaluations", "functions_run"):
                self.assertEqual(short[k], long[k])
            self.assertEqual(long["loaded_units"]["test"] - short["loaded_units"]["test"], 30)
        self.assertEqual([long["loaded_units"]["own"] - short["loaded_units"]["own"] for short, long in zip(seen["a"], seen["a" * 31])], [30, 0])  # The second has no types.

    def test_two_evaluations_of_one_script_run_different_parts(self):
        self.add("src/parts.cjs", "exports.f = () => 1;\nexports.g = () => 2;\n")
        self.add("test/three.test.ts", self.files["test/two.test.ts"].replace("twice", "parts").replace('require("../src/parts.cjs");\ndelete', 'require("../src/parts.cjs").f();\ndelete').replace('\nrequire("../src/parts.cjs");\nit(', '\nrequire("../src/parts.cjs").g();\nit('))
        self.run_tests("test/three.test.ts")
        [row] = self.read("test/three.test.ts")
        size = len("exports.f = () => 1;\nexports.g = () => 2;\n")
        self.assertEqual([row[k]["own"] for k in s.MEASURES], [1, 2, size, size, 2])

    def test_a_worker_has_its_own_numbers(self):
        """Its coverage and its notes have the number of the thread. Alone neither says which test file it is."""
        self.add("src/worker.cjs", "exports.a = 1;\n")
        self.add("test/three.test.ts", 'import { it } from "node:test";\nimport { Worker } from "node:worker_threads";\nit("starts one", async () => { await new Promise((done) => new Worker(new URL("../src/worker.cjs", import.meta.url)).on("exit", done)); });\n')
        self.run_tests("test/three.test.ts")
        notes = [name for name in os.listdir(self.texts) if name.startswith("scripts-")]
        self.assertEqual((len(notes), len({name.split("-")[1] for name in notes})), (2, 1))
        with self.assertRaisesRegex(c.Stop, "1 processes or workers ran no test file, not 0"):
            self.read("test/three.test.ts")

    def test_a_test_cannot_replace_what_notes_the_texts(self):
        self.add("test/three.test.ts", 'import { it } from "node:test";\nimport fs from "node:fs";\nJSON.stringify = fs.writeFileSync = fs.appendFileSync = () => { throw new Error("no"); };\nglobalThis.Buffer = undefined;\nawait import("../src/a.ts");\nit("works", () => {});\n')
        self.run_tests("test/three.test.ts")
        self.assertEqual(self.read("test/three.test.ts")[0]["scripts"]["own"], 1)

    def test_whatever_is_not_a_clean_run(self):
        self.add("test/bad.test.ts", 'import { it } from "node:test";\nit("fails", () => { throw new Error("no"); });\n')
        self.add("test/suite.test.ts", 'import { describe, it, after } from "node:test";\ndescribe("a", () => { it("works", () => {}); after(() => { throw new Error("late"); }); });\n')
        self.add("test/ends.test.ts", 'import { it } from "node:test";\nit("works", () => {});\nprocess.on("exit", () => { process.exitCode = 3; });\n')
        self.add("test/empty.test.ts", "export {};\n")
        self.add("test/skipped.test.ts", 'import { it } from "node:test";\nit.skip("later", () => {});\n')
        for files, why in ((["test/bad.test.ts"], "fails: failed: no"), (["test/one.test.ts", "test/bad.test.ts"], "fails: failed: no"), (["test/suite.test.ts"], "a: failed running after hook"), (["test/ends.test.ts"], "test/ends.test.ts: failed"), (["test/empty.test.ts"], "it has no test"),
                           (["test/skipped.test.ts"], "test/skipped.test.ts: skipped"), (["test/none.test.ts"], "reported nothing|other test files ran|exited with 1")):
            with self.subTest(files=files), self.assertRaisesRegex(c.Stop, why):
                self.run_tests(*files)


class VitestReport(unittest.TestCase):
    """What Vitest has to say when no case runs. Its own run is the real count."""

    def test_every_case_was_found_and_none_ran(self):
        cases = {"src/a.test.ts": ["a", "a", "b"], "src/b.test.ts": ["c"]}
        ref = {"name": "element-web", "directory": "."}
        good = {"reason": "passed", "unhandled_errors": [], "files": [{"path": path, "state": "skipped", "errors": [], "tests": [{"name": name, "state": "skipped", "errors": []} for name in names]} for path, names in reversed(list(cases.items()))]}

        def run(said, status=0):
            def start(args, cwd, work, extra):
                self.assertIn("--testNamePattern=(?!)", args)
                write(extra["REDLINE_OUTCOMES"], json.dumps(said))
                return status, ""
            with tempfile.TemporaryDirectory() as tmp, mock.patch.object(s.h, "start", start):
                return s.run_vitest(ref, tmp, list(cases), tmp, {}, cases)
        self.assertEqual(run(good), {"src/a.test.ts": 3, "src/b.test.ts": 1})
        planned = copy.deepcopy(good)
        planned["files"][0]["tests"][0]["state"] = "todo"
        self.assertEqual(run(planned), {"src/a.test.ts": 3, "src/b.test.ts": 1})
        with self.assertRaisesRegex(c.Stop, "exited with 1"):
            run(good, 1)
        file, only = (lambda x: x["files"][0]), "did not only load the selected files"
        for change, why in ((lambda x: file(x)["tests"][0].update(state="passed"), only), (lambda x: file(x)["tests"][0].update(state="failed"), only), (lambda x: file(x)["tests"][0].update(state="pending"), only), (lambda x: file(x)["tests"][0].update(errors=["no"]), only), (lambda x: file(x)["tests"][0].update(duration=1), only), (lambda x: file(x).update(state="passed"), only), (lambda x: file(x).update(errors=["no"]), only),
                            (lambda x: x["files"].pop(), only), (lambda x: x["files"].append(file(x)), only), (lambda x: x.update(reason="failed"), only), (lambda x: x.update(unhandled_errors=["no"]), only), (lambda x: x.update(more=1), only),
                            (lambda x: file(x)["tests"][0].update(name="d"), "other cases were found"), (lambda x: file(x)["tests"].clear(), "other cases were found"), (lambda x: x["files"][1]["tests"].pop(0), "other cases were found")):
            said = copy.deepcopy(good)
            change(said)
            with self.subTest(said=said), self.assertRaisesRegex(c.Stop, why):
                run(said)


if __name__ == "__main__":
    unittest.main()
