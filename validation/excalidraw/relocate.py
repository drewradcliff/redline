#!/usr/bin/env python3
"""Whether two private Excalidraw replays in different places left the same files.

usage: relocate.py TRACK FIRST SECOND FIRST_ROOT SECOND_ROOT

TRACK is baseline or app. FIRST and SECOND each hold what `capture` wrote for one replay, as
TRACK-installed, TRACK-build and TRACK-tested. The roots are where the launcher put each replay: a root holds
`wt`, `repo` and `store`. Prints hashes as JSON. Exit statuses are as in compare.py, which is for replays at
one path. Only for the offline replay of docs/excalidraw-local.md on macOS ARM64.

Here both replays must have the one tree that PINS has for the track and stage, in its canonical form:

- The values that compare.py lets differ are checked as there. Each is then replaced with a byte SOH.
- The root is replaced with a byte NUL, only in the places of SLOTS and only as often as it says.
- One source in the map of the main script is a relative path up to `/`, so it has one `../` for each directory
  above. That source must be exactly the path from this root. It is then spelled as in the replays of PINS.
- Each of these files then has the size and SHA-256 of its canonical bytes in the manifest. Every other row
  stays as it is. PINS has the SHA-256 of that manifest.

Neither of these bytes may be in a file before. So a file has a canonical form only if it has exactly its root and values
in those places, and a change is refused even if both replays have it.
"""
import fcntl
import hashlib
import json
import os
import platform
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compare
from compare import Mismatch, require

BUILD = "excalidraw-app/build/"
GIT = ".git"
LAUNCHER, LAUNCHERS = re.compile(r"(?:.*/)?node_modules/\.bin/[^/]+"), 250
ORIGIN = "origin"

# How often a file has the root, and what is around it there.
SLOTS = {
    GIT: (1, r"(?<=\Agitdir: )%s(?=/repo/\.git/worktrees/wt\n\Z)"),
    "node_modules/.modules.yaml": (1, r'(?<="storeDir": ")%s(?=/store/v11")'),
    "node_modules/.pnpm-workspace-state-v1.json": (15, r'(?<=")%s(?=/wt(?:/[^"\n]+)?": \{|/store/v11")'),
    BUILD + "sw.js.map": (10, r"(?<= from ')%s(?=/wt/node_modules/\.pnpm/workbox-[^'\n]+\.mjs')"),
}
# The map of the main script of each track. Its name has a hash of the script, so it is another for each.
INDEX = {"baseline": "assets/index-CGHvoZ1r.js.map", "app": "assets/index-SVXNe0il.js.map"}
INDEX_AT = {"installed": {}, "build": INDEX, "tested": {track: BUILD + path for track, path in INDEX.items()}}
# Everything before `sources[10]`, from the first byte on, and then that source. Nothing there is escaped, so the
# source is the eleventh string of the array and the bytes are its value.
INDEX_SOURCE = re.compile(rb'\A\{"version":3,"mappings":"[^"\\]*","names":\[(?:"[^"\\]*"(?:,"[^"\\]*")*)?\],"ignoreList":\[[0-9,]*\],"sources":\[(?:"[^"\\]*",){10}"([^"\\]*)"[],]')
PLUGIN = "@vite-plugin-pwa/virtual:pwa-register"
PINNED_SOURCE = "../" * 8 + PLUGIN

LAUNCHER_SLOTS = 7, r"(?m)(?:(?<=export NODE_PATH=')|(?<=:)|(?<=^# cmd-shim-target=))%s(?=/wt/)"

# From two replays of each track on 2027-01-02. The edit comes after the installation, so that has one pin.
INSTALLED_PIN = "59ff5adbe6d290b797771048d44457320a82eb36cf777df4804f85b0defe5dc9"
PINS = {
    "baseline": {
        "installed": INSTALLED_PIN,
        "build": "28ed5ea890e329b721d27435b697bfa2c39c62ca31591fcd151eefd4cc19762a",
        "tested": "15a6645ad478c39b30188fdf3636b27284e5a3941a36f03c2ba48ca61299a66e",
    },
    "app": {
        "installed": INSTALLED_PIN,
        "build": "9d849f8992c585ff49a67472bb17450dab7d44a969d4b152348361e31ede0b6d",
        "tested": "c35532138d14ac60bac812f1420c7926c4e1d289b8f08121775a575ff3a74897",
    },
}


# --- Roots ---

def check_root(root):
    """A root that no launcher or pnpm would have to quote, and that has one spelling."""
    require(re.fullmatch(r"(/[A-Za-z0-9._-]+){2,}", root) and not {".", ".."} & set(root.split("/")), "a root is not a plain absolute path")


def physical(directory):
    """The one path of a directory, also if it was reached by a link, a firmlink or in another case."""
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        return os.fsdecode(fcntl.fcntl(fd, fcntl.F_GETPATH, bytes(1024)).split(b"\0")[0])
    finally:
        os.close(fd)


def origin(worktree):
    """Where a worktree is, and which directory it is. A new one at the same path is another."""
    info = os.lstat(worktree)
    return ("%s\n%d %d\n" % (worktree, info.st_dev, info.st_ino)).encode()


def supported():
    require(platform.system() == "Darwin" and platform.machine() == "arm64", "only macOS on ARM64")


# --- Recording ---

def capture(stage, tree, destination):
    """`compare.capture`, and with it what `compare_roots` needs. Writes nothing below the root.

    The root comes from `tree` itself: ROOT/wt, or ROOT/wt/excalidraw-app/build for the build.
    """
    supported()
    require(stage in compare.FIELDS, "no such stage")
    suffix = "/wt" + ("/" + BUILD[:-1] if stage == "build" else "")
    require(tree.endswith(suffix), "the tree is not where its stage has it")
    root = tree[:-len(suffix)]
    check_root(root)
    require(physical(tree) == tree, "the tree was not reached by its own path")
    above = os.path.dirname(os.path.realpath(destination))
    while above != os.path.dirname(above):
        require(not os.path.samefile(above, root), "the evidence cannot be below the root")
        above = os.path.dirname(above)
    worktree = root + "/wt"
    before = origin(worktree)
    require(compare.read(worktree + "/" + GIT, GIT, 4096) == b"gitdir: %s/repo/.git/worktrees/wt\n" % root.encode(), "the worktree belongs to another repository")
    digest = compare.capture(stage, tree, destination)
    rows = compare.parse_manifest(compare.read(os.path.join(destination, compare.MANIFEST), "a manifest"))
    require(stage == "installed" or sum(path in rows for path in INDEX_AT[stage].values()) == 1, "the build does not have one known index map")
    for path in rows:
        if special(stage, path) and path not in compare.FIELDS[stage]:
            at = os.path.join(destination, compare.FILES, path)
            os.makedirs(os.path.dirname(at), 0o700, exist_ok=True)
            write(at, compare.bound(rows, path, os.path.join(tree, path)))
    require(origin(worktree) == before, "the worktree was replaced meanwhile")
    write(os.path.join(destination, ORIGIN), before)  # Last, so a capture that failed has none.
    return digest


def write(at, data):
    with open(at, "xb") as f:
        f.write(data)


def special(stage, path, track=None):
    """Whether `path` has a canonical form other than its own bytes, in this track or in any."""
    index = INDEX_AT[stage]
    return path in compare.FIELDS[stage] or path in (index.values() if track is None else (index.get(track),)) or stage != "build" and (path == GIT or LAUNCHER.fullmatch(path) is not None)


# --- Comparing ---

def mark_root(path, text, root):
    """`text` with NUL for the root in its known places. It must be in all of them and nowhere else."""
    count, around = LAUNCHER_SLOTS if LAUNCHER.fullmatch(path) else SLOTS[path]
    slot = re.compile(around % re.escape(root))
    found = [match.span() for match in slot.finditer(text)]
    require(len(found) == count, "the root is not in its known places")
    if path == BUILD + "sw.js.map":
        # JSON allows no SOH. Any other byte of that length leaves every place where it is.
        source = compare.member(compare.parse_json(text.replace("\1", "0")), "sourcesContent", 0)
        require(all(source.start < start and end < source.end for start, end in found), "the root is not in the source of the service worker")
    marked = slot.sub("\0", text)
    require(root not in marked, "the root is also in another place")
    return marked


def pin_index_source(data, root):
    """The index map with the source that depends on how deep the root is as in the pinned replays."""
    expected = os.path.relpath("/" + PLUGIN, root + "/wt/" + BUILD + "assets").encode()
    found = INDEX_SOURCE.match(data)
    require(found and found[1] == expected and data.count(b'"%s"' % expected) == 1, "the eleventh source is not the one of this root")
    return data[:found.start(1)] + PINNED_SOURCE.encode() + data[found.end(1):]


def canonical_file(stage, path, data, root):
    require(b"\0" not in data and b"\1" not in data, "a file has a reserved byte")
    if path in INDEX_AT[stage].values():
        return pin_index_source(data, root)
    full = BUILD + path if stage == "build" else path
    if path in compare.FIELDS[stage]:
        text = "\1".join(compare.split(data, compare.FIELDS[stage][path], root + "/wt")[0])
    else:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise Mismatch("not UTF-8") from None
    return (mark_root(full, text, root) if full in SLOTS or LAUNCHER.fullmatch(full) else text).encode("utf-8")


def canonical(track, stage, rows, directory, root):
    """The SHA-256 of the canonical manifest of a capture."""
    require(stage == "installed" or INDEX_AT[stage][track] in rows, "%s: the index map of this track is missing" % stage)
    require(stage == "build" or sum(LAUNCHER.fullmatch(path) is not None for path in rows) == LAUNCHERS, "there are not %d launchers" % LAUNCHERS)
    lines = []
    for path, row in rows.items():
        payload = row.payload
        if special(stage, path, track):
            at = os.path.join(directory, compare.FILES, path)
            what = "a launcher" if LAUNCHER.fullmatch(path) else path
            require(os.path.realpath(os.path.dirname(at)) == os.path.dirname(at), what + " has a linked parent")
            try:
                data = canonical_file(stage, path, compare.bound(rows, path, at), root)
            except Mismatch as e:
                raise Mismatch("a launcher is not as its manifest and root say" if what == "a launcher" else "%s: %s" % (path, e)) from None
            payload = "%d %s" % (len(data), hashlib.sha256(data).hexdigest())
        lines.append("%s %s %s\t%s\n" % (row.kind, row.mode, payload, path))
    return hashlib.sha256("".join(lines).encode("utf-8")).hexdigest()


def check_replay(track, at, root):
    """One replay against the pins. Returns the hashes of its manifests and its origin."""
    trees, hashes, origins = {}, {}, set()
    for stage in compare.FIELDS:
        directory = os.path.join(at, "%s-%s" % (track, stage))
        require(os.path.realpath(directory) == directory, "a capture is linked")
        data = compare.read(os.path.join(directory, compare.MANIFEST), "a manifest")
        trees[stage], hashes[stage] = compare.parse_manifest(data), hashlib.sha256(data).hexdigest()
        origins.add(compare.read(os.path.join(directory, ORIGIN), "an origin", 4096))
        require(canonical(track, stage, trees[stage], directory, root) == PINS[track][stage], "%s: not the pinned tree of this track" % stage)
    require(len(origins) == 1, "the stages are of different worktrees")
    where = origins.pop()
    identity = re.fullmatch(rb"%s/wt\n(0|[1-9][0-9]{0,9}) ([1-9][0-9]{0,19})\n" % re.escape(root.encode()), where)
    require(identity and int(identity[1]) < 2**32 and int(identity[2]) < 2**64, "a capture is from another root or has an invalid identity")
    # The pins leave the values open. These tie the stages of one replay together by them.
    build = {path[len(BUILD):]: row for path, row in trees["tested"].items() if path.startswith(BUILD)}
    require(build == trees["build"], "the build is not the one in the tested tree")
    require(all(trees["tested"][path] == trees["installed"][path] for path in compare.INSTALLED), "the tested tree is from another installation")
    return hashes, (int(identity[1]), int(identity[2]))


def compare_roots(track, first, second, first_root, second_root):
    """Checks two replays. Returns what was compared, or raises Mismatch."""
    require(track in PINS, "no such track")
    roots = first_root, second_root
    for root in roots:
        check_root(root)
    # Without case, as the file system may not tell it apart.
    a, b = [root.casefold() + "/" for root in roots]
    require(not a.startswith(b) and not b.startswith(a), "the roots are the same or one is in the other")
    sides = [os.path.realpath(path) for path in (first, second)]
    require(sides[0] != sides[1], "a replay cannot be compared with itself")
    found = [check_replay(track, side, root) for side, root in zip(sides, roots)]
    require(found[0][1] != found[1][1], "both captures are of one worktree")
    return {"track": track, "stages": {stage: {"canonical": PINS[track][stage], "manifests": [hashes[stage] for hashes, _ in found]} for stage in compare.FIELDS}}


def main(args):
    if len(args) != 5 or args[0] not in PINS:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        supported()
        print(json.dumps(compare_roots(*args), indent=2))
    except Mismatch as e:
        print("relocate: %s" % e, file=sys.stderr)
        return 1
    except Exception:  # Its text could have a path.
        print("relocate: the evidence cannot be read", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
