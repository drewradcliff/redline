#!/usr/bin/env python3
"""Tests of relocate.py. Every file here is made up, with only the structure that the comparison needs.

The files are templates with NUL for the root and SOH for a value. In the index map UP stands for the way from its
directory to `/`. `manifest` turns them into the expected
canonical manifests without using relocate.py, and the same templates filled in are what gets captured.
"""
import contextlib
import hashlib
import io
import itertools
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compare
import relocate

MODULES, STATE, RESULTS = "node_modules/.modules.yaml", "node_modules/.pnpm-workspace-state-v1.json", "node_modules/.vite/results.json"
BUILD = "excalidraw-app/build/"
MAP, SITEMAP = BUILD + "sw.js.map", BUILD + "sitemap.xml"
INDEX = {"baseline": BUILD + "assets/index-CGHvoZ1r.js.map", "app": BUILD + "assets/index-SVXNe0il.js.map"}
UP, PLUGIN = "../" * 8, "@vite-plugin-pwa/virtual:pwa-register"  # As in the expected manifests.
SHIM = "node_modules/.bin/tool0"
STAGES = ("installed", "build", "tested")
SHA = lambda data: hashlib.sha256(data).hexdigest()


def templates(track):
    """{path: template} of the worktree after the tests."""
    projects = ",\n".join('    "\0/wt%s": {}' % ("/packages/p%d" % i if i else "") for i in range(13))
    state = ('{\n  "lastValidatedTimestamp": \1,\n  "projects": {\n%s\n  },\n  "settings": {"storeDir": "\0/store/v11"},\n  "validation": {"recordedAtNs": \1, "files": {\n    "\0/wt/pnpm-lock.yaml": {"mtimeNs": \1, "ctimeNs": \1, "size": %d, "digest": "%s"}\n  }, "lockfile": "%s"}\n}\n'
             % (projects, compare.LOCKFILE_SIZE, compare.LOCKFILE_DIGEST, compare.LOCKFILE_DIGEST))
    imports = "".join("import {a%d as b%d} from '\0/wt/node_modules/.pnpm/workbox-x@1/node_modules/workbox-x/a%d.mjs';\\n" % (i, i, i) for i in range(10))
    files = {
        ".git": "gitdir: \0/repo/.git/worktrees/wt\n",
        "source.ts": "let %s;\n" % track,
        "docs/sw.js.map": "another file of that name\n",
        "docs/.bin/tool0": "no launcher\n",
        MODULES: '{\n  "packageManager": "pnpm@11.28.12",\n  "prunedAt": \1,\n  "storeDir": "\0/store/v11"\n}',
        STATE: state,
        BUILD + "index.html": "<p>%s</p>" % track,
        MAP: '{"version":3,"file":"sw.js","sources":["../../tmp/\1/sw.js"],"sourcesContent":["%slet %s;"],"names":[],"mappings":"AAAA"}' % (imports, track),
        SITEMAP: '<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><lastmod>\1</lastmod></url></urlset>',
        RESULTS: '{"version":"3.0.6","results":[%s]}' % ",".join('["%s",{"duration":\1,"failed":false}]' % name for name in sorted(compare.TESTS)),
    }
    sources = ["../a%d.ts" % i for i in range(10)] + [UP + PLUGIN, "../a11.ts"]
    files[INDEX[track]] = '{"version":3,"mappings":"AAAA;BBBB","names":["a","b"],"ignoreList":[1,2],"sources":%s,"sourcesContent":["let \\"%s\\";"],"file":"index.js"}' % (json.dumps(sources, separators=(",", ":")), track)
    for i in range(relocate.LAUNCHERS):
        package = "node_modules/.pnpm/p%d/node_modules" % i
        paths = "\0/wt/%s/p/node_modules:\0/wt/%s:\0/wt/node_modules/.pnpm/node_modules" % (package, package)
        files[("node_modules/.bin/tool%d" if i % 2 == 0 else "node_modules/.pnpm/q/node_modules/.bin/tool%d") % i] = "#!/bin/sh\nexport NODE_PATH='%s'\nexport NODE_PATH='%s':\"$NODE_PATH\"\n# cmd-shim-target=\0/wt/%s/p/bin.js\n" % (paths, paths, package)
    return files


def of_stage(stage, files):
    if stage == "build":
        return {path[len(BUILD):]: text for path, text in files.items() if path.startswith(BUILD)}
    # The edit comes after the installation.
    return {path: "let baseline;\n" if stage == "installed" and path == "source.ts" else text for path, text in files.items() if stage == "tested" or not path.startswith(BUILD) and path != RESULTS}


def manifest(files):
    rows = {}
    for path, text in files.items():
        parts = path.split("/")
        for i in range(1, len(parts)):
            rows["/".join(parts[:i])] = "D 0o755 -"
        data = text.encode()
        rows[path] = "F 0o%s %d %s" % ("755" if "/.bin/" in path else "644", len(data), SHA(data))
    return "".join("%s\t%s\n" % (rows[path], path) for path in sorted(rows, key=lambda p: [part.encode() for part in p.split("/")])).encode()


def values(n):
    """What the SOH bytes of each file stand for in replay `n`."""
    return {
        MODULES: ['"Tue, 14 Nov 2023 22:13:2%d GMT"' % n], SITEMAP: ["2023-11-14T22:13:20.00%dZ" % n], MAP: ["%d" % n * 32],
        STATE: [str(1700000000000 + n)] + [str(1700000000000000000 + n)] * 3, RESULTS: ["%d.5" % (n + i) for i in range(4)],
    }


def fill(path, text, root, n):
    for value in values(n).get(path, ()):
        text = text.replace("\1", value, 1)
    if path in INDEX.values():
        text = text.replace(UP, up(root))
    return text.replace("\0", root)


def up(root):
    """One step for each directory from `/` to the one of the index map."""
    return "../" * len([part for part in (root + "/wt/" + BUILD + "assets").split("/") if part])


def put(at, text):
    os.makedirs(os.path.dirname(at), exist_ok=True)
    with open(at, "w", newline="") as f:
        f.write(text)
    os.chmod(at, 0o755 if "/.bin/" in at else 0o644)


class RelocateTest(unittest.TestCase):
    """Captures both tracks once in two places. A test changes captures and puts them back."""

    @classmethod
    def setUpClass(cls):
        old = os.umask(0o022)
        cls.addClassCleanup(os.umask, old)
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.at = os.path.realpath(directory.name)
        # The module is for the Mac only. Its logic is tested everywhere.
        for name, value in (("supported", lambda: None), ("physical", os.path.realpath)):
            patch = mock.patch.object(relocate, name, value)
            patch.start()
            cls.addClassCleanup(patch.stop)
        pins = {track: {stage: SHA(manifest(of_stage(stage, templates(track)))) for stage in STAGES} for track in ("baseline", "app")}
        patch = mock.patch.object(relocate, "PINS", pins)
        patch.start()
        cls.addClassCleanup(patch.stop)
        cls.roots = [cls.at + "/one/run", cls.at + "/a_longer-name.2/and/deeper/run"]
        cls.sides = [cls.at + "/evidence1", cls.at + "/evidence2"]
        for n, root, side in zip((1, 2), cls.roots, cls.sides):
            os.mkdir(side)
            for track in ("baseline", "app"):
                for stage in STAGES:
                    for path, text in of_stage(stage, templates(track)).items():
                        put("%s/wt/%s" % (root, BUILD + path if stage == "build" else path), fill(BUILD + path if stage == "build" else path, text, root, n))
                    tree = root + "/wt" + ("/" + BUILD[:-1] if stage == "build" else "")
                    relocate.capture(stage, tree, "%s/%s-%s" % (side, track, stage))
                shutil.rmtree(root + "/wt")

    def match(self, track="baseline", sides=None, roots=None):
        return relocate.compare_roots(track, *(sides or self.sides), *(roots or self.roots))

    def refuse(self, pattern, **arguments):
        with self.assertRaisesRegex(compare.Mismatch, pattern) as caught:
            self.match(**arguments)
        for secret in (self.at, "1700000", "22:13", "tool0", "/wt"):
            self.assertNotIn(secret, str(caught.exception))

    @contextlib.contextmanager
    def changed(self, path, change, sides=(0, 1), stages=STAGES, track="baseline", rehash=True):
        """Captures in which `change` was applied to the text of a file, with fitting manifests."""
        before = {}
        try:
            for side in sides:
                for stage in stages:
                    name = path[len(BUILD):] if stage == "build" else path
                    if stage == "build" and not path.startswith(BUILD) or stage == "installed" and (path.startswith(BUILD) or path == RESULTS):
                        continue
                    directory = "%s/%s-%s/" % (self.sides[side], track, stage)
                    at, rows = directory + "files/" + name, directory + "manifest"
                    with open(rows, newline="") as f:
                        before[rows] = f.read()
                    with open(at, newline="") as f:
                        before[at] = f.read()
                    text = change(before[at].replace(self.roots[side], "\0").replace(up(self.roots[side]), UP)).replace("\0", self.roots[side])
                    text = text.replace(UP, up(self.roots[side]))
                    self.assertNotEqual(text, before[at])
                    data = text.encode()
                    with open(at, "wb") as f:
                        f.write(data)
                    if rehash:
                        new, count = re.subn(r"(?m)^(F 0o[0-7]+) .*(\t%s)$" % re.escape(name), lambda m: "%s %d %s%s" % (m[1], len(data), SHA(data), m[2]), before[rows])
                        self.assertEqual(count, 1)
                        with open(rows, "w", newline="") as f:
                            f.write(new)
            self.assertTrue(before)
            yield
        finally:
            for at, text in before.items():
                with open(at, "w", newline="") as f:
                    f.write(text)

    def everywhere(self, pattern, path, old, new, count=1):
        """The same wrong file is refused in both replays and in either."""
        def change(text):
            self.assertIn(old, text)
            return text.replace(old, new, count)
        for sides in ((0, 1), (0,), (1,)):
            with self.subTest(path=path, new=new, sides=sides), self.changed(path, change, sides):
                self.refuse(pattern)

    def test_both_tracks_match(self):
        for track in ("baseline", "app"):
            found = self.match(track)
            self.assertEqual({stage: f["canonical"] for stage, f in found["stages"].items()}, relocate.PINS[track])
            for stage in STAGES:
                self.assertNotEqual(*found["stages"][stage]["manifests"])
            self.assertNotRegex(json.dumps(found), "1700000|22:13|/")

    def test_the_real_pins_are_complete(self):
        with open(relocate.__file__) as f:
            pins = re.findall(r'"(?:build|tested)": "[0-9a-f]{64}"|INSTALLED_PIN = "[0-9a-f]{64}"', f.read())
        self.assertEqual(len(set(pins)), 5)

    def test_compare_still_refuses_another_root(self):
        for stage in STAGES:
            with self.assertRaises(compare.Mismatch):
                compare.compare(stage, *("%s/baseline-%s" % (side, stage) for side in self.sides), self.roots[0] + "/wt")

    def test_capture_is_that_of_compare(self):
        for stage in STAGES:
            with open("%s/baseline-%s/manifest" % (self.sides[0], stage), "rb") as f:
                rows = compare.parse_manifest(f.read())
            files = {os.path.relpath(os.path.join(d, name), "%s/baseline-%s/files" % (self.sides[0], stage)) for d, _, names in os.walk("%s/baseline-%s/files" % (self.sides[0], stage)) for name in names}
            index = INDEX["baseline"][len(BUILD) if stage == "build" else 0:]
            extra = {path for path in rows if path in (".git", index) or "node_modules/.bin/" in path and rows[path].kind == "F"}
            self.assertEqual(files, set(compare.FIELDS[stage]) | extra)
            self.assertEqual(len(extra), {"installed": 251, "build": 1, "tested": 252}[stage])

    def test_wrong_track(self):
        self.refuse("no such track", track="other")
        with tempfile.TemporaryDirectory(dir=self.at) as other:
            sides = [other + "/1", other + "/2"]
            for side, to in zip(self.sides, sides):
                for stage in STAGES:
                    shutil.copytree("%s/app-%s" % (side, stage), "%s/baseline-%s" % (to, stage))
            self.refuse("^build: the index map of this track is missing", sides=sides)
            # Also if the map has the name that it has in the other track.
            for to in sides:
                for stage in ("build", "tested"):
                    directory = "%s/baseline-%s/" % (to, stage)
                    old, new = [INDEX[track][len(BUILD) if stage == "build" else 0:] for track in ("app", "baseline")]
                    os.rename(directory + "files/" + old, directory + "files/" + new)
                    with open(directory + "manifest") as f:
                        text = f.read()
                    with open(directory + "manifest", "w") as f:
                        f.write(text.replace("\t%s\n" % old, "\t%s\n" % new))
            self.refuse("^build: not the pinned tree", sides=sides)

    def test_roots(self):
        one, two = self.roots
        for bad in ("", "/", "/one", "one/run", one + "/", one + "/../run", "/a/./b", "/a//b", "/a b/run", "/a'/run", "/a:/run", "/a\n/run", one + "\n", "/é/run", "/a\0/run", "/a$b/run", "\\a\\b"):
            for roots in ((bad, two), (one, bad)):
                with self.subTest(roots=roots):
                    self.refuse("plain absolute path", roots=roots)
        for roots in ((one, one), (one, one + "/x"), (two + "/x", two), (one, one.replace("/one/", "/ONE/"))):
            self.refuse("the same or one is in the other", roots=roots)
        for roots in ((two, one), (one, two + "2"), (one + "2", two), (self.at + "/three", two), (one, "/private/elsewhere")):
            self.refuse("not as its manifest and root say|known places|from another", roots=roots)

    def test_a_replay_is_not_compared_with_itself(self):
        self.refuse("with itself", sides=[self.sides[0]] * 2)
        link = self.at + "/link"
        os.symlink(self.sides[0], link)
        self.addCleanup(os.unlink, link)
        self.refuse("with itself", sides=[self.sides[0], link])

    def test_the_root_in_other_places(self):
        # Extra, missing, doubled and moved roots, and a name that only starts like one.
        for path, old, new in (
            (SHIM, "#!/bin/sh", "#!/bin/sh \0"), (SHIM, "target=\0", "target="), (SHIM, "target=\0", "target=\0\0"), (SHIM, "\0/wt/", "\0x/wt/"), (SHIM, "\0/wt/", "\0/repo/"),
            (SHIM, "export NODE_PATH='\0", "export NODE_PATH='x\0"), (SHIM, "# cmd-shim-target=\0/wt", "#\0/wt"),
        ):
            self.everywhere("^a launcher is not as its manifest", path, old, new)
        for path, old, new in (
            (".git", "\0/repo", "/elsewhere/repo"), (".git", "worktrees/wt\n", "worktrees/wt\n\n"), (".git", "worktrees/wt", "worktrees/wt1"), (".git", "gitdir: ", "gitdir:  "),
            (MODULES, "\0/store", "/store"), (MODULES, '"storeDir"', '"x": "\0", "storeDir"'), (MODULES, "v11", "v10"),
            (STATE, "\0/wt/packages/p3", "/wt/packages/p3"), (STATE, '"settings": {', '"settings": {"\0/wt/packages/p13": {},'), (STATE, '"settings": {', '"settings": {"x": "\0",'), (STATE, '"\0/store/v11"', '"/store/v11"'),
            (MAP, "from '\0", "from '"), (MAP, "import {a0", "import {x} from '\0/wt/node_modules/.pnpm/workbox-x@1/x.mjs';import {a0"), (MAP, "workbox-x@1", "other-x@1"), (MAP, '"names":[]', '"names":["\0"]'), (MAP, "let baseline", "let '\0'"),
        ):
            self.everywhere("known places|another place|expected", path, old, new)

    def test_the_root_outside_the_source_of_the_map(self):
        line = "import {a9 as b9} from '\0/wt/node_modules/.pnpm/workbox-x@1/node_modules/workbox-x/a9.mjs';\\n"
        def move(text):
            self.assertEqual(text.count(line), 1)
            return text.replace(line, "").replace('"names":[]', '"names":["%s"]' % line)
        with self.changed(MAP, move):
            self.refuse("not in the source")

    def test_a_change_in_both_replays(self):
        for path, old, new in ((SHIM, "#!/bin/sh", "#!/bin/zsh"), (SHIM, "p0/node_modules", "p1/node_modules"), (SHIM, "p/bin.js", "p/other.js"), (MODULES, "packageManager", "packageManager\": \"pnpm@11.28.12\",\"x"), (STATE, "packages/p3", "packages/q3"), (STATE, "settings", "other"),
                               (MAP, "let baseline", "let other"), (MAP, "{a0 as b0}", "{a1 as b0}"), (MAP, "AAAA", "AAAB"), (MAP, "a0.mjs", "a1.mjs"), (SITEMAP, "<url>", "<url><loc>x</loc>")):
            self.everywhere("not the pinned tree|expected value", path, old, new)
        with self.changed(RESULTS, lambda t: t.replace("false", "true", 1)):
            self.refuse("expected value")
        def reverse(text):
            data = json.loads(text)
            data["results"].reverse()
            return json.dumps(data, separators=(",", ":"))
        with self.changed(RESULTS, reverse):
            self.refuse("^tested: not the pinned")

    def test_depth_of_the_index_source(self):
        path, token = INDEX["baseline"], '"%s"' % (UP + PLUGIN)
        wrong = "the eleventh source is not"
        # One step more or less, other spellings of the same path, and what only looks like it.
        for new in ('"../%s"' % (UP + PLUGIN), '"%s"' % (UP[3:] + PLUGIN), '"./%s"' % (UP + PLUGIN), '"/%s"' % PLUGIN, '"%s/%s"' % (UP, PLUGIN), token.replace("@", "\\u0040"), token.replace("/@", "\\/@"), '"%sx/../%s"' % (UP, PLUGIN), '"%s"' % (UP + PLUGIN + "s"),
                    '"%s"' % (UP + "@vite-plugin-pwa/virtual:pwa-info"), '"%s"' % (UP + PLUGIN.upper()), "null", "[%s]" % token):
            self.everywhere(wrong, path, token, new)
        # The right source in another place, twice, or where a parser would not take it from.
        for old, new in (('"../a9.ts",' + token, token + ',"../a9.ts"'), (token + ',"../a11.ts"', '"../a11.ts",' + token), ('"../a11.ts"', token), ('"names":["a"', '"names":[' + token), ('"../a3.ts"', '"../a\\u0033.ts"'), ('"sources":', '"x":[],"sources":'),
                         ('"version":3', '"version": 3'), ('"version":3', '"sources":[],"version":3'), ('{"version"', ' {"version"'), ('"ignoreList":[1,2],', ""), ('"sourcesContent":["', '"sourcesContent":[%s,"' % token)):
            self.everywhere(wrong, path, old, new)

    def test_the_rest_of_the_index_map(self):
        for old, new in (("AAAA", "AAAB"), ('"names":["a"', '"names":["c"'), ("[1,2]", "[1,3]"), ('"../a3.ts"', '"../a4.ts"'), ('"../a11.ts"', '"../a12.ts"'), ("let ", "var "), ('"file":"index.js"', '"file":"index.js","sources":[]'), ('"index.js"}', '"index.js"}\n')):
            self.everywhere("^build: not the pinned", INDEX["baseline"], old, new)

    def test_index_source_at_each_depth(self):
        text = templates("baseline")[INDEX["baseline"]]
        for stage, path in (("build", INDEX["baseline"][len(BUILD):]), ("tested", INDEX["baseline"])):
            for root in ("/a/b", "/a/b/c/d", "/a/b/c/d/e/f/g"):
                right = text.replace(UP, up(root))
                self.assertEqual(relocate.canonical_file(stage, path, right.encode(), root), text.encode())
                # Also the source as it is in the expected manifests, unless this root is as deep.
                for other in {"/a", "/a/b/c", "/a/b/c/d", "/a/b/c/d/e"} - {root}:
                    with self.assertRaisesRegex(compare.Mismatch, "eleventh source"):
                        relocate.canonical_file(stage, path, text.replace(UP, up(other)).encode(), root)

    def test_reserved_bytes(self):
        # A marker in place of what it stands for would give the same canonical bytes.
        for path, old in ((SHIM, "#!/bin/sh"), (MODULES, "v11"), (MAP, "AAAA"), (SITEMAP, "<url>"), (RESULTS, "3.0.6"), (".git", "gitdir"), (INDEX["baseline"], "AAAA")):
            self.everywhere("launcher is not" if path == SHIM else "reserved byte", path, old, old + "\1")
        for reserved in (b"\0", b"\1"):
            with self.assertRaisesRegex(compare.Mismatch, "reserved byte"):
                relocate.canonical_file("installed", ".git", b"gitdir: " + reserved + b"/repo/.git/worktrees/wt\n", "/a/b")

    def test_values_are_still_checked(self):
        for path, old, new in ((MODULES, "Tue, ", "Wed, "), (SITEMAP, "-14T", "-31T"), (STATE, '"mtimeNs": 1', '"mtimeNs": 0'), (STATE, '"lockfile": "f', '"lockfile": "e'), (MAP, "../../tmp/", "../tmp/"), (RESULTS, '"duration":', '"duration":-')):
            self.everywhere(r"^(installed|%s|node_modules|sw|sitemap)" % re.escape(BUILD), path, old, new)

    def test_ordinary_drift(self):
        rows = "{}/baseline-tested/manifest"
        for old, new in (("\tdocs/sw.js.map\n", "\tdocs/sw.js.mbp\n"), ("F 0o644", "F 0o600"), ("D 0o755", "D 0o700"), ("\tsource.ts\n", "\tsource.ts\nL 0o755 source.ts\tsource.tt\n"), ("F 0o755", "F 0o711")):
            originals = {}
            for side in self.sides:
                with open(rows.format(side), newline="") as f:
                    originals[rows.format(side)] = f.read()
            for chosen in (self.sides, self.sides[:1], self.sides[1:]):
                with self.subTest(new=new, sides=len(chosen)):
                    try:
                        for side in chosen:
                            with open(rows.format(side), "w", newline="") as f:
                                self.assertIn(old, originals[rows.format(side)])
                                f.write(originals[rows.format(side)].replace(old, new, 1))
                        self.refuse("^tested: not the pinned")
                    finally:
                        for at, text in originals.items():
                            with open(at, "w", newline="") as f:
                                f.write(text)

    def test_kept_files_are_bound_to_the_manifest(self):
        for path in (SHIM, ".git", MODULES, MAP, INDEX["baseline"]):
            with self.subTest(path), self.changed(path, lambda text: text + " ", sides=(1,), rehash=False):
                self.refuse("launcher is not|not the file of its manifest")

    def test_number_of_launchers(self):
        at = self.sides[0] + "/baseline-installed/manifest"
        with open(at, newline="") as f:
            text = f.read()
        self.addCleanup(put, at, text)
        row = next(line for line in text.splitlines(True) if line.endswith("\t%s\n" % SHIM))
        for new in ("", row + row.replace("tool0", "tool00")):
            put(at, text.replace(row, new))
            self.refuse("there are not 250 launchers")

    def test_stages_belong_together(self):
        def value(old, new):
            return lambda text: text.replace(old, new)
        with self.changed(MAP, value("1" * 32, "3" * 32), sides=(0,), stages=("build",)):
            self.refuse("not the one in the tested tree")
        with self.changed(SITEMAP, value("20.001", "20.003"), sides=(0,), stages=("tested",)):
            self.refuse("not the one in the tested tree")
        with self.changed(MODULES, value("13:21", "13:25"), sides=(0,), stages=("tested",)):
            self.refuse("another installation")

    def test_origin(self):
        ats = ["%s/baseline-%s/origin" % (self.sides[0], stage) for stage in STAGES]
        with open(ats[0]) as f:
            right = f.read()
        with open("%s/baseline-build/origin" % self.sides[1]) as f:
            other = f.read()
        def record(texts):
            for at, text in zip(ats, texts):
                put(at, text)
        self.addCleanup(record, [right] * 3)
        for texts, pattern in (([right, other, right], "different worktrees"), ([other] * 3, "another root"), ([right.replace("/wt", "/wt2")] * 3, "another root"), ([right + "x\n"] * 3, "another root"), ([""] * 3, "another root"),
                               ([right.split("\n")[0] + "\n" + other.split("\n")[1] + "\n"] * 3, "one worktree")):
            record(texts)
            self.refuse(pattern)
        device, inode = other.splitlines()[1].split()
        for invalid in ("0%s %s" % (device, inode), "%s 0%s" % (device, inode), "1 0", "4294967296 1", "1 18446744073709551616"):
            with self.subTest(identity=invalid):
                record([right.splitlines()[0] + "\n" + invalid + "\n"] * 3)
                self.refuse("invalid identity")
        os.unlink(ats[0])
        self.refuse("an origin cannot be read")

    def test_linked_evidence(self):
        launcher = "a launcher is not as its manifest"
        for path, pattern in (("", "a capture is linked"), ("/files/node_modules/.bin", "a launcher has a linked parent"), ("/manifest", "a manifest cannot be read"), ("/files/" + SHIM, launcher)):
            at = self.sides[0] + "/baseline-installed" + path
            os.rename(at, self.at + "/moved")
            os.symlink(self.at + "/moved", at)
            try:
                with self.subTest(path):
                    self.refuse(pattern)
            finally:
                os.unlink(at)
                os.rename(self.at + "/moved", at)

    def live(self, name):
        """A small worktree, which has what `capture` reads of an installation."""
        root = "%s/%s/run" % (self.at, name)
        self.addCleanup(shutil.rmtree, os.path.dirname(root))
        for path in (".git", MODULES, STATE, SHIM):
            put("%s/wt/%s" % (root, path), fill(path, templates("baseline")[path], root, 1))
        return root

    def test_capture_refuses(self):
        root = self.live("live")
        count = itertools.count()
        def refused(pattern, tree, stage="installed", to=None):
            to = to or "%s/refused%d" % (self.at, next(count))
            with self.assertRaisesRegex(compare.Mismatch, pattern) as caught:
                relocate.capture(stage, tree, to)
            self.assertNotIn(self.at, str(caught.exception))
            self.assertFalse(os.path.lexists(to))
        refused("no such stage", root + "/wt", "other")
        refused("where its stage", root)
        refused("where its stage", root + "/wt", "build")
        refused("where its stage", root + "/wt/")
        refused("plain absolute path", self.at + "/live/../live/run/wt")
        os.symlink(self.at + "/live", self.at + "/alias")
        self.addCleanup(os.unlink, self.at + "/alias")
        refused("own path", self.at + "/alias/run/wt")
        before = compare.manifest(root)
        for to in (root + "/x", root + "/wt/x", self.at + "/alias/run/wt/x"):
            refused("below the root", root + "/wt", to=to)
        self.assertEqual(compare.manifest(root), before)
        put(root + "/wt/.git", "gitdir: %s/repo/.git/worktrees/wt\n" % self.roots[0])
        refused("another repository", root + "/wt")

    def test_capture_leaves_the_worktree_alone(self):
        root = self.live("quiet")
        before = compare.manifest(root)
        digest = relocate.capture("installed", root + "/wt", self.at + "/quiet-evidence")
        self.assertEqual(digest, SHA(compare.manifest(root + "/wt")))
        self.assertEqual(compare.manifest(root), before)

    def test_index_map_is_needed(self):
        for stage in ("build", "tested"):
            at = "%s/baseline-%s/" % (self.sides[0], stage)
            name = INDEX["baseline"][len(BUILD) if stage == "build" else 0:]
            os.rename(at + "files/" + name, self.at + "/moved")
            try:
                self.refuse("cannot be read")
            finally:
                os.rename(self.at + "/moved", at + "files/" + name)
        # A build with the map of neither track, or with both.
        root = self.live("unknown")
        for path, text in templates("baseline").items():
            if path.startswith(BUILD):
                put("%s/wt/%s" % (root, path), fill(path, text, root, 1))
        index = "%s/wt/%s" % (root, INDEX["baseline"])
        shutil.copy(index, "%s/wt/%s" % (root, INDEX["app"]))
        def refused(name):
            with self.assertRaisesRegex(compare.Mismatch, "one known index map"):
                relocate.capture("build", root + "/wt/" + BUILD[:-1], self.at + "/" + name)
            self.assertFalse(os.path.exists("%s/%s/origin" % (self.at, name)))
        refused("both-maps")
        os.unlink("%s/wt/%s" % (root, INDEX["app"]))
        os.rename(index, os.path.dirname(index) + "/index-CGHvoZ1R.js.map")
        refused("no-known-map")

    def test_worktree_replaced_during_the_capture(self):
        root, real = self.live("replaced"), compare.capture
        def replace(*arguments):
            digest = real(*arguments)
            os.rename(root + "/wt", root + "/old")
            shutil.copytree(root + "/old", root + "/wt")
            return digest
        to = self.at + "/replaced-evidence"
        with mock.patch.object(compare, "capture", replace), self.assertRaisesRegex(compare.Mismatch, "replaced meanwhile"):
            relocate.capture("installed", root + "/wt", to)
        self.assertFalse(os.path.exists(to + "/origin"))

    def test_command(self):
        def run(*args):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                return relocate.main(list(args)), out.getvalue(), err.getvalue()
        status, out, err = run("baseline", *self.sides, *self.roots)
        self.assertEqual((status, err), (0, ""))
        self.assertEqual(json.loads(out), self.match())
        for args in ((), ("baseline", *self.sides, self.roots[0]), ("installed", *self.sides, *self.roots), ("baseline", *self.sides, *self.roots, "--force")):
            self.assertEqual(run(*args)[0], 2)
        for args in (("baseline", *self.sides, *reversed(self.roots)), ("baseline", self.at + "/none", self.sides[1], *self.roots), ("baseline", "a\0b", self.sides[1], *self.roots)):
            status, out, err = run(*args)
            self.assertEqual((status, out), (1, ""))
            self.assertRegex(err, r"\Arelocate: [^\n]+\n\Z")
            self.assertNotIn(self.at, err)


class PlatformTest(unittest.TestCase):
    def test_only_the_mac(self):
        for system, machine in (("Linux", "arm64"), ("Darwin", "x86_64")):
            with mock.patch.object(relocate.platform, "system", lambda: system), mock.patch.object(relocate.platform, "machine", lambda: machine):
                with self.assertRaisesRegex(compare.Mismatch, "only macOS"):
                    relocate.capture("installed", "/a/b/wt", "/a/c")
                with contextlib.redirect_stderr(io.StringIO()) as err:
                    self.assertEqual(relocate.main(["baseline", "/a", "/b", "/c/d", "/e/f"]), 1)
                self.assertIn("only macOS", err.getvalue())

    @unittest.skipUnless(sys.platform == "darwin", "asks the Mac for the path of a directory")
    def test_physical(self):
        with tempfile.TemporaryDirectory() as at:
            at = os.path.realpath(at)
            os.mkdir(at + "/Name")
            os.symlink(at + "/Name", at + "/link")
            for path in ("/Name", "/link"):
                self.assertEqual(relocate.physical(at + path), at + "/Name")
            if os.path.exists(at + "/name"):
                self.assertEqual(relocate.physical(at + "/name"), at + "/Name")
            if os.path.exists("/System/Volumes/Data" + at):
                self.assertEqual(relocate.physical("/System/Volumes/Data" + at + "/Name"), at + "/Name")


if __name__ == "__main__":
    unittest.main()
