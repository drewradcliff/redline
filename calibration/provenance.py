"""Where a calibration result comes from: which commit, programs, tools and projects.

calibrate.py, known_errors.py and validation/timing.py load this with `calibrate.program`. It is never started by itself. A
Record is made before anything is measured. When everything has been measured, `finish` looks at every
file again and gives the record only if nothing differs. `write` then refuses a result that is not
whole. All of this happens outside the timed runs. docs/calibration.md says what is not covered.
"""
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import traceback

# The very module that measures, so that this uses its places and its way to start Git.
c = sys.modules["calibrate"]
v = c.program("validation/validate.py")

PROGRAMS = ("calibration/calibrate.py", "calibration/provenance.py", "validation/validate.py")
CONFIGURATION = ("calibration/references.json", "calibration/element-web.tsconfig.json", "calibration/expected/element-web.json", "calibration/expected/playwright.json")
# What counts the scripts that the tests load. Of held_out.py only its way to run tests is used.
COUNTING = ("calibration/loaded_scripts.py", "calibration/held_out.py", "calibration/outcomes-reporter.mjs", "calibration/node-outcomes-reporter.mjs", "calibration/script-texts.cjs", "calibration/source-map-comments.cjs", "calibration/expected/scripts.json")
# The same for results without sizes. Another program, now gone, noted only the scripts without a name.
COUNTING_UNSIZED = tuple(path for path in COUNTING if path not in ("calibration/script-texts.cjs", "calibration/source-map-comments.cjs")) + ("calibration/unnamed-scripts.cjs",)
# Every file of this repository that decides what is measured and how, for each kind of result.
# "counts" are the counts alone, which are compared and shown but not written.
MEASURING = {"calibration": PROGRAMS + CONFIGURATION + ("calibration/expected/generated.json",) + COUNTING, "known-errors": PROGRAMS + CONFIGURATION + ("calibration/known_errors.py",),
             "counts": PROGRAMS + CONFIGURATION[:2] + ("calibration/expected/generated.json",) + COUNTING, "part-c-times": PROGRAMS + CONFIGURATION[:2] + COUNTING + ("validation/timing.py",)}
# The rest is Redline itself.
REDLINE = ("src", "package.blood", "Makefile", "scripts")
BUILT_FROM = ("src", "package.blood", "Makefile")
BINARIES = ("build/redline", "build/generate-project")
STARTED = {"calibration": BINARIES, "known-errors": BINARIES[:1], "counts": BINARIES, "part-c-times": BINARIES}
BUILDING, BUILT = os.path.join("build", "building.json"), os.path.join("build", "built-from.json")
# The projects of each kind of result, in its order.
PROJECTS = {"calibration": ["element-web", "generated", "playwright"], "known-errors": ["element-web", "playwright"], "part-c-times": ["element-web", "generated"]}
ROLES = {"element-web": "primary", "generated": "candidate", "playwright": "second opinion"}
TOOLS = {"typescript": c.TYPESCRIPT, "node": c.NODE}
# What a package manager writes that depends on the place and time of the installation, as in
# held_out.py. A change to it is noticed, but the published digest leaves it out.
VARIES = {".bin", ".modules.yaml", ".pnpm-workspace-state-v1.json"}


def require(ok, what):
    if not ok:
        raise c.Stop(what)


# --- What is on the disk ----------------------------------------------------------------------------

def entry(path):
    """A file's permissions and digest, or a link's target. None for a directory."""
    mode = os.lstat(path).st_mode
    if stat.S_ISLNK(mode):
        return "link", "-> " + os.readlink(path)
    if stat.S_ISREG(mode):
        return stat.S_IMODE(mode), c.sha256_file(path)
    require(stat.S_ISDIR(mode), "neither a file, a link nor a directory: %s" % path)
    return None


def tree(home, what, skip=".git", installed=True):
    """{path: entry} of every file and link below HOME, but for the directory SKIP and, without
    INSTALLED, every node_modules."""
    def refuse(error):
        raise error
    found = {}
    try:
        require(os.path.isdir(home) and not os.path.islink(home), "%s is not a directory of its own" % what)
        for at, directories, names in os.walk(home, onerror=refuse):
            # A link in place of one of them is listed: it is not what belongs there.
            directories[:] = [d for d in directories if os.path.islink(os.path.join(at, d)) or os.path.relpath(os.path.join(at, d), home) != skip and (installed or d != "node_modules")]
            for name in directories + names:
                about = entry(os.path.join(at, name))
                if about:
                    found[os.path.relpath(os.path.join(at, name), home)] = about
    except OSError as e:
        raise c.Stop("%s cannot be read: %s" % (what, e.strerror))
    return found


def own_files(tops):
    """The same for these files and directories of this repository, with each as Git would record it."""
    out, root = {}, os.path.realpath(c.ROOT)
    for top in tops:
        at = os.path.join(c.ROOT, top)
        # What a link leads to could change unseen.
        require(os.path.realpath(at) == os.path.join(root, top), "Redline's files include a link: %s" % top)
        try:
            found = {os.path.join(top, name): about for name, about in tree(at, top, skip=None).items()} if os.path.isdir(at) else {top: entry(at)} if os.path.lexists(at) else {}
            for name, about in found.items():
                require(about[0] != "link", "Redline's files include a link: %s" % name)
                out[name] = about + (c.on_disk(os.path.join(c.ROOT, name)),)
        except OSError as e:
            raise c.Stop("%s cannot be read: %s" % (top, e.strerror))
    return out


def digest(entries):
    """One hash for every file and link, as `redline.toolchain.digest` computes it for files alone."""
    return hashlib.sha256(b"".join(os.fsencode(about) + b"  " + name + b"\n" for name, about in sorted((os.fsencode(n), e[1]) for n, e in entries.items()))).hexdigest()


# --- Redline ----------------------------------------------------------------------------------------

def source(measuring, files):
    """The commit, and how FILES, the contents now, differ from it. Git's index is not asked: it can be
    told to overlook a change."""
    git = lambda *args: c.command(["git", "--no-replace-objects"] + list(args), c.ROOT).rstrip("\n")
    require(os.path.realpath(git("rev-parse", "--show-toplevel")) == os.path.realpath(c.ROOT), "this must run in a Git checkout of Redline")
    commit, tops = git("rev-parse", "HEAD"), measuring + REDLINE
    committed = set(c.committed(c.ROOT, commit, *tops))
    changed = {line[3:] for line in c.unlike_commit(c.ROOT, commit, *tops)} | set(measuring) - committed
    # Only that there are some: nobody has seen their names yet, and a result is published.
    added = bool(set(files) - committed - set(measuring))
    return {"commit": commit, "source_tree": git("rev-parse", "HEAD:src"), "changed_files": bool(changed) or added, "changed": sorted(changed), "added_files": added}


def compiler():
    """The Blood compiler that the Makefile uses. BLOOD is what `make` gives it."""
    default = re.search(r"^BLOOD \?= (\S+)$", v.text_of(os.path.join(c.ROOT, "Makefile")) or "", re.M)
    require(default, "the Makefile does not name a compiler")
    used, pinned = os.environ.get("BLOOD") or default.group(1), re.search(r"blood-(\d+\.\d+\.\d+)/", default.group(1))
    path = os.path.join(c.ROOT, used) if "/" in used else shutil.which(used)
    return {"version": pinned.group(1) if pinned and used == default.group(1) else None, "sha256": c.sha256_file(path) if path and os.path.isfile(path) else None, "overridden": used != default.group(1)}


def ingredients():
    return {"sources_sha256": digest(own_files(BUILT_FROM)), "compiler": compiler()}


def save(path, value):
    os.makedirs(os.path.join(c.ROOT, "build"), exist_ok=True)
    c.replace_file(os.path.join(c.ROOT, path), json.dumps(value).encode("ascii"))


def saved(path):
    try:
        with open(os.path.join(c.ROOT, path), "rb") as f:
            return v.parse(f.read())
    except (OSError, ValueError):
        raise c.Stop("cannot read %s: use `make calibrate`" % path)


def building():
    """Before the build, so that a source that changes during it is noticed."""
    save(BUILDING, ingredients())


def built():
    before = saved(BUILDING)
    os.remove(os.path.join(c.ROOT, BUILDING))
    require(before == ingredients(), "Redline's source or its compiler changed during the build")
    save(BUILT, dict(before, binaries={path: executable(path)[1] for path in BINARIES}))


def executable(path):
    try:
        about = entry(os.path.join(c.ROOT, path))
    except OSError:
        about = None
    require(about and about[0] != "link", "cannot read %s: use `make calibrate`" % path)
    return about


def build():
    """What the programs in build/ were made from, or None when nobody noted it: a plain `make build`
    does not, and removes an older note."""
    if not os.path.lexists(os.path.join(c.ROOT, BUILT)):
        return None
    note = saved(BUILT)
    wrong = v.mismatch(note, dict(BUILD, binaries={path: v.SHA256 for path in BINARIES}))
    require(not wrong, "%s is not whole: use `make calibrate`" % BUILT)
    require(note.pop("binaries") == {path: executable(path)[1] for path in BINARIES} and note["sources_sha256"] == digest(own_files(BUILT_FROM)),
            "build/redline was not built from Redline's present files: use `make calibrate`")
    return note


# --- The projects -----------------------------------------------------------------------------------

def without_comments(text):
    """A compiler configuration as plain JSON."""
    string = r'("(?:\\.|[^"\\])*")'
    text = re.sub(string + r"|//[^\n]*|/\*.*?\*/", lambda m: m.group(1) or " ", text, flags=re.S)
    return re.sub(string + r"|,(?=\s*[}\]])", lambda m: m.group(1) or "", text)


def configurations(home, path):
    """The configuration and every other one that it extends: together they are what the compiler uses."""
    out, todo = [], [os.path.normpath(path)]
    while todo:
        at = todo.pop(0)
        require(not at.startswith("..") and not os.path.isabs(at), "a compiler configuration is outside the project")
        if at in [found["path"] for found in out]:
            continue
        try:
            with open(os.path.join(home, at), "rb") as f:
                data = f.read()
            extends = json.loads(without_comments(data.decode("utf-8-sig"))).get("extends") or []
        except (OSError, ValueError, AttributeError):
            raise c.Stop("cannot read the compiler configuration %s" % at)
        out.append({"path": at, "sha256": hashlib.sha256(data).hexdigest()})
        for other in [extends] if isinstance(extends, str) else extends:
            # From a package it would be found by the compiler's own search, which this does not repeat.
            require(other.startswith("."), "the compiler configuration %s extends one that is not a file of the project" % at)
            todo.append(os.path.normpath(os.path.join(os.path.dirname(at), other + ("" if other.endswith(".json") else ".json"))))
    return out


def declared_roots(ref, home):
    """Where the pinned lockfile lets packages be installed: below each of the project's own packages."""
    with open(os.path.join(home, ref["lockfile"]), encoding="utf-8") as f:
        text = f.read()
    if ref["package_manager"] == "npm":
        own = [p for p in json.loads(text)["packages"] if "node_modules" not in p.split("/")]
    else:
        own, inside = [], False
        for line in text.splitlines():
            if line and not line[0].isspace():
                inside = line.startswith("importers:")
            found = re.match(r"  (['\"]?)([^\s'\"].*?)\1:(?: \{\})?$", line) if inside else None
            if found:
                own.append(found.group(2))
    return {os.path.normpath(os.path.join(p, "node_modules")) for p in own}


def root_of(path):
    """The outermost node_modules that a path is in, or None for one of the project's own files."""
    parts = path.split("/")
    return "/".join(parts[:parts.index("node_modules") + 1]) if "node_modules" in parts else None


def installed(ref, home, found):
    """What is installed, or a Stop if it is not all in its places. Nothing here says that these are the
    right packages: `require_pinned` does."""
    packages, inside = {p: about for p, about in found.items() if root_of(p)}, os.path.realpath(home) + os.sep
    roots = {root_of(p) for p in packages}
    require("node_modules" in roots and not roots & set(packages), "%s: node_modules is not a directory with packages" % ref["name"])
    extra = roots - declared_roots(ref, home)
    require(not extra, "%s: packages are installed where its lockfile has none: %s" % (ref["name"], ", ".join(sorted(extra)[:5])))
    for path, (kind, target) in packages.items():
        if kind == "link":
            real = os.path.realpath(os.path.join(home, path)) + os.sep
            require(not os.path.isabs(target[3:]) and real.startswith(inside) and not real.startswith(inside + ".git" + os.sep), "%s: %s leads out of the project" % (ref["name"], path))
    return {"roots": sorted(roots), "files": sum(kind != "link" for kind, _ in packages.values()), "links": sum(kind == "link" for kind, _ in packages.values()), "sha256": digest(identity(found))}


def identity(found):
    """The installed files and links that are the same after every installation of the same packages."""
    return {p: about for p, about in found.items() if root_of(p) and not VARIES & set(p.split("/"))}


def require_pinned(ref, about):
    """What `installed` found, if it is what references.json pins for this platform. The pin was made from
    installations of its own, so neither this one nor its stamp vouches for itself."""
    platform, sha256 = c.pinned_packages(ref)
    require(about["sha256"] == sha256, "%s: the installed packages are not the pinned ones for %s: got %s, want %s. Delete .toolchain/calibration/%s* to install them again" % (ref["name"], platform, about["sha256"], sha256, ref["name"]))
    return dict(about, basis="pinned", platform=platform)


def reference(ref, pins):
    """Every file of an installed reference, and what identifies it. Unlike `calibrate.check_reference`
    this changes nothing, so it cannot repair what it should report."""
    name, home = ref["name"], os.path.join(c.STATE, ref["name"])
    again = "delete .toolchain/calibration/%s*" % name
    found = tree(home, name)
    try:
        with open(home + ".installed.json", "rb") as f:
            stamp = json.loads(f.read().decode("utf-8"))
    except (OSError, ValueError):
        stamp = None
    require(stamp == json.loads(json.dumps(c.installation(ref, pins["package_managers"]))), "%s was not installed as references.json says now: %s" % (name, again))
    require(c.command(["git", "--no-replace-objects", "rev-parse", "HEAD"], home).strip() == ref["commit"] and not c.unlike_commit(home, ref["commit"]), "%s has changed files: %s" % (name, again))
    require(found.get(ref["lockfile"], (None, None))[1] == ref["lockfile_sha256"], "%s: the lockfile is not the pinned one" % name)
    own = {os.path.normpath(os.path.join(ref["directory"], ref["config"]))} if ref["config_from"] else set()
    for path in own:
        require(found.get(path, (None, None))[1] == c.sha256_file(os.path.join(c.HERE, ref["config_from"])), "%s: %s is not Redline's" % (name, path))
    extra = {p for p in found if not root_of(p)} - set(c.committed(home, ref["commit"])) - own
    require(not extra, "%s has files that are not in the pinned commit: %s: %s" % (name, ", ".join(sorted(extra)[:5]), again))
    return found, {"name": name, "commit": ref["commit"], "lockfile_sha256": ref["lockfile_sha256"], "packages_sha256": None,
                   "config": configurations(home, os.path.join(ref["directory"], ref["config"])), "installed": installed(ref, home, found), "corrections": None}


def generated_files(home, commit):
    """Every file of the generated project, whose own are exactly those of its commit."""
    repo = os.path.join(home, "repo")
    found = tree(home, "the generated project", skip=os.path.join("repo", ".git"))
    own = {p[len("repo/"):] for p in found if p.startswith("repo/")}
    require(not c.unlike_commit(repo, commit) and own == set(c.committed(repo, commit)), "the generated project is not what its commit holds")
    return found


# --- The record -------------------------------------------------------------------------------------

def unrecorded_programs(measuring):
    """Files of this repository that run here and are not among those whose digests are recorded."""
    root, known = os.path.realpath(c.ROOT), {os.path.realpath(os.path.join(c.ROOT, p)) for p in measuring}
    running = set()
    for module in list(sys.modules.values()):
        # A module can change its __file__, so where Python found it counts as well.
        spec = getattr(module, "__spec__", None)
        running |= {getattr(module, "__file__", None), spec.origin if spec and spec.has_location else None}
    running = {os.path.realpath(at) for at in running if isinstance(at, str)}
    return sorted(os.path.relpath(p, root) for p in running - known if p.startswith(root + os.sep))


def require_same(part, before, found):
    found = json.loads(json.dumps(found))  # As what was kept.
    before = json.loads(json.dumps(before))
    differing = sorted(p for p in set(before) | set(found) if before.get(p) != found.get(p))
    require(not differing, "not written: %s changed during the measurement: %s" % (part, ", ".join(differing[:5])))


def apart(work):
    """What WORK returns, from a process of its own that then ends. Two installations have over 100,000
    files, and holding their names would make this process 20 times as big. It starts everything that is
    measured, and on Linux a program's peak memory starts from that of the process that started it."""
    with tempfile.TemporaryFile() as out:
        child = os.fork()
        if not child:
            status = 1
            try:
                try:
                    said = {"done": work()}
                except c.Stop as e:
                    said = {"stop": str(e)}
                out.write(json.dumps(said).encode("ascii"))
                out.flush()
                status = 0
            except Exception:
                traceback.print_exc()
            finally:
                os._exit(status)
        require(os.waitpid(child, 0)[1] == 0, "the files could not be compared")
        out.seek(0)
        said = json.loads(out.read().decode("ascii"))
    require("stop" not in said, said.get("stop"))
    return said["done"]


def own_part(found):
    """Without the packages."""
    return {p: about for p, about in found.items() if not root_of(p)}


def references_of(kind, pins):
    """The references that this kind of result needs. The counts alone have no list, and need all."""
    return [ref for ref in pins["references"] if ref["name"] in PROJECTS.get(kind, [ref["name"]])]


class Record:
    def __init__(self, kind, settings):
        self.kind, self.settings, self.measuring, self.generated, self.corrections = kind, settings, MEASURING[kind], None, {}
        self.require_programs()
        references = references_of(kind, c.load("references.json"))
        for ref in references:
            c.pinned_packages(ref)
            c.check_reference(ref)  # Puts Redline's compiler configuration there.
        # {part: a file without a name}, for the processes that compare. Only they read these.
        self.kept = {part: tempfile.TemporaryFile() for part in ["everything", "generated"] + [ref["name"] for ref in references]}

        def first():
            parts, facts = self.look()
            self.keep("everything", parts)
            for ref in references:
                self.keep(ref["name"], own_part(parts[ref["name"]]))
            return facts
        self.facts = apart(first)
        for path in self.measuring:
            if path.endswith(".py"):
                ran = sys.modules[os.path.basename(path)[:-len(".py")]].RAN_SHA256
                require(ran == self.facts["files"][path], "%s changed while it was loaded" % path)

    def keep(self, part, found):
        self.kept[part].write(json.dumps(found).encode("ascii"))
        self.kept[part].flush()

    def known(self, part):
        self.kept[part].seek(0)
        return json.loads(self.kept[part].read().decode("ascii"))

    def require_programs(self):
        found = unrecorded_programs(self.measuring)
        require(not found, "not written: a program runs that is not recorded: %s" % ", ".join(found))

    def look(self):
        """Everything that must not change, as {part: {path: contents}}, and the facts for the result."""
        own, pins = own_files(self.measuring + REDLINE), c.load("references.json")
        missing = [p for p in self.measuring if p not in own]
        require(not missing, "missing: %s" % ", ".join(missing))
        parts = {"Redline's files": own, "build": {path: executable(path) for path in STARTED[self.kind]}}
        tools = {name: tree(at, os.path.basename(at)) for name, at in TOOLS.items()}
        parts.update({os.path.basename(TOOLS[name]): found for name, found in tools.items()})
        require("lib/tsc" in tools["typescript"], "TypeScript is not installed: use `make tools`")
        projects = []
        for ref in references_of(self.kind, pins):
            parts[ref["name"]], about = reference(ref, pins)
            about["installed"] = require_pinned(ref, about["installed"])
            projects.append(about)
        return parts, {
            "source": source(self.measuring, own), "build": build(), "files": {path: own[path][1] for path in self.measuring},
            "executables": dict({path: parts["build"][path][1] for path in STARTED[self.kind]}, **{"typescript/lib/tsc": tools["typescript"]["lib/tsc"][1]}),
            "tools": {name: {"version": os.path.basename(at).split("-", 1)[1], "sha256": digest(tools[name])} for name, at in TOOLS.items()}, "projects": projects}

    def require_state(self, ref, edits=None):
        """The reference's own files are as they were at first, but for EDITS, {path: text}. Restoring them
        would hide any other change."""
        def compare():
            home, before = os.path.join(c.STATE, ref["name"]), self.known(ref["name"])
            found = tree(home, ref["name"], installed=False)
            for path, text in (edits or {}).items():
                path = os.path.relpath(path, home)
                before[path] = (before.get(path, found.get(path, (None,)))[0], hashlib.sha256(text.encode("utf-8")).hexdigest())
            require_same(ref["name"], before, found)
        apart(compare)

    def note_corrections(self, ref, edits):
        home = os.path.join(c.STATE, ref["name"])
        edits = {os.path.relpath(path, home): (None, hashlib.sha256(text.encode("utf-8")).hexdigest()) for path, text in edits.items()}
        self.corrections[ref["name"]] = {"files": sorted(edits), "sha256": digest(edits)}

    def note_generated(self, home, report):
        self.generated = {"name": "generated", "commit": report["commit"], "lockfile_sha256": None, "packages_sha256": report["packages_sha256"],
                          "config": configurations(home, os.path.join("repo", c.GENERATED["config"])), "installed": None, "corrections": None}
        apart(lambda: self.keep("generated", generated_files(home, self.generated["commit"])))

    def require_generated(self, home):
        apart(lambda: require_same("the generated project", self.known("generated"), generated_files(home, self.generated["commit"])))

    def finish(self):
        """What the result says about its origin, once everything is as it was."""
        self.require_programs()  # Again, because measuring can load more.

        def last():
            after, facts = self.look()
            for part, before in self.known("everything").items():
                require_same(part, before, after[part])
            return facts
        facts = apart(last)
        require(facts == self.facts, "not written: Redline's commit or its build changed during the measurement")
        for path, sha256 in facts["files"].items():
            # The configuration is copied, and `reference` compares the copy.
            if path.endswith(".json") and path != "calibration/element-web.tsconfig.json":
                require(c.READ.get(path) == {sha256}, "not written: %s is not what was used" % path)
        projects = [dict(p, corrections=self.corrections.get(p["name"])) for p in facts["projects"]]
        if self.generated:
            projects.insert(1, self.generated)  # In the order of the result.
        return dict(facts, projects=projects, settings=self.settings)


# --- What a result may hold -------------------------------------------------------------------------

PATH = re.compile(r"(?!.*\.\.)[A-Za-z0-9_@.-]+(/[A-Za-z0-9_@.-]+)*")
ARGUMENT = re.compile(r"[A-Za-z0-9.-]+")
# Some processors have a slash in their name.
HOST = dict(v.HOST, cpu_model=v.Maybe(re.compile(r"[A-Za-z0-9 .,:;()@+_%'*=/-]{0,160}")))
BUILD = {"sources_sha256": v.SHA256, "compiler": {"version": v.Maybe(v.WORDS), "sha256": v.Maybe(v.SHA256), "overridden": v.BOOLEAN}}
# What a result says about the installed packages. The older kind was never compared with a pin.
INSTALLED = {"roots": [PATH], "files": v.WHOLE, "links": v.WHOLE, "sha256": v.SHA256}
OBSERVED = dict(INSTALLED, basis=re.compile("observed"))
PINNED = dict(INSTALLED, basis=re.compile("pinned"), platform=re.compile("|".join(c.PLATFORMS)))
PROVENANCE = {
    "source": {"commit": v.GIT_ID, "source_tree": v.GIT_ID, "changed_files": v.BOOLEAN, "changed": [PATH], "added_files": v.BOOLEAN}, "build": v.Maybe(BUILD),
    "tools": {name: {"version": v.WORDS, "sha256": v.SHA256} for name in TOOLS},
    "settings": {"allow_busy": v.BOOLEAN, "rounds": v.WHOLE, "warmup_rounds": v.WHOLE, "generations": v.Maybe(v.WHOLE), "timeout_s": v.WHOLE, "quiet_wait_s": v.WHOLE,
                 "arguments": [ARGUMENT], "variants": [{"kind": v.WORDS, "arguments": [ARGUMENT]}]},
}
PROJECT = {"name": v.WORDS, "commit": v.GIT_ID, "lockfile_sha256": v.Maybe(v.SHA256), "packages_sha256": v.Maybe(v.SHA256), "config": [{"path": PATH, "sha256": v.SHA256}],
           "corrections": v.Maybe({"files": [PATH], "sha256": v.SHA256})}
SAMPLE = {"wall_ns": v.WHOLE, "user_cpu_ns": v.WHOLE, "system_cpu_ns": v.WHOLE, "peak_rss_bytes": v.Maybe(v.WHOLE), "exit_status": v.WHOLE}
STATISTICS = {"count": v.WHOLE, "median": v.NUMBER, "min": v.NUMBER, "max": v.NUMBER, "mad": v.NUMBER}
SPREAD = {"median": v.WHOLE, "p90": v.WHOLE, "p99": v.WHOLE, "max": v.WHOLE, "distribution": [[v.WHOLE]]}
COMMON = {"date": re.compile(r"\d{4}-\d\d-\d\d"), "host": HOST, "typescript": v.WORDS, "node": v.WORDS, "python": v.WORDS, "load_average_at_start": v.NUMBER}
PER_LINE = ("cpu_ns", "live_heap_bytes", "peak_rss_bytes")
COUNTS = ("files", "lines", "symbols", "types", "instantiations")
ORIGINS = ("own_source", "own_tests", "own_declarations_and_json", "dependency_declarations", "dependency_source", "typescript_libraries")
CALIBRATION = dict(COMMON, **{
    "schema": re.compile("|".join(map(re.escape, (c.SCHEMA, c.UNPAIRED_SCHEMA, c.UNSIZED_SCHEMA, c.UNCOUNTED_SCHEMA, c.OBSERVED_SCHEMA)))), "runs_per_kind": v.WHOLE, "load_average_at_end": v.NUMBER, "warnings": [re.compile("|".join(map(re.escape, (c.BUSY, c.LOW_POWER))))],
    "generator": {"commit": v.GIT_ID, "packages_sha256": v.SHA256, "expected": v.BOOLEAN, "files": v.WHOLE, "bytes": v.WHOLE, "shape": {k: v.WHOLE for k in ("sources", "tests", "packages", "declaration_lines", "library_modules", "seed")},
                  "runs": [dict(SAMPLE, kind=re.compile("generate"))], "cpu_ns": STATISTICS, "wall_ns": STATISTICS, "peak_rss_bytes": v.Maybe(STATISTICS)},
    "projects": [{
        "name": v.WORDS, "role": v.WORDS, "repository": v.Maybe(re.compile(r"https://[a-z0-9.-]+(/[A-Za-z0-9_.-]+)+")), "version": v.Maybe(v.WORDS), "commit": v.GIT_ID, "lockfile_sha256": v.Maybe(v.SHA256), "known_errors": v.WHOLE,
        "complexity": dict({k: v.WHOLE for k in COUNTS}, inputs_sha256=v.SHA256, types_per_1000_lines=v.NUMBER, instantiations_per_1000_lines=v.NUMBER, files_by_origin={k: v.WHOLE for k in ORIGINS}, lines_by_origin={k: v.WHOLE for k in ORIGINS}),
        "topology": dict({k: v.WHOLE for k in ("files", "source_files", "test_files", "imports_total", "largest_cycle_files", "longest_chain")}, graph_sha256=v.SHA256,
                         affected_median_percent=v.NUMBER, files_in_cycles_percent=v.NUMBER, **{k: SPREAD for k in ("imports_per_source_file", "importers_per_source_file", "affected_by_changing_a_source_file")}),
        "cost": {"cpu_ns": STATISTICS, "wall_ns": STATISTICS, "peak_rss_bytes": v.Maybe(STATISTICS), "live_heap_bytes": STATISTICS, "check_ns": STATISTICS, "median_per_1000_lines": {k: v.Maybe(v.NUMBER) for k in PER_LINE}},
    }],
})


def origin_problem(result, kind, observed, counting=COUNTING):
    """Why a result does not say where it comes from, or None. OBSERVED: it is of the older kind, whose
    packages were not compared with a pin. COUNTING: what counted scripts for this schema."""
    files = {path: v.SHA256 for path in [p for p in MEASURING[kind] if p not in COUNTING] + [p for p in counting if kind == "calibration"]}
    projects = [dict(PROJECT, installed=v.Maybe(OBSERVED if observed else PINNED))]
    wrong = v.mismatch(result.get("provenance"), dict(PROVENANCE, files=files, projects=projects, executables={path: v.SHA256 for path in STARTED[kind] + ("typescript/lib/tsc",)}), "provenance")
    if wrong:
        return wrong
    origin = result["provenance"]
    said = origin["source"]
    if said["changed_files"] != (bool(said["changed"]) or said["added_files"]):
        return "it names changed files and calls the source unchanged, or the other way round"
    if any(p not in files and p.split("/")[0] not in REDLINE for p in said["changed"]):
        return "it names a changed file that is not one of Redline's"
    if any(origin["tools"][name]["version"] != result[name] for name in TOOLS):
        return "the tools are not those of the record"
    if not [p["name"] for p in origin["projects"]] == [p["name"] for p in result["projects"]] == PROJECTS[kind]:
        return "the projects are not the intended ones in their order"
    build_ = origin["build"]
    if build_ and build_["compiler"]["overridden"] and build_["compiler"]["version"]:
        return "it names a version for a compiler that is not the pinned one"
    for p in origin["projects"]:
        if p["installed"] and ("node_modules" not in p["installed"]["roots"] or p["installed"]["roots"] != sorted(set(p["installed"]["roots"])) or any(not root.endswith("node_modules") for root in p["installed"]["roots"]) or not p["installed"]["files"]):
            return "what is installed for %s is not recorded" % p["name"]
        if p["corrections"] and not p["corrections"]["files"]:
            return "no corrected file is recorded for %s" % p["name"]
        if not p["config"] or (p["name"] == "generated") == bool(p["installed"]) or bool(p["installed"]) != bool(p["lockfile_sha256"]) or bool(p["installed"]) == bool(p["packages_sha256"]) or (kind == "known-errors") != bool(p["corrections"]):
            return "what is recorded about %s is incomplete" % p["name"]
        if p["installed"] and not observed and c.PLATFORMS[p["installed"]["platform"]] != (result["host"]["os"], result["host"]["architecture"]):
            return "the packages of %s are those of another platform" % p["name"]
    return pins_problem(origin, observed)


def pins_problem(origin, observed):
    """The projects and their packages are the pinned ones, when the pins are still those that were used."""
    if origin["files"]["calibration/references.json"] != c.sha256_file(os.path.join(c.HERE, "references.json")):
        return None
    pinned = {ref["name"]: ref for ref in c.load("references.json")["references"]}
    if any((p["commit"], p["lockfile_sha256"]) != (pinned[p["name"]]["commit"], pinned[p["name"]]["lockfile_sha256"]) for p in origin["projects"] if p["name"] in pinned):
        return "a project is not the pinned one"
    for p in origin["projects"]:
        pins = pinned[p["name"]].get("installed_sha256") if p["name"] in pinned else None
        if pins and observed:
            return "it does not say that packages were pinned for %s" % p["name"]
        if p["name"] in pinned and not observed and (pins or {}).get(p["installed"]["platform"]) != p["installed"]["sha256"]:
            return "the packages of %s are not the pinned ones" % p["name"]
    return None


def shape_problem(p):
    """What is shown about a project's code but has no raw runs has to agree with itself."""
    code, graph = p["complexity"], p["topology"]
    if not all(code[k] for k in COUNTS) or (sum(code["files_by_origin"].values()), sum(code["lines_by_origin"].values())) != (code["files"], code["lines"]):
        return "the files do not add up"
    if (code["types_per_1000_lines"], code["instantiations_per_1000_lines"]) != (1000 * code["types"] / code["lines"], 1000 * code["instantiations"] / code["lines"]):
        return "the complexity does not follow from the counts"
    if not graph["source_files"] or graph["source_files"] + graph["test_files"] != graph["files"] or not graph["files_in_cycles_percent"] <= 100:
        return "the graph's files do not add up"
    for key in ("imports_per_source_file", "importers_per_source_file", "affected_by_changing_a_source_file"):
        if sum(count for _, count in graph[key]["distribution"]) != graph["source_files"] or graph[key] != json.loads(json.dumps(c.spread([value for value, count in graph[key]["distribution"] for _ in range(count)]))):
            return "%s does not follow from its distribution" % key
    if graph["affected_median_percent"] != 100 * graph["affected_by_changing_a_source_file"]["median"] / graph["files"]:
        return "the affected files do not follow from their distribution"
    return None


def calibration_problem(result):
    """Why a new calibration result is not whole or contradicts itself, or None. Derived figures have to
    follow from the raw runs."""
    if not isinstance(result, dict) or result.get("schema") not in (c.SCHEMA, c.UNPAIRED_SCHEMA, c.UNSIZED_SCHEMA, c.UNCOUNTED_SCHEMA, c.OBSERVED_SCHEMA):
        return "the schema is not %s" % c.SCHEMA
    paired = result["schema"] == c.SCHEMA
    sized = paired or result["schema"] == c.UNPAIRED_SCHEMA
    counted = sized or result["schema"] == c.UNSIZED_SCHEMA
    # What has its own check, or varies in a way that a specification cannot say.
    derived = ("provenance", "against_primary", "peak_against_primary", "generated_passes")
    apart_ = derived + ("part_c",) * counted
    try:
        plain = dict({k: x for k, x in result.items() if k not in apart_}, projects=[{k: x for k, x in p.items() if k != "runs"} for p in result["projects"]])
        for p in plain["projects"]:
            # Only the origins that a project has are there.
            p["complexity"] = dict(p["complexity"], **{k: dict({o: 0 for o in ORIGINS}, **p["complexity"][k]) for k in ("files_by_origin", "lines_by_origin")})
        wrong = v.mismatch(plain, CALIBRATION, "result") or origin_problem(result, "calibration", result["schema"] == c.OBSERVED_SCHEMA, COUNTING if sized else COUNTING_UNSIZED if counted else ())
        if wrong:
            return wrong
        settings = result["provenance"]["settings"]
        if settings != c.settings(settings["allow_busy"]) or result["runs_per_kind"] != settings["rounds"] or result["warnings"] != c.warnings_about(result["host"], settings["allow_busy"]):
            return "the settings are not those of the record"
        generator, turns = result["generator"], list(enumerate(c.turns(PROJECTS["calibration"])))
        for p, about in zip(result["projects"], result["provenance"]["projects"]):
            if (p["role"], p["commit"], p["lockfile_sha256"]) != (ROLES[p["name"]], about["commit"], about["lockfile_sha256"]) or p["name"] == "generated" and p["known_errors"]:
                return "%s is not the project of the record" % p["name"]
            more = dict.fromkeys(tuple(c.COUNTS.values()) + tuple(c.TIMES.values()), v.WHOLE)
            for run in p["runs"]:
                wrong = v.mismatch(run, dict(SAMPLE, kind=v.WORDS, warmup=v.BOOLEAN, order=v.WHOLE, **(more if run["kind"] == "diagnostics" else {})), "a run of %s" % p["name"])
                if wrong:
                    return wrong
                if run["kind"] == "diagnostics" and any(run[k] != p["complexity"][k] for k in COUNTS):
                    return "%s: a run counted differently" % p["name"]
                if run["exit_status"] != (c.WITH_ERRORS if p["known_errors"] else 0):
                    return "%s: a run did not exit as it should" % p["name"]
            if [(r["kind"], r["warmup"], r["order"]) for r in p["runs"]] != [(kind, n == 0, order) for order, (kind, _, n, name) in turns if name == p["name"]]:
                return "%s does not have every run in its order" % p["name"]
            wrong = shape_problem(p)
            if wrong:
                return "%s: %s" % (p["name"], wrong)
            if p["cost"] != c.cost_of(p["runs"], p["complexity"]["lines"]) or not p["cost"]["wall_ns"]["median"]:
                return "%s: the cost does not follow from the runs" % p["name"]
        if (generator["commit"], generator["packages_sha256"]) != next((p["commit"], p["packages_sha256"]) for p in result["provenance"]["projects"] if p["name"] == "generated") or not generator["expected"]:
            return "the generated project is not that of the record"
        if len(generator["runs"]) != settings["generations"] or any(r["exit_status"] for r in generator["runs"]) or {k: generator[k] for k in c.generator_cost(generator["runs"])} != c.generator_cost(generator["runs"]):
            return "the generator's figures do not follow from its runs"
        if {k: result.get(k) for k in derived[1:]} != json.loads(json.dumps(c.compared(result["projects"]))):
            return "the comparison does not follow from the projects"
        if counted:
            scripts = sys.modules.get("loaded_scripts") or c.program("calibration/loaded_scripts.py")
            return scripts.problem(result.get("part_c"), {p["name"]: p["commit"] for p in result["projects"]}, result["provenance"]["files"]["calibration/expected/scripts.json"], sized, paired)
    except (AttributeError, KeyError, TypeError, StopIteration, ArithmeticError, IndexError, ValueError):
        return "a part is missing or of another kind"
    return None


def private_problem(result):
    """Only the machine that makes a result knows its own names, so this happens before it is written.
    Every other text in a result is a known one."""
    def texts(value):
        if isinstance(value, dict):
            return [t for k, x in value.items() for t in [k] + texts(x)]
        return [t for x in value for t in texts(x)] if isinstance(value, list) else [value] if isinstance(value, str) else []
    free = " ".join(texts([list(result["host"].values()), result["python"], result["provenance"]["source"]["changed"]])).lower()
    if any(re.search(r"(?<![a-z0-9])%s(?![a-z0-9])" % re.escape(w), free) for w in v.private_words()) or any(re.search(r"(^|\s)/\w", t) for t in texts(result)):
        return "it holds a path, or this machine's or user's name"
    return None


def write(name, text, problem):
    """Replaces results/NAME in one step, and only by a result that is whole."""
    result = v.parse(text.encode("utf-8"))
    wrong = problem(result) or private_problem(result)
    require(not wrong, "not written: %s" % wrong)
    path = os.path.join(c.ROOT, "results", name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    c.replace_file(path, text.encode("utf-8"))
