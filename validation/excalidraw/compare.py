#!/usr/bin/env python3
"""Whether two private Excalidraw replays left the same files, a few recorded times and names aside.

usage: compare.py STAGE FIRST SECOND WORKTREE

STAGE is installed, build or tested. FIRST and SECOND are directories that `capture` wrote, one in each
replay. WORKTREE is the path at which both had their worktree. Prints what was compared as JSON, without
paths or values of the replays. Exit statuses are 0 when they match, 1 when they do not and 2 when the
arguments are wrong.

Two manifests must agree on every path, type, mode, link, size and digest. Only the files of FIELDS may
differ, and those only in the bytes of the named values: each is read whole, checked against its manifest,
and every other byte is compared as it is. A value must be valid and in its place even if both are equal.
See docs/excalidraw-local.md for where these values come from.

This says that two replays agree, not that either is right. Inputs, commands and outputs need their own pins.
"""
import collections
import datetime
import decimal
import hashlib
import json
import os
import re
import stat
import sys
import xml.etree.ElementTree

MANIFEST = "manifest"
FILES = "files"
MOST_BYTES = 16 << 20
LOCKFILE_SIZE, LOCKFILE_DIGEST = 508478, "f75e8c9576b006558f9d18a7e4210c25"
TESTS = {":packages/excalidraw/tests/%s.test.tsx" % name for name in ("pixelSnap", "scroll", "pan", "newLinearElementRender")}
LONGEST_MS = 900 * 1000  # A command may take 900 seconds.

# A value in a JSON file: what it is, and where its bytes are. An object is a dict of these, an array a list.
Value = collections.namedtuple("Value", "data start end")
Row = collections.namedtuple("Row", "kind mode payload")


class Mismatch(Exception):
    """The replays do not match, or the evidence does not allow to say so. Never quotes a file."""


def require(ok, what):
    if not ok:
        raise Mismatch(what)


# --- Reading files and manifests ---

def read(path, what, limit=None):
    """Read a regular file without following a final symlink or trusting a claimed size."""
    try:
        with open(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
            require(stat.S_ISREG(os.fstat(f.fileno()).st_mode), what + " is not a file")
            return f.read() if limit is None else f.read(limit + 1)
    except OSError:
        raise Mismatch(what + " cannot be read") from None


def parse_manifest(data):
    """{path: Row} of a manifest as docs/excalidraw-local.md describes it, in its order."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise Mismatch("a manifest is not UTF-8") from None
    require(text.endswith("\n"), "a manifest is empty or cut short")
    rows, last = {}, ()
    for line in text[:-1].split("\n"):
        found = re.fullmatch(r"([FDL]) (0o[0-7]{1,4}) ([^\t]+)\t([^\t]+)", line)
        require(found and not re.search(r"[\x00-\x08\x0b-\x1f\x7f]", line), "a manifest has a malformed row")
        kind, mode, payload, path = found.groups()
        require({"F": re.fullmatch(r"(0|[1-9][0-9]*) [0-9a-f]{64}", payload), "D": payload == "-", "L": True}[kind], "a manifest has a malformed row")
        parts = tuple(part.encode() for part in path.split("/"))
        require(not {b"", b".", b".."} & set(parts), "a manifest has a malformed path")
        # Byte order within each directory, and a directory just before what it holds. So none is there twice.
        require(parts > last, "a manifest is out of order")
        parent = path.rpartition("/")[0]
        require(not parent or parent in rows and rows[parent].kind == "D", "a manifest has a path outside its directories")
        rows[path], last = Row(kind, mode, payload), parts
    return rows


def manifest(tree):
    """The manifest of everything in `tree`. Refuses what a row cannot hold."""
    require(not os.path.islink(os.path.normpath(tree)), "the tree is a link")
    rows = []

    def add(directory, prefix):
        with os.scandir(os.fsencode(directory)) as entries:
            entries = sorted(entries, key=lambda e: e.name)
        for entry in entries:
            path, info = prefix + entry.name, entry.stat(follow_symlinks=False)
            if stat.S_ISLNK(info.st_mode):
                kind, payload = b"L", os.readlink(entry.path)
            elif stat.S_ISDIR(info.st_mode):
                kind, payload = b"D", b"-"
            else:
                require(stat.S_ISREG(info.st_mode), "the tree has something that is no file, directory or link")
                data = read(entry.path, "a file of the tree")
                kind, payload = b"F", b"%d %s" % (len(data), hashlib.sha256(data).hexdigest().encode())
            rows.append(b"%s 0o%o %s\t%s\n" % (kind, stat.S_IMODE(info.st_mode), payload, path))
            if kind == b"D":
                add(entry.path, path + b"/")

    add(tree, b"")
    data = b"".join(rows)
    require(len(parse_manifest(data)) == len(rows), "the tree has a name that a manifest cannot hold")
    return data


def capture(stage, tree, destination):
    """Records `tree` in the new directory `destination`, with the files that `compare` must read.

    Returns the SHA-256 of the manifest. Nothing in `tree` may change meanwhile, so `destination` is outside it.
    """
    inside = os.path.commonpath([os.path.realpath(tree), os.path.realpath(destination)]) == os.path.realpath(tree)
    require(not inside, "the evidence cannot be inside the tree")
    data = manifest(tree)
    rows = parse_manifest(data)
    os.mkdir(destination, 0o700)
    for path in FIELDS[stage]:
        at = os.path.join(destination, FILES, path)
        os.makedirs(os.path.dirname(at), 0o700, exist_ok=True)
        content = bound(rows, path, os.path.join(tree, path))
        with open(at, "xb") as f:
            f.write(content)
    with open(os.path.join(destination, MANIFEST), "xb") as f:
        f.write(data)
    return hashlib.sha256(data).hexdigest()


def bound(rows, path, at):
    """The bytes at `at`, if they are those that the manifest has for `path`."""
    require(path in rows and rows[path].kind == "F", path + " is missing")
    size = rows[path].payload.split(" ")[0]
    require(len(size) <= len(str(MOST_BYTES)) and int(size) <= MOST_BYTES, path + " is too large")
    data = read(at, path, int(size))
    require(rows[path].payload == "%d %s" % (len(data), hashlib.sha256(data).hexdigest()), path + " is not the file of its manifest")
    return data


# --- JSON, with the place of every value ---

SPACE = re.compile(r"[ \t\n\r]*")
STRING = re.compile(r'"((?:[^"\\\x00-\x1f]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*)"')
SCALAR = re.compile(r"(-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][-+]?[0-9]+)?)|true|false|null")


def parse_json(text):
    """The Value of a JSON text. Refuses what `json` lets pass: a key given twice, NaN and infinities."""
    def fail():
        raise Mismatch("malformed JSON")

    def skip(at):
        return SPACE.match(text, at).end()

    def string(at):
        found = STRING.match(text, at) or fail()
        return json.loads(found.group()), found.end()

    def value(at, depth):
        start = at = skip(at)
        opening = text[at:at + 1]
        if depth > 50:
            fail()
        if opening == '"':
            data, at = string(at)
        elif opening and opening in "{[":
            data, closing = ({}, "}") if opening == "{" else ([], "]")
            at = skip(at + 1)
            while text[at:at + 1] != closing:
                if data:
                    at = skip(at + 1) if text[at:at + 1] == "," else fail()
                if opening == "{":
                    key, at = string(at)
                    at = skip(at)
                    if key in data or text[at:at + 1] != ":":
                        fail()
                    data[key], at = value(at + 1, depth + 1)
                else:
                    item, at = value(at, depth + 1)
                    data.append(item)
                at = skip(at)
            at += 1
        else:
            found = SCALAR.match(text, at) or fail()
            if len(found.group()) > 400:  # More digits than any number here has, and than Python may convert.
                fail()
            data, at = json.loads(found.group()), found.end()
            if isinstance(data, float) and data in (float("inf"), float("-inf")):
                fail()
        return Value(data, start, at), at

    parsed, at = value(0, 0)
    if skip(at) != len(text):
        fail()
    return parsed


def member(value, *keys):
    """The value at `keys`, each the name of a member or the index of an item."""
    for key in keys:
        kind = dict if isinstance(key, str) else list
        require(isinstance(value.data, kind) and (key in value.data if kind is dict else key < len(value.data)), "an expected field is missing")
        value = value.data[key]
    return value


def equal(value, expected):
    """A bool is no number here, and 1.0 is not 1."""
    require(type(value.data) is type(expected) and value.data == expected, "a field does not have its expected value")


def keys(value, expected):
    require(isinstance(value.data, dict) and set(value.data) == set(expected), "an object does not have exactly its expected fields")


# --- The files that may differ. Each function returns {name: (start, end)} of the values that may ---

def modules(text, _):
    """When pnpm last pruned the packages."""
    root = parse_json(text)
    equal(member(root, "packageManager"), "pnpm@11.28.12")
    pruned = member(root, "prunedAt")
    raw = text[pruned.start:pruned.end]
    found = re.fullmatch(r'"([A-Z][a-z]{2}), ([0-9]{2}) ([A-Z][a-z]{2}) ([0-9]{4}) ([0-9]{2}):([0-9]{2}):([0-9]{2}) GMT"', raw)
    months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    require(found and found[3] in months, "prunedAt is not a time in GMT")
    when = moment(int(found[4]), months.index(found[3]) + 1, *map(int, found.group(2, 5, 6, 7)))
    require(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][when.weekday()] == found[1], "prunedAt has the wrong day of the week")
    return {"prunedAt": (pruned.start, pruned.end)}


def workspace(text, worktree):
    """When pnpm last checked the workspace, and the times of the one lockfile it checked."""
    root = parse_json(text)
    validation = member(root, "validation")
    lockfile = worktree + "/pnpm-lock.yaml"
    keys(member(validation, "files"), [lockfile])
    record = member(validation, "files", lockfile)
    keys(record, ["mtimeNs", "ctimeNs", "size", "digest"])
    equal(member(record, "size"), LOCKFILE_SIZE)
    equal(member(record, "digest"), LOCKFILE_DIGEST)
    equal(member(validation, "lockfile"), LOCKFILE_DIGEST)
    times = {
        "lastValidatedTimestamp": (member(root, "lastValidatedTimestamp"), 13),
        "validation.recordedAtNs": (member(validation, "recordedAtNs"), 19),
        "validation.files.mtimeNs": (member(record, "mtimeNs"), 19),
        "validation.files.ctimeNs": (member(record, "ctimeNs"), 19),
    }
    for name, (value, digits) in times.items():
        # Since 2001 and until 2286, a time in milliseconds has 13 digits and one in nanoseconds 19.
        require(re.fullmatch("[1-9][0-9]{%d}" % (digits - 1), text[value.start:value.end]), name + " is not a time")
    return {name: (value.start, value.end) for name, (value, _) in times.items()}


def results(text, _):
    """How long Vitest took for each of the four test files. Their order must be the same in both replays."""
    root = parse_json(text)
    keys(root, ["version", "results"])
    equal(member(root, "version"), "3.0.6")
    entries = member(root, "results")
    require(isinstance(entries.data, list) and len(entries.data) == len(TESTS), "the results are not those of the four test files")
    spans = {}
    for entry in entries.data:
        require(isinstance(entry.data, list) and len(entry.data) == 2 and isinstance(entry.data[0].data, str), "a result is malformed")
        name, result = entry.data
        keys(result, ["duration", "failed"])
        equal(member(result, "failed"), False)
        duration = member(result, "duration")
        # Compare the original decimal token. A float can round a negative to zero or a value
        # just over the command limit down to that limit.
        try:
            valid = type(duration.data) in (int, float) and 0 <= decimal.Decimal(text[duration.start:duration.end]) <= LONGEST_MS
        except decimal.InvalidOperation:
            valid = False
        require(valid, "a duration is not a number of milliseconds")
        spans[name.data] = duration.start, duration.end
    require(set(spans) == TESTS, "the results are not those of the four test files")
    return {"duration of " + name.rpartition("/")[2]: span for name, span in spans.items()}


def sitemap(text, _):
    """When the site was built, as the date of its one page."""
    # No comment, CDATA section or document type, in which a tag would not be one.
    found = re.findall(r"<lastmod>", text)
    require(len(found) == 1 and "<!" not in text and text.count("<?") == text.startswith("<?xml "), "the sitemap does not have exactly one plain lastmod")
    try:
        root = xml.etree.ElementTree.fromstring(text.encode("utf-8"))
    except (xml.etree.ElementTree.ParseError, LookupError, ValueError):
        raise Mismatch("the sitemap is not XML") from None
    space = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
    require(root.tag == space + "urlset" and len(root.findall(space + "url")) == 1, "the sitemap does not have exactly one page")
    dates = [e for e in root.iter() if e.tag.rpartition("}")[2].lower() == "lastmod"]
    require(len(dates) == 1 and dates == root.findall(space + "url/" + space + "lastmod"), "the sitemap does not have exactly one plain lastmod")
    start = text.index("<lastmod>") + len("<lastmod>")
    date = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})\.[0-9]{3}Z(?=</lastmod>)").match(text, start)
    require(date, "lastmod is not a time in UTC")
    moment(*map(int, date.groups()))
    return {"lastmod": (start, date.end())}


def source_map(text, _):
    """The random name of the directory in which Workbox wrote the service worker before bundling it."""
    root = parse_json(text)
    equal(member(root, "version"), 3)
    first = member(root, "sources", 0)
    found = re.fullmatch(r'"\.\./\.\./tmp/([0-9a-f]{32})/sw\.js"', text[first.start:first.end])
    require(found, "the first source is not the temporary service worker")
    return {"directory in sources[0]": (first.start + found.start(1), first.start + found.end(1))}


def moment(*parts):
    try:
        return datetime.datetime(*parts)
    except ValueError:
        raise Mismatch("a time does not exist") from None


INSTALLED = {"node_modules/.modules.yaml": modules, "node_modules/.pnpm-workspace-state-v1.json": workspace}
BUILD = {"sitemap.xml": sitemap, "sw.js.map": source_map}
FIELDS = {
    "installed": INSTALLED,
    "build": BUILD,
    "tested": {**INSTALLED, **{"excalidraw-app/build/" + path: check for path, check in BUILD.items()}, "node_modules/.vite/results.json": results},
}


# --- Comparing ---

def split(data, check, worktree):
    """The bytes outside the values that may differ, piece by piece, and those values by name."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise Mismatch("not UTF-8") from None
    fixed, values, last = [], {}, 0
    for name, (start, end) in sorted(check(text, worktree).items(), key=lambda item: item[1]):
        require(last <= start < end, "two values overlap")
        fixed.append(text[last:start])
        values[name], last = text[start:end], end
    return fixed + [text[last:]], values


def compare(stage, first, second, worktree):
    """Compares two captures. Returns what was compared, or raises Mismatch."""
    require(stage in FIELDS, "no such stage")
    require(os.path.isabs(worktree) and os.path.normpath(worktree) == worktree, "the worktree needs its absolute path")
    sides = [os.path.realpath(path) for path in (first, second)]
    require(sides[0] != sides[1], "a replay cannot be compared with itself")
    data = [read(os.path.join(side, MANIFEST), "a manifest") for side in sides]
    rows = [parse_manifest(d) for d in data]
    differ = sum(rows[0].get(path) != rows[1].get(path) for path in rows[0].keys() | rows[1].keys() if path not in FIELDS[stage])
    require(not differ, "%d entries differ that may not" % differ)
    files = {}
    for path, check in FIELDS[stage].items():
        parts = [split_file(r, path, side, check, worktree) for r, side in zip(rows, sides)]
        require(rows[0][path].mode == rows[1][path].mode, path + " has another mode")
        require(parts[0][0] == parts[1][0] and list(parts[0][1]) == list(parts[1][1]), path + " differs outside the values that may")
        files[path] = {name: "same" if value == parts[1][1][name] else "differs" for name, value in parts[0][1].items()}
    return {"stage": stage, "entries": len(rows[0]), "manifests": [hashlib.sha256(d).hexdigest() for d in data], "files": files}


def split_file(rows, path, side, check, worktree):
    at = os.path.join(side, FILES, path)
    parent = os.path.dirname(at)
    require(os.path.realpath(parent) == parent, path + " has a linked parent")
    content = bound(rows, path, at)
    try:
        return split(content, check, worktree)
    except Mismatch as e:
        raise Mismatch("%s: %s" % (path, e)) from None


def main(args):
    if len(args) != 4 or args[0] not in FIELDS:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        print(json.dumps(compare(*args), indent=2))
    except Mismatch as e:
        print("compare: %s" % e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
