#!/usr/bin/env python3
"""Tests of compare.py. Every file here is made up, with only the structure that the comparison needs."""
import contextlib
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import compare

WORKTREE = "/private/tmp/replay/wt"
MODULES, WORKSPACE, RESULTS = "node_modules/.modules.yaml", "node_modules/.pnpm-workspace-state-v1.json", "node_modules/.vite/results.json"
SITEMAP, MAP = "sitemap.xml", "sw.js.map"


def contents(n):
    """The files that may differ, as replay `n` leaves them."""
    tests = [[name, {"duration": 10.5 * n + i, "failed": False}] for i, name in enumerate(sorted(compare.TESTS))]
    state = {"lastValidatedTimestamp": 1700000000000 + n, "projects": {WORKTREE: {"name": "x"}}, "validation": {
        "recordedAtNs": 1700000000000000000 + n,
        "files": {WORKTREE + "/pnpm-lock.yaml": {"mtimeNs": 1700000000000000100 + n, "ctimeNs": 1700000000000000200 + n, "size": compare.LOCKFILE_SIZE, "digest": compare.LOCKFILE_DIGEST}},
        "lockfile": compare.LOCKFILE_DIGEST, "manifests": {".": "abc"}}}
    return {
        MODULES: '{\n  "packageManager": "pnpm@11.28.12",\n  "prunedAt": "Tue, 14 Nov 2023 22:13:2%d GMT",\n  "skipped": ["a"]\n}' % n,
        WORKSPACE: json.dumps(state, indent=2) + "\n",
        RESULTS: json.dumps({"version": "3.0.6", "results": tests}, separators=(",", ":")),
        SITEMAP: '<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://example.com/</loc><lastmod>2023-11-14T22:13:20.00%dZ</lastmod><priority>1.0</priority></url></urlset>' % n,
        MAP: '{"version":3,"file":"sw.js","sources":["../../tmp/%s/sw.js"],"sourcesContent":["let a;"],"names":[],"mappings":"AAAA"}' % (str(n) * 32),
    }


class CompareTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.at = directory.name
        self.count = 0

    def tree(self, stage, n, **changes):
        """A tree as replay `n` leaves it. `changes` has the text of a file by the name of its constant."""
        self.count += 1
        root = os.path.join(self.at, "tree%d" % self.count)
        prefix = "excalidraw-app/build/" if stage == "tested" else ""
        text = {**contents(n), **{globals()[name]: value for name, value in changes.items()}}
        for path, value in {**{(prefix + p if p in (SITEMAP, MAP) else p): v for p, v in text.items()}, "other/a": "same", "other.txt": "same"}.items():
            if path in compare.FIELDS[stage] or path.startswith("other"):
                os.makedirs(os.path.dirname(os.path.join(root, path)), exist_ok=True)
                with open(os.path.join(root, path), "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
                    f.write(value)
        os.symlink("other/a", os.path.join(root, "link"))
        return root

    def capture(self, stage, root):
        self.count += 1
        to = os.path.join(self.at, "capture%d" % self.count)
        compare.capture(stage, root, to)
        return to

    def pair(self, stage="tested", first=None, second=None):
        return [self.capture(stage, self.tree(stage, n, **(changes or {}))) for n, changes in ((1, first), (2, second))]

    def refuse(self, pattern, sides, stage="tested", worktree=WORKTREE):
        with self.assertRaisesRegex(compare.Mismatch, pattern) as caught:
            compare.compare(stage, *sides, worktree)
        for secret in (self.at, WORKTREE, "1700000", "22:13"):
            self.assertNotIn(secret, str(caught.exception))

    def both(self, pattern, constant, old, new):
        """The same wrong file in both replays is refused, and so is a wrong file in either."""
        texts = [contents(n)[globals()[constant]] for n in (1, 2)]
        for text in texts:
            self.assertEqual(text.count(old), 1, old)
        wrong = [{constant: text.replace(old, new)} for text in texts]
        for first, second in (wrong, (wrong[0], None), (None, wrong[1])):
            with self.subTest(new=new, first=bool(first), second=bool(second)):
                self.refuse(pattern, self.pair(first=first, second=second))

    def test_every_stage_matches(self):
        for stage, files in (("installed", 2), ("build", 2), ("tested", 5)):
            found = compare.compare(stage, *self.pair(stage), WORKTREE)
            self.assertEqual(len(found["files"]), files)
            self.assertEqual({v for f in found["files"].values() for v in f.values()}, {"differs"})
            self.assertNotEqual(*found["manifests"])
        self.assertEqual(sum(map(len, found["files"].values())), 1 + 4 + 1 + 1 + 4)
        self.assertNotRegex(json.dumps(found), "1700000|22:13|/private")

    def test_equal_values_still_match(self):
        tree = self.tree("tested", 1)
        found = compare.compare("tested", self.capture("tested", tree), self.capture("tested", tree), WORKTREE)
        self.assertEqual({v for f in found["files"].values() for v in f.values()}, {"same"})

    def test_a_replay_is_not_compared_with_itself(self):
        side = self.pair()[0]
        os.symlink(side, os.path.join(self.at, "again"))
        self.refuse("with itself", [side, side])
        self.refuse("with itself", [side, os.path.join(self.at, "again")])

    def test_any_other_difference(self):
        def write(root, path, text="other"):
            with open(os.path.join(root, path), "w") as f:
                f.write(text)
        def relink(root):
            os.unlink(os.path.join(root, "link"))
            os.symlink("other.txt", os.path.join(root, "link"))
        changes = {
            "content": lambda r: write(r, "other/a", "sAme"), "added": lambda r: write(r, "other/b"), "removed": lambda r: os.unlink(os.path.join(r, "other.txt")),
            "mode": lambda r: os.chmod(os.path.join(r, "other.txt"), 0o755), "directory mode": lambda r: os.chmod(os.path.join(r, "other"), 0o700),
            "link": relink, "empty directory": lambda r: os.mkdir(os.path.join(r, "z")), "same name elsewhere": lambda r: write(r, "other/sitemap.xml"),
        }
        for what, change in changes.items():
            with self.subTest(what):
                trees = [self.tree("tested", n) for n in (1, 2)]
                change(trees[1])
                self.refuse("^1 entries differ", [self.capture("tested", t) for t in trees])

    def test_mode_of_a_file_that_may_differ(self):
        trees = [self.tree("tested", n) for n in (1, 2)]
        os.chmod(os.path.join(trees[1], RESULTS), 0o600)
        self.refuse("another mode", [self.capture("tested", t) for t in trees])

    def test_bytes_outside_the_values(self):
        for constant, old, new in (
            ("MODULES", '["a"]', '["b"]'), ("MODULES", '  "skipped"', '   "skipped"'), ("MODULES", '"prunedAt": ', '"prunedAt":  '), ("MODULES", "\n}", "\n}\n"),
            ("MODULES", '"skipped"', '"skippe\\u0064"'), ("WORKSPACE", '"abc"', '"abd"'), ("WORKSPACE", '"name": "x"', '"name": "y"'), ("SITEMAP", "1.0<", "0.9<"), ("SITEMAP", "example.com", "example.org"),
            ("MAP", "let a;", "let b;"), ("MAP", "AAAA", "AAAB"), ("MAP", '"names":[]', '"names":["n"]'), ("MAP", '/sw.js"]', '/sw.js","b.js"]'),
        ):
            with self.subTest(constant=constant, new=new):
                text = contents(2)[globals()[constant]]
                self.assertEqual(text.count(old), 1)
                self.refuse("differs outside", self.pair(second={constant: text.replace(old, new)}))

    def test_pruned_at(self):
        for old, new in (("Tue, ", "Wed, "), (" GMT", " UTC"), ("14 Nov", "31 Nov"), ("22:13", "24:13"), (" Nov ", " nov "), (", 14", ", 4"), ("Tue, 14 Nov 2023", "2023-11-14"), (":13:2", ":13:6")):
            self.both(MODULES + ": ", "MODULES", old, new)
        self.both("expected field is missing", "MODULES", '"prunedAt"', '"pruned"')
        self.both("malformed JSON", "MODULES", '"skipped": ["a"]', '"prunedAt": "x"')
        self.both("expected value", "MODULES", "@11.28.12", "@11.28.13")

    def test_workspace_state(self):
        for old, new in (('"mtimeNs": ', '"mtimeNs": 1'), ('"ctimeNs": 1', '"ctimeNs": -1'), ('"recordedAtNs": 1', '"recordedAtNs": 0'), ('"lastValidatedTimestamp": ', '"lastValidatedTimestamp": 1.'), ('"mtimeNs": 1', '"mtimeNs": "1'), ('"ctimeNs": ', '"ctimeNs": null, "x": ')):
            self.both(WORKSPACE + ": ", "WORKSPACE", old, new)
        self.both("expected value", "WORKSPACE", '"size": 508478', '"size": 508479')
        self.both("expected value", "WORKSPACE", '"size": 508478', '"size": 508478.0')
        self.both("expected value", "WORKSPACE", '"lockfile": "f', '"lockfile": "e')
        self.both("expected value", "WORKSPACE", '"digest": "f', '"digest": "e')
        self.both("exactly its expected", "WORKSPACE", '"mtimeNs"', '"inode": 1, "mtimeNs"')
        self.both("exactly its expected", "WORKSPACE", '"files": {', '"files": {"/b/pnpm-lock.yaml": {}, ')
        self.both("malformed JSON", "WORKSPACE", '"recordedAtNs"', '"files": {}, "recordedAtNs"')
        self.refuse("exactly its expected", self.pair(), worktree="/private/tmp/elsewhere")

    def test_results(self):
        name = ":packages/excalidraw/tests/pan.test.tsx"
        for old, new in (('"version":"3.0.6"', '"version":"3.0.7"'), ('"version"', '"extra":1,"version"'), (name, name + "x"), (name, ":packages/excalidraw/tests/scroll.test.tsx"), (name + '",{', name + '",{"extra":1,'), (name + '",{"duration":', name + '",{"duration":-'),
                         (name + '",{"duration":', name + '",{"duration":9999999'), (name + '",{"duration":', name + '",{"duration":1e999,"x":'), (name + '",{"duration":', name + '",{"duration":NaN,"x":'), (name + '",{"duration":', name + '",{"duration":true,"x":'), (name + '",{"duration":', name + '",{"duration":"1","x":'), ('"results":[', '"results":[[],')):
            self.both(RESULTS + ": ", "RESULTS", old, new)
        for failed in ("true", "null", "0", '"false"'):
            text = contents(1)[RESULTS].replace('"failed":false', '"failed":' + failed, 1)
            self.refuse("expected value", self.pair(first={"RESULTS": text}, second={"RESULTS": text}))

    def test_duration_bounds_before_rounding(self):
        for token in ("-1e-400", "900000.00000000000000001", "1e-999999999999999999999999"):
            text = contents(1)[RESULTS].replace('"duration":10.5,', '"duration":' + token + ',', 1)
            self.refuse("duration", self.pair(first={"RESULTS": text}, second={"RESULTS": text}))

    def test_order_of_the_results(self):
        data = json.loads(contents(2)[RESULTS])
        data["results"].reverse()
        self.refuse("differs outside", self.pair(second={"RESULTS": json.dumps(data, separators=(",", ":"))}))

    def test_sitemap(self):
        for old, new in (("Z</", "</"), ("Z</", "+00:00</"), ("-14T", "-31T"), ("T22:", "T25:"), ("<lastmod>", "<lastmod> "), (".00", ".0"), ("<lastmod>", "<lastmod><b/>"), ("</url>", "</url><url><lastmod>2023-11-14T22:13:20.001Z</lastmod></url>"),
                         ("<priority>", "<!-- <lastmod> --><priority>"), ("<priority>", '<lastmod x="">2023-11-14T22:13:20.001Z</lastmod><priority>'), ("</urlset>", ""), ("sitemap/0.9", "sitemap/1.0"), ("<urlset", "<!DOCTYPE urlset><urlset"), ("<url>", "<other/><url><x>"), ("lastmod>2", "lastmod>x2")):
            self.both(SITEMAP + ": ", "SITEMAP", old, new)
        moved = contents(1)[SITEMAP].replace("<url>", "").replace("</url>", "<url/>")
        self.refuse("exactly one plain", self.pair(first={"SITEMAP": moved}, second={"SITEMAP": moved}))

    def test_source_map(self):
        for old, new in (('"../../tmp/', '"../tmp/'), ('"../../tmp/', '"../../tmp/a'), ('"../../tmp/', '"../../../tmp/'), ("/sw.js\"", "/sw.ts\""), ('["../', '["a.js","../'), ('"sources":', '"sources":[],"x":'), ('"version":3', '"version":"3"'), ('"version":3', '"version":3.0'), ('"mappings":', '"sources":[],"mappings":'), ('"sources":["', '"sources":["\\u002e')):
            self.both(MAP + ": ", "MAP", old, new)
        for name in ("A" * 32, "g" * 32, "1" * 31, "1" * 33):
            text = contents(1)[MAP].replace("1" * 32, name)
            self.refuse("temporary service worker", self.pair(first={"MAP": text}, second={"MAP": text}))

    def test_encoding(self):
        for constant in ("MODULES", "WORKSPACE", "RESULTS", "SITEMAP", "MAP"):
            for change in (lambda t: "\ufeff" + t, lambda t: t + "\udcff", lambda t: t + "\0", lambda t: t[:-3], lambda t: ""):
                text = change(contents(1)[globals()[constant]])
                with self.assertRaises(compare.Mismatch):
                    compare.compare("tested", *self.pair(first={constant: text}, second={constant: text}), WORKTREE)

    def test_kept_file_is_bound_to_the_manifest(self):
        for path in compare.FIELDS["tested"]:
            sides = self.pair()
            at = os.path.join(sides[1], "files", path)
            with open(at) as f:
                text = f.read()
            # Valid in itself, as the other replay's file is, but not the one that was recorded.
            shutil.copyfile(os.path.join(sides[0], "files", path), at)
            self.refuse("not the file of its manifest", sides)
            with open(at, "w") as f:
                f.write(text + " ")
            self.refuse("not the file of its manifest", sides)
            os.unlink(at)
            self.refuse("cannot be read", sides)
            os.symlink(os.path.join(sides[0], "files", path), at)
            self.refuse("cannot be read", sides)
            os.unlink(at)
            os.mkfifo(at)
            self.refuse("is not a file", sides)

    def test_file_missing_from_both(self):
        for path in compare.FIELDS["tested"]:
            sides = self.pair()
            for side in sides:
                with open(os.path.join(side, "manifest")) as f:
                    rows = [row for row in f if not row.endswith("\t%s\n" % path)]
                with open(os.path.join(side, "manifest"), "w") as f:
                    f.writelines(rows)
            self.refuse("is missing", sides)

    def test_links_cannot_redirect_a_capture_or_its_files(self):
        root = self.tree("tested", 1)
        link = os.path.join(self.at, "redirect")
        os.symlink(root, link)
        with self.assertRaisesRegex(compare.Mismatch, "tree is a link"):
            self.capture("tested", link)
        sides = self.pair()
        files = os.path.join(sides[0], "files")
        os.rename(files, files + "-moved")
        os.symlink(files + "-moved", files)
        self.refuse("linked parent", sides)

    def test_capture_needs_every_file(self):
        root = self.tree("tested", 1)
        os.unlink(os.path.join(root, RESULTS))
        with self.assertRaisesRegex(compare.Mismatch, "is missing"):
            self.capture("tested", root)
        with self.assertRaisesRegex(compare.Mismatch, "inside the tree"):
            compare.capture("tested", root, os.path.join(root, "evidence"))

    def test_command(self):
        sides = self.pair()
        for args, status in ((["tested", *sides, WORKTREE], 0), (["build", *sides, WORKTREE], 1), (["other", *sides, WORKTREE], 2), ([], 2)):
            with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(compare.main(args), status)
            self.assertEqual(bool(out.getvalue()), status == 0)


class ManifestTest(unittest.TestCase):
    F = "F 0o644 1 " + "a" * 64

    def test_format(self):
        """Exactly as docs/excalidraw-local.md describes it."""
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, "b"), 0o755)
            os.chmod(os.path.join(root, "b"), 0o755)
            for path in ("b/c", "b.txt", "é"):
                with open(os.path.join(root, path), "w") as f:
                    f.write("x")
                os.chmod(os.path.join(root, path), 0o644)
            os.symlink("b c", os.path.join(root, "a"))
            row = "F 0o644 1 %s\t" % hashlib.sha256(b"x").hexdigest()
            mode = oct(os.lstat(os.path.join(root, "a")).st_mode & 0o7777)
            self.assertEqual(compare.manifest(root).decode(), "L %s b c\ta\nD 0o755 -\tb\n%sb/c\n%sb.txt\n%sé\n" % (mode, row, row, row))

    def test_trees_that_no_manifest_can_hold(self):
        for make in (lambda r: os.mkfifo(r + "/p"), lambda r: open(r + "/a\tb", "w").close(), lambda r: open(r + "/a\n%s\tb" % self.F, "w").close(), lambda r: os.symlink("a\tb", r + "/l")):
            with tempfile.TemporaryDirectory() as root, self.assertRaises(compare.Mismatch):
                make(root)
                compare.manifest(root)

    def test_malformed(self):
        good = [self.F + "\ta", "D 0o755 -\tb", self.F + "\tb/c", self.F + "\tb.d"]
        self.assertEqual(list(compare.parse_manifest(("\n".join(good) + "\n").encode())), ["a", "b", "b/c", "b.d"])
        for rows in (
            [], good + [good[-1]], [good[1], good[0]], [good[0], good[2]], [good[0], good[1], good[3], good[2]], [good[0], self.F + "\ta/b"], good + [""], good + ["\n"],
            [self.F + "\t/a"], [self.F + "\ta/../b"], [self.F + "\t./a"], [self.F + "\t"], [self.F + "\ta\tb"], [self.F + " a"], ["F 0o644 01 " + "a" * 64 + "\ta"], ["F 0o644 1 " + "A" * 64 + "\ta"],
            ["F 644 1 " + "a" * 64 + "\ta"], ["F 0o644 -\ta"], ["D 0o755 x\ta"], ["? 0o644 -\ta"], ["L 0o755 \ta"], [self.F + "\ta\r"],
        ):
            with self.subTest(rows=rows), self.assertRaises(compare.Mismatch):
                compare.parse_manifest(("\n".join(rows) + "\n").encode())
        for data in (b"", b"\n", good[0].encode(), good[0].encode() + b"\xff\n"):
            with self.assertRaises(compare.Mismatch):
                compare.parse_manifest(data)


class JsonTest(unittest.TestCase):
    def plain(self, value):
        if isinstance(value.data, dict):
            return {k: self.plain(v) for k, v in value.data.items()}
        return [self.plain(v) for v in value.data] if isinstance(value.data, list) else value.data

    def test_same_as_json(self):
        for text in ('{"a": [1, -2.5e3, true, false, null, "x\\n\\u00e9"], "b": {}, "c": []}', " [ ] ", '"a"', "0", '{"a":{"b":[[1]]}}'):
            self.assertEqual(self.plain(compare.parse_json(text)), json.loads(text))

    def test_places(self):
        text = '{"a": [1,  "b"], "c":2.50}'
        root = compare.parse_json(text)
        self.assertEqual([text[v.start:v.end] for v in (compare.member(root, "a"), compare.member(root, "a", 1), compare.member(root, "c"))], ['[1,  "b"]', '"b"', "2.50"])

    def test_malformed(self):
        for text in ("", "{", "[1,]", '{"a":1,}', "[1 2]", '{"a" 1}', "{1:2}", "[,1]", "01", "1.", ".5", "+1", "NaN", "Infinity", "-Infinity", "1e999", "-1e999", "'a'", '"\n"', '"\\x"', "tru", "[1]]", "1 1", '{"a":1,"a":1}', '{"a":1,"\\u0061":1}', "/**/1", "\u00a01", "9" * 5000, "[" * 5000, '{"a":1;"b":2}'):
            with self.subTest(text[:20]), self.assertRaises(compare.Mismatch):
                compare.parse_json(text)


if __name__ == "__main__":
    unittest.main()
