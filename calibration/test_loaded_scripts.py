"""Tests for loaded_scripts.py. No network and nothing is timed; the pinned Node.js must be installed
(`make tools`). How it works within a calibration is tested in test_provenance.py."""
import copy
import json
import os
import sys
import tempfile
import unittest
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


class Small(unittest.TestCase):
    """A small element-web on the disk, and coverage made up for it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.home, self.coverage = os.path.join(self.tmp, "home"), os.path.join(self.tmp, "coverage")
        for path in FILES:
            write(os.path.join(self.home, path))
        os.mkdir(self.coverage)
        self.project = s.Project("element-web", self.home, [p for p in FILES if "node_modules" not in p.split("/") and p not in BUILT])

    def url(self, path):
        return "file://" + os.path.join(self.home, path)

    def scripts(self, *urls):
        """One evaluation for each URL. A number is a script without a name, of that length."""
        return [{"scriptId": str(n), "url": "" if isinstance(u, int) else u if ":" in u else self.url(u), "functions": [{"functionName": "", "ranges": [{"startOffset": 0, "endOffset": u if isinstance(u, int) else 9, "count": 1}]}]} for n, u in enumerate(urls)]

    def put(self, number, scripts):
        with open(os.path.join(self.coverage, "coverage-1-1-%d.json" % number), "w") as f:
            json.dump({"result": scripts}, f)

    def loaded(self, *urls):
        return s.loaded(self.project, self.scripts(TEST, *urls))[1]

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
        self.assertEqual(sorted(found["own"].values()), [1, 1, 2])

    def test_the_same_text_evaluated_again_is_counted_at_its_top(self):
        scripts = self.scripts(TEST, "apps/web/src/a.ts", "apps/web/src/a.ts")
        scripts[1]["functions"][0]["ranges"][0]["count"] = 3
        self.assertEqual(list(s.loaded(self.project, scripts)[1]["own"].values()), [4])
        inner = {"functionName": "f", "ranges": [{"startOffset": 1, "endOffset": 5, "count": 7}]}
        scripts[1]["functions"].append(inner)
        self.assertEqual(list(s.loaded(self.project, scripts)[1]["own"].values()), [4])
        whole = scripts[1]["functions"][0]
        for functions in ([inner], [inner, whole], [dict(whole, functionName="f")], [dict(whole, ranges=[dict(whole["ranges"][0], count=0)])], [dict(whole, ranges=[dict(whole["ranges"][0], startOffset=1)])], [whole, dict(inner, ranges=[{"startOffset": 1, "endOffset": 10, "count": 1}])]):
            scripts[1]["functions"] = functions
            with self.subTest(functions=functions), self.assertRaisesRegex(c.Stop, "how often a script was evaluated"):
                s.loaded(self.project, scripts)

    def test_one_entry_listed_twice_is_not_two(self):
        scripts = self.scripts(TEST, "apps/web/src/a.ts")
        with self.assertRaisesRegex(c.Stop, "a script twice"):
            s.loaded(self.project, scripts + scripts[1:])

    def test_text_without_a_name(self):
        browser, made = PNPM + "happy-dom@21/node_modules/happy-dom/a.js", s.made_length("", s.MADE_BY_HAPPY_DOM)
        self.assertEqual(made, 40)
        found = self.loaded(browser, made, made)
        self.assertEqual((len(found["environment"]), sum(found["environment"].values())), (2, 3))
        self.refused("without a name", made)  # No simulated browser that could have made it.
        self.refused("without a name", browser, made + 1)
        # V8 counts UTF-16 units: 2 for the face. A carriage return stays one.
        text = "exports[`a`] = `\U0001f600\u00e9\r\n`;\n"
        write(os.path.join(self.home, SNAPSHOT), text)
        self.assertEqual(sum(self.loaded(len(text) + 1 + s.made_length("exports", ""))["test_support"].values()), 1)
        self.refused("without a name", len(text) + s.made_length("exports", ""))
        self.project.tracked.remove(SNAPSHOT)
        self.refused("without a name", len(text) + 1 + s.made_length("exports", ""))

    def test_malformed_coverage(self):
        for scripts in (None, [], {}, [1], [{"url": self.url(TEST)}], [{"url": None, "scriptId": "1"}], self.scripts(TEST) + [{"url": "", "scriptId": "9", "functions": []}]):
            with self.subTest(scripts=scripts), self.assertRaises(c.Stop):
                s.loaded(self.project, scripts)


class Processes(Small):
    OTHER = "apps/web/src/b.test.ts"

    def setUp(self):
        super().setUp()
        write(os.path.join(self.home, self.OTHER))
        self.project.tracked.add(self.OTHER)

    def read(self, *files):
        return s.read_coverage(self.project, self.coverage, list(files or (self.OTHER, TEST)))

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
                with self.assertRaisesRegex(c.Stop, why):
                    self.read(TEST)
                os.remove(os.path.join(self.coverage, name))
        self.read(TEST)
        with self.assertRaisesRegex(c.Stop, "no coverage"):
            s.read_coverage(self.project, os.path.join(self.tmp, "nowhere"), [TEST])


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
        want = [s.EDITED_TEST, "test/z/near.test.ts", far, "test/a.test.ts"] + ["test/b%02d.test.ts" % n for n in range(56)]
        with mock.patch.dict(s.v.SELECTIONS, {60: (0, 0, s.h.paths_sha256(want))}):
            self.assertEqual(s.related(files), want)
        with self.assertRaisesRegex(c.Stop, "not the recorded ones"):
            s.related(files)

    def test_the_recorded_files_are_those_that_the_workload_really_ran(self):
        with open(os.path.join(c.ROOT, "validation", "results", "2026-12-26-mac-m4-mix-1", "attempt-05.json")) as f:
            ran = json.load(f)["tests"]["related"]["paths"]
        recorded = c.load("expected", "scripts.json")["selections"][2]
        self.assertEqual([f["path"] for f in recorded["files"]], ran)
        self.assertEqual((recorded["paths_sha256"], recorded["passed"]), (s.v.SELECTIONS[60][2], s.v.SELECTIONS[60][0]))


class Limits(unittest.TestCase):
    def selections(self, own=(100, 100), package=(100, 100), light=0):
        """Three selections. `own` and `package` are the median and the 90th percentile of the second, against 100."""
        def files(own, package, light):
            # Rank 29 is the median and rank 53 the 90th percentile. A light file has 0 or 99 own modules.
            row = lambda n: {"own": 99 if n < light else own[n >= 40], "package": package[n >= 40] - 1, "environment": 1, "test": 1, "test_support": 0, "runner": 0, "built_in": 1}
            return [{"path": "test/%d.test.ts" % n, "scripts": row(n), "evaluations": {k: x for k, x in row(n).items() if k != "built_in"}} for n in range(60)]
        about = lambda project, chosen, *more: {"project": project, "chosen": chosen, "commit": "a" * 40, "eligible": 60, "test_files": 60, "paths_sha256": "b" * 64, "passed": 60, "not_run": 0, "files": files(*more)}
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

    def test_what_is_not_measured_is_said_and_never_passes(self):
        missing = ["Loaded size of own modules, median", "Loaded size of package scripts, median", "CPU time of 5 test files", "CPU time of 15 test files", "CPU time of 60 test files"]
        part = s.part_c(self.selections(own=(200, 200)))
        self.assertEqual([row["measure"] for row in part["limits"]], [measure for measure, *_ in s.LINES])
        self.assertEqual(len(s.LINES), 10)
        self.assertEqual({row["measure"]: row["verdict"] for row in part["limits"] if row["verdict"] != "would pass"}, dict.fromkeys(missing, "missing evidence"))
        self.assertTrue(all(row["value"] is None and row["primary"] is None for row in part["limits"] if row["measure"] in missing))
        self.assertEqual((part["enforced"], part["verdict"]), (False, "missing evidence"))
        self.assertEqual(s.part_c(self.selections())["verdict"], "would fail")
        self.assertEqual(s.unmet(dict(part, enforced=True)), missing)

    def test_both_modes(self):
        part = s.part_c(self.selections())
        self.assertIs(s.ENFORCED, False)
        self.assertEqual(s.unmet(part), [])
        enforced = dict(part, enforced=True)
        self.assertIn("Own modules, median", s.unmet(enforced))
        every = dict(enforced, limits=[dict(row, verdict="would pass") for row in part["limits"]])
        self.assertEqual(s.unmet(every), [])
        for n, (measure, *_) in enumerate(s.LINES):  # Missing altogether, or without evidence.
            self.assertEqual(s.unmet(dict(every, limits=every["limits"][:n] + every["limits"][n + 1:])), [measure])
            self.assertEqual(s.unmet(dict(every, limits=every["limits"][:n] + [dict(every["limits"][n], verdict="missing evidence")] + every["limits"][n + 1:])), [measure])
        self.assertEqual(len(s.unmet(dict(enforced, limits=[]))), 10)
        self.assertEqual([s.together(x) for x in ([], ["would pass"], ["would pass", "missing evidence"], ["missing evidence", "would fail"])], ["missing evidence", "would pass", "missing evidence", "would fail"])

    def test_the_present_project_would_fail(self):
        counted = c.load("expected", "scripts.json")["selections"]
        for found in counted:
            for f in found["files"]:
                f["scripts"]["built_in"] = 1
        part = s.part_c(counted)
        self.assertEqual({row["measure"]: (row["value"], row["primary"]) for row in part["limits"][:4]},
                         {"Own modules, median": (26, 748), "Own modules, 90th percentile": (48, 767), "Package scripts, median": (3, 2563), "Package scripts, 90th percentile": (3, 2586)})
        self.assertEqual([row["verdict"] for row in part["limits"]], ["would fail"] * 4 + ["missing evidence"] * 2 + ["would fail"] + ["missing evidence"] * 3)
        self.assertEqual((part["enforced"], part["verdict"], s.unmet(part)), (False, "would fail", []))
        self.assertIn("Together: **would fail**.", s.markdown(part))
        self.assertEqual([x["paths_sha256"][:8] for x in counted], ["c032e5ef", "656e45e8", "219ed802"])


class Expected(unittest.TestCase):
    def test_every_difference_is_named(self):
        want = c.load("expected", "scripts.json")["selections"]
        counted = copy.deepcopy(want)
        for found in counted:
            for f in found["files"]:
                f["scripts"]["built_in"] = 7  # Not compared.
        self.assertEqual(s.differences(counted, want), [])
        path = want[1]["files"][3]["path"]
        for change, why in ((lambda x: x[1]["files"][3]["scripts"].update(own=1), path), (lambda x: x[1]["files"][3]["evaluations"].update(package=99), path), (lambda x: x[2].update(passed=1), "workload: passed: found 1, expected 1434"),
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
        self.repo, self.work, self.coverage = (os.path.join(self.home, name) for name in ("repo", "work", "coverage"))
        os.mkdir(self.work)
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
        return s.run_node(self.repo, list(files), self.work, self.coverage)

    def test_types_are_not_loaded_and_a_second_evaluation_shows(self):
        self.assertEqual(self.run_tests("test/one.test.ts", "test/two.test.ts"), (2, 1))
        one, two = s.read_coverage(self.project, self.coverage, ["repo/test/one.test.ts", "repo/test/two.test.ts"])
        self.assertEqual([(r["scripts"]["own"], r["evaluations"]["own"], r["scripts"]["package"], r["scripts"]["test"]) for r in (one, two)], [(1, 1, 1, 1), (1, 2, 0, 1)])
        self.assertGreater(one["scripts"]["built_in"], 50)

    def test_a_process_that_a_test_starts_is_not_overlooked(self):
        write(os.path.join(self.repo, "test/three.test.ts"), 'import { execFileSync } from "node:child_process";\nexecFileSync(process.execPath, ["-e", "0"]);\n')
        self.project.tracked.add("repo/test/three.test.ts")
        self.run_tests("test/three.test.ts")
        with self.assertRaisesRegex(c.Stop, "1 processes or workers ran no test file, not 0"):
            s.read_coverage(self.project, self.coverage, ["repo/test/three.test.ts"])

    def test_text_made_into_code_is_not_overlooked(self):
        write(os.path.join(self.repo, "test/three.test.ts"), 'new Function("return 1")();\n')
        self.project.tracked.add("repo/test/three.test.ts")
        self.run_tests("test/three.test.ts")
        with self.assertRaisesRegex(c.Stop, "without a name"):
            s.read_coverage(self.project, self.coverage, ["repo/test/three.test.ts"])

    def test_a_failing_test_or_a_missing_file(self):
        write(os.path.join(self.repo, "test/bad.test.ts"), 'import { it } from "node:test";\nit("fails", () => { throw new Error(); });\n')
        for files in (["test/bad.test.ts"], ["test/one.test.ts", "test/bad.test.ts"], ["test/none.test.ts"]):
            with self.subTest(files=files), self.assertRaisesRegex(c.Stop, "do not all pass|no totals"):
                self.run_tests(*files)

    def test_length_of_text_made_into_code(self):
        text = "// \U0001f600 \u00e9\r\nreturn 1;"
        write(os.path.join(self.repo, "test/three.test.ts"), "new Function('exports', %s)();\n" % json.dumps(text))
        self.run_tests("test/three.test.ts")
        [name] = [n for n in os.listdir(self.coverage) if "three.test.ts" in open(os.path.join(self.coverage, n)).read()]
        with open(os.path.join(self.coverage, name)) as f:
            [made] = [x for x in json.load(f)["result"] if not x["url"]]
        self.assertEqual(max(r["endOffset"] for f in made["functions"] for r in f["ranges"]), s.made_length("exports", text))


if __name__ == "__main__":
    unittest.main()
