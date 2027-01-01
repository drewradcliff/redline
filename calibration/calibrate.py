#!/usr/bin/env python3
"""Measures the reference projects that Redline's generated TypeScript project must resemble, and the
generated project itself.

usage: calibrate.py fetch                   download and install the references (network)
       calibrate.py measure [--allow-busy]  generate the project, measure all three (no network), write
                                            results/ and fail if a limit is not met
       calibrate.py count                   only what the tests load and what the compiler counts in the generated
                                            project, compared with what is recorded: nothing is timed and nothing
                                            written (no network)
       calibrate.py accept-generated        the same, but record both for the generated project, after its generator
                                            was changed. Stops if element-web's are not the recorded ones
       calibrate.py accept                  record what they contain now as what is expected
       calibrate.py show FILE               print a result as Markdown
       calibrate.py building | built        only for the Makefile: note what build/ is built from

This is a development tool. `redline` never runs it, and it is not a benchmark. It is in Python
because Blood 0.0.22 cannot report a child's CPU time or memory; it uses only the standard library.
docs/calibration.md explains every figure.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if __name__ == "__main__":
    # Python looks beside the program first, so a file here could replace one of its own modules.
    sys.path[:] = [p for p in sys.path if os.path.realpath(p) not in {os.path.realpath(d) for d in (HERE, ROOT, os.path.join(ROOT, "validation"))}]
import collections
import concurrent.futures
import datetime
import hashlib
import json
import platform
import re
import resource
import shutil
import signal
import stat
import subprocess
import tempfile
import threading
import time
import types

TOOLCHAIN = os.path.join(ROOT, ".toolchain")
STATE = os.path.join(TOOLCHAIN, "calibration")
TYPESCRIPT = os.path.join(TOOLCHAIN, "typescript-7.1.2")
NODE = os.path.join(TOOLCHAIN, "node-24.24.0")
SCHEMA = "redline.calibration/7"
# Says what the tests load, but not what of it is loaded without a case, shared or transformed.
UNPAIRED_SCHEMA = "redline.calibration/6"
# Says how many scripts the tests load, but not how big they are or what runs of them.
UNSIZED_SCHEMA = "redline.calibration/5"
# Says nothing about what the tests load.
UNCOUNTED_SCHEMA = "redline.calibration/4"
# Says which packages were installed, but had no independent record to compare them with.
OBSERVED_SCHEMA = "redline.calibration/3"
# The results of 2026-12-25. They do not say which programs measured, and nothing can tell now.
FIRST_SCHEMAS = ("redline.calibration/1", "redline.calibration/2")
# Each platform that packages are pinned for, and how `redline doctor` calls its system and processor.
PLATFORMS = {"Darwin arm64": ("macos", "arm64"), "Linux x86_64": ("linux", "x86_64"), "Linux aarch64": ("linux", "arm64")}
RUNS = 5
# What the compiler is asked for in the timed runs. Every kind has one warmup and then RUNS runs.
KINDS = (("plain", []), ("diagnostics", ["--extendedDiagnostics"]))
OUTPUT = ["--pretty", "false"]
GENERATIONS = 3
PEAK_FACTOR = 1.5
# How the pinned compiler exits when it reports errors in a project that writes no output.
WITH_ERRORS = 2
TIMEOUT_S = 300
QUIET_WAIT_S = 600


class Stop(Exception):
    """A problem that makes any figure untrustworthy."""


# {path: digests} of what `load` read, so that a result can say what was used and not only what was there.
READ = {}


def load(*parts):
    with open(os.path.join(HERE, *parts), "rb") as f:
        data = f.read()
    READ.setdefault("/".join(("calibration",) + parts), set()).add(hashlib.sha256(data).hexdigest())
    return json.loads(data.decode("utf-8"))


def program(path):
    """Runs one of this repository's programs as a module that knows the digest of the very bytes
    that ran, as RAN_SHA256. `import` would take the first module or package of that name that it finds,
    or an old compiled copy."""
    at = os.path.join(ROOT, path)
    with open(at, "rb") as f:
        data = f.read()
    module = types.ModuleType(os.path.basename(path)[:-len(".py")])
    module.__file__, module.RAN_SHA256 = at, hashlib.sha256(data).hexdigest()
    sys.modules[module.__name__] = module
    exec(compile(data, at, "exec", dont_inherit=True), module.__dict__)
    return module


def in_place(home, path):
    """Whether PATH is below HOME without a link on the way, HOME included. PATH may be a link itself."""
    at = os.path.dirname(path)
    return not os.path.islink(home) and os.path.realpath(at) == os.path.normpath(os.path.join(os.path.realpath(home), os.path.relpath(at, home)))


def replace_file(path, data):
    """Puts a file there in one step. It writes only to a new file of its own, so never through a link."""
    handle, new = tempfile.mkstemp(prefix=".redline-", dir=os.path.dirname(path))
    try:
        with os.fdopen(handle, "wb") as f:
            f.write(data)
        os.chmod(new, 0o644)
        os.replace(new, path)
    except BaseException:
        os.remove(new)
        raise


def sha256_file(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


# --- Fetching: the only part that uses the network -------------------------------------------------

def quiet_env(**extra):
    """Nothing from the caller: no registry tokens, Git settings or package manager settings."""
    cache = os.path.join(STATE, "cache")
    return dict({
        "PATH": os.path.join(NODE, "bin") + ":/usr/bin:/bin",
        "HOME": os.path.join(cache, "home"), "LC_ALL": "C", "CI": "1",
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0",
        "npm_config_cache": os.path.join(cache, "npm"),
    }, **extra)


def command(args, cwd, log=None):
    done = subprocess.run(args, cwd=cwd, env=quiet_env(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT if log else subprocess.PIPE, universal_newlines=True)
    if log:
        with open(log, "w", encoding="utf-8") as f:
            f.write(done.stdout)
    if done.returncode != 0:
        raise Stop("%s failed:\n%s" % (os.path.basename(args[0]), (done.stdout + (done.stderr or ""))[-2000:]))
    return done.stdout


def tree_sha256(directory):
    """One hash for every path and byte below, as `redline.toolchain.digest` computes it. None when
    something there is neither a file nor a directory, or cannot be read."""
    lines = []

    def refuse(error):
        raise error
    try:
        for at, directories, names in os.walk(directory, onerror=refuse):
            for name in directories + names:
                path = os.path.join(at, name)
                mode = os.lstat(path).st_mode
                if stat.S_ISREG(mode):
                    lines.append((os.path.relpath(path, directory).encode(), sha256_file(path)))
                elif not stat.S_ISDIR(mode):
                    return None
    except OSError:
        return None
    return hashlib.sha256(b"".join(digest.encode() + b"  " + name + b"\n" for name, digest in sorted(lines))).hexdigest()


def package_manager(name, pins):
    """The command that starts the pinned package manager, downloaded if needed. Its files are
    checked every time, before anything in them runs."""
    pin = pins[name].get("any") or pins[name].get("%s %s" % (platform.system(), platform.machine()))
    if not pin:
        raise Stop("no pinned %s for %s %s" % (name, platform.system(), platform.machine()))
    home = os.path.join(STATE, "%s-%s" % (name, pins[name]["version"]))
    if not os.path.isdir(home):
        with tempfile.TemporaryDirectory(dir=STATE) as tmp:
            archive, tree = os.path.join(tmp, "a.tgz"), os.path.join(tmp, "tree")
            command(["curl", "-fsSL", "--proto", "=https", "--retry", "3", pin["url"], "-o", archive], tmp)
            got = sha256_file(archive)
            if got != pin["sha256"]:
                raise Stop("%s: checksum mismatch: got %s, want %s" % (name, got, pin["sha256"]))
            os.mkdir(tree)
            command(["tar", "-xzf", archive, "-C", tree, "--strip-components=1"], tmp)
            os.rename(tree, home)
    # A pin can name a script for Node.js, as npm's does. Otherwise pnpm is a program of its own.
    script = pin.get("script") or (None if name == "pnpm" else os.path.join("bin", "npm-cli.js"))
    program = os.path.join(home, script or "pnpm")
    if os.path.islink(home) or tree_sha256(home) != pin["installed_sha256"] or not (script or os.access(program, os.X_OK)):
        raise Stop("%s is not the pinned files, or cannot be executed. It was not started. Delete .toolchain/calibration/%s to install it again."
                   % (name, os.path.basename(home)))
    return [os.path.join(NODE, "bin", "node"), program] if script else [program]


INSTALL = {
    # Exactly the lockfile, and no code from any package: no install scripts, no pnpm hook file.
    "npm": ["ci", "--ignore-scripts", "--no-audit", "--no-fund", "--no-update-notifier"],
    "pnpm": ["install", "--frozen-lockfile", "--ignore-scripts", "--ignore-pnpmfile", "--store-dir", os.path.join(STATE, "cache", "pnpm")],
}


def this_platform():
    """As the pins name it. With another C library than glibc other packages are installed, so that is
    another platform."""
    name = "%s %s" % (platform.system(), platform.machine())
    if platform.system() != "Linux":
        return name
    try:
        library = os.confstr("CS_GNU_LIBC_VERSION") or ""
    except (OSError, ValueError):
        library = ""
    return name if library.startswith("glibc ") else name + " without glibc"


def pinned_packages(ref):
    """This platform, and the digest that a reference's installed packages must have on it."""
    pins, here = ref.get("installed_sha256"), this_platform()
    if pins is None or pins == {}:
        raise Stop("%s: references.json does not pin its installed packages: see docs/calibration.md" % ref["name"])
    if not isinstance(pins, dict) or set(pins) - set(PLATFORMS) or not all(isinstance(sha256, str) and re.fullmatch("[0-9a-f]{64}", sha256) for sha256 in pins.values()):
        raise Stop("%s: what references.json pins as its installed packages is not a SHA-256 for each supported platform" % ref["name"])
    if here not in pins:
        raise Stop("%s: no installed packages are pinned for %s" % (ref["name"], here))
    return here, pins[here]


# pnpm 12.25.1 puts some files of a package there under such a name, and then renames them. On macOS the
# first name sometimes stays as well: the process, the time and a number, so another one every time.
LEFT_OVER = re.compile(r"([^/]+/node_modules/(?:@[^/]+/)?[^/@.][^/]*/.+)_pacquet-stage_[0-9]+_[0-9]+_[0-9]+")


def remove_left_over(home):
    """Removes those second copies from what pnpm has only just installed, and returns how many there were.
    Only where both are files with the same bytes. Anything else stays, and is not what is pinned."""
    top, found = os.path.join(home, "node_modules", ".pnpm"), []

    def refuse(error):
        raise error

    def content(path):
        if not os.path.lexists(path) or not stat.S_ISREG(os.lstat(path).st_mode):
            return None
        with open(path, "rb") as f:
            return f.read()
    try:
        if os.path.islink(top) or not os.path.isdir(top) or not in_place(home, top):
            raise Stop("what pnpm installed is not in a directory of its own")
        for at, _, names in os.walk(top, onerror=refuse):  # Follows no link.
            for name in names:
                path = os.path.join(at, name)
                staged = LEFT_OVER.fullmatch(os.path.relpath(path, top))
                # Its name as listed, because the disk may not tell upper case from lower case.
                if staged and os.path.basename(staged.group(1)) in names:
                    data = content(path)
                    if data is not None and data == content(os.path.join(top, staged.group(1))):
                        found.append(path)
        for path in found:
            os.remove(path)
    except OSError as e:
        raise Stop("cannot remove what pnpm left over: %s" % e.strerror)
    return len(found)


def installation(ref, pins):
    """What the installed copy of a reference is stamped with. Not with the digest that its packages must
    have: that is compared with the packages themselves."""
    return {"reference": {k: v for k, v in ref.items() if k != "installed_sha256"}, "package_manager": pins[ref["package_manager"]]["version"], "install": INSTALL[ref["package_manager"]][:-1]}


def fetch_reference(ref, pins):
    home, stamp = os.path.join(STATE, ref["name"]), os.path.join(STATE, ref["name"] + ".installed.json")
    want = installation(ref, pins)
    try:
        with open(stamp, encoding="utf-8") as f:
            if json.load(f) == want:
                return "%s already installed" % ref["name"]
    except (OSError, ValueError):
        pass
    # No stamp, or another one: an unfinished or outdated copy that this script made.
    shutil.rmtree(home, ignore_errors=True)
    os.mkdir(home)
    command(["git", "init", "-q"], home)
    command(["git", "fetch", "-q", "--depth", "1", ref["repository"], ref["commit"]], home)
    command(["git", "checkout", "-q", "--detach", ref["commit"]], home)
    manager = package_manager(ref["package_manager"], pins)
    command(manager + INSTALL[ref["package_manager"]], home, log=os.path.join(STATE, ref["name"] + ".install.log"))
    said = "%s %s installed" % (ref["name"], ref["version"])
    if ref["package_manager"] == "pnpm" and platform.system() == "Darwin":
        said += ", left-over copies removed: %d" % remove_left_over(home)
    with open(stamp, "w", encoding="utf-8") as f:
        json.dump(want, f)
    return said


def fetch():
    require_tools()
    pins = load("references.json")
    for ref in pins["references"]:
        pinned_packages(ref)  # Without a pin nothing can be measured, so nothing is downloaded.
    os.makedirs(os.path.join(STATE, "cache", "home"), exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        for line in pool.map(lambda r: fetch_reference(r, pins["package_managers"]), pins["references"]):
            print(line)
    shutil.rmtree(os.path.join(STATE, "cache"))


# --- Checking that everything is what it should be -------------------------------------------------

def require_tools():
    """Redline's own check that the pinned tools are untouched. Also describes this machine."""
    binary = os.path.join(ROOT, "build", "redline")
    try:
        report = json.loads(subprocess.run([binary, "doctor", "--json"], cwd=ROOT, stdout=subprocess.PIPE).stdout)
    except (OSError, ValueError):
        raise Stop("cannot run build/redline doctor: use `make calibrate`")
    state = {t["name"]: t["state"] for t in report["tools"]}
    for name in ("typescript", "node"):
        if state.get(name) != "ready":
            raise Stop("%s is %s: see `redline doctor`" % (name, state.get(name)))
    return report


def committed(home, commit, *below):
    """{path: (mode, object name)} of a commit's files, from the commit itself and not Git's index."""
    # As bytes: reading it as text would turn a carriage return in a name into a line feed.
    done = subprocess.run(["git", "--no-replace-objects", "ls-tree", "-r", "-z", "--full-tree", commit, "--"] + list(below), cwd=home, env=quiet_env(),
                          stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if done.returncode != 0:
        raise Stop("git failed:\n%s" % os.fsdecode(done.stderr)[-2000:])
    out = {}
    for line in done.stdout.split(b"\0")[:-1]:
        facts, path = line.split(b"\t", 1)
        mode, _, name = facts.decode("ascii").split(" ")
        out[os.fsdecode(path)] = (mode, name)
    return out


def on_disk(path):
    """A file's mode and object name as Git would record them, from its bytes. None when there is
    neither a file nor a link."""
    try:
        mode = os.lstat(path).st_mode
        if stat.S_ISLNK(mode):
            kind, data = "120000", os.fsencode(os.readlink(path))
        elif stat.S_ISREG(mode):
            with open(path, "rb") as f:
                kind, data = "100755" if mode & 0o100 else "100644", f.read()
        else:
            return None
    except (FileNotFoundError, NotADirectoryError):
        return None
    return kind, hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def unlike_commit(home, commit, *below):
    """Which of the commit's files are not on disk exactly as committed, in the words of `git status`.

    `git status` alone cannot say: it believes the index, where a file can be marked as unchanged or
    not wanted, and the repository's settings, which can filter contents. So this reads every file. It
    says nothing about files that the commit does not have."""
    out, real, places = [], os.path.realpath(home), {}
    for path, want in committed(home, commit, *below).items():
        at = os.path.dirname(path)
        if at not in places:
            # A directory that became a link leads to other files, even if they are the same today.
            places[at] = os.path.realpath(os.path.join(home, at)) == os.path.normpath(os.path.join(real, at))
        found = on_disk(os.path.join(home, path)) if places[at] else None
        if found != want:
            out.append((" M " if found else " D ") + path)
    return out


def check_reference(ref):
    """The reference's own files are those of the pinned commit, its lockfile included."""
    home = os.path.join(STATE, ref["name"])
    if not os.path.exists(os.path.join(STATE, ref["name"] + ".installed.json")):
        raise Stop("%s is not installed: use `make calibrate`" % ref["name"])
    # Before Git starts: `git status` writes to the index, wherever a link leads.
    if not os.path.isdir(os.path.join(home, ".git")) or not in_place(home, os.path.join(home, ".git", "index")):
        raise Stop("%s is not a directory of its own with its own .git: delete .toolchain/calibration/%s*" % (ref["name"], ref["name"]))
    if command(["git", "rev-parse", "HEAD"], home).strip() != ref["commit"]:
        raise Stop("%s is not at the pinned commit" % ref["name"])
    if command(["git", "status", "--porcelain", "--untracked-files=no"], home).strip() or unlike_commit(home, ref["commit"]):
        raise Stop("%s has changed files: delete .toolchain/calibration/%s*" % (ref["name"], ref["name"]))
    if sha256_file(os.path.join(home, ref["lockfile"])) != ref["lockfile_sha256"]:
        raise Stop("%s: the lockfile is not the pinned one" % ref["name"])
    if ref["config_from"]:
        path = os.path.join(home, ref["directory"], ref["config"])
        if not in_place(home, path) or os.path.lexists(path) and (os.path.islink(path) or not os.path.isfile(path)):
            raise Stop("%s: %s is not a file of its own. Nothing was written there" % (ref["name"], ref["config"]))
        with open(os.path.join(HERE, ref["config_from"]), "rb") as f:
            replace_file(path, f.read())
    return home


# --- Running the compiler --------------------------------------------------------------------------

def peak_bytes(maxrss, own_maxrss, system):
    """`ru_maxrss` is in bytes on macOS and in KiB on Linux. On Linux a child's starts from the
    peak of the process that started it, so one no higher than this script's own says nothing."""
    if system == "Darwin":
        return maxrss
    return maxrss * 1024 if maxrss > own_maxrss else None


def run(args, cwd, timeout_s=TIMEOUT_S, extra=None):
    """Runs one program alone and returns what the kernel charged to it, with its output."""
    env = dict({"PATH": "/usr/bin:/bin", "LC_ALL": "C", "HOME": "/nonexistent"}, **(extra or {}))
    with tempfile.TemporaryFile() as out:
        start = time.monotonic_ns()
        child = subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
        late = threading.Event()

        def stop():
            late.set()
            os.killpg(child.pid, signal.SIGKILL)
        timer = threading.Timer(timeout_s, stop)
        timer.start()
        try:
            _, status, usage = os.wait4(child.pid, 0)
        except BaseException:
            os.killpg(child.pid, signal.SIGKILL)
            os.waitpid(child.pid, 0)
            raise
        finally:
            timer.cancel()
        wall = time.monotonic_ns() - start
        child.returncode = os.WEXITSTATUS(status) if os.WIFEXITED(status) else -os.WTERMSIG(status)
        if late.is_set():
            raise Stop("%s took over %d s" % (os.path.basename(args[0]), timeout_s))
        out.seek(0)
        text = out.read().decode("utf-8")
    return {
        "wall_ns": wall,
        "user_cpu_ns": round(usage.ru_utime * 1e9),
        "system_cpu_ns": round(usage.ru_stime * 1e9),
        "peak_rss_bytes": peak_bytes(usage.ru_maxrss, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss, platform.system()),
        "exit_status": child.returncode,
    }, text


ERROR = re.compile(r"^(.+\(\d+,\d+\)): error (TS\d+): ")
IMPORT = re.compile(r"^\s+Imported via .+ from file '([^']+)'")
COUNTS = {"Files": "files", "Lines": "lines", "Symbols": "symbols", "Types": "types", "Instantiations": "instantiations", "Memory used": "live_heap_bytes"}
TIMES = {"Parse time": "parse_ns", "Bind time": "bind_ns", "Check time": "check_ns"}


def parse_errors(text):
    """Every error as `file(line,column) code`, sorted. The messages are left out."""
    return sorted("%s %s" % m.groups() for m in map(ERROR.match, text.splitlines()) if m)


def require_answer(what, sample, text, exit_status, errors):
    """A run counts only if the compiler exited exactly as it should and reported exactly the errors
    it should. One without the other proves nothing: a killed compiler reports no errors either."""
    if sample["exit_status"] != exit_status:
        raise Stop("%s: the compiler exited with %d, not %d" % (what, sample["exit_status"], exit_status))
    if parse_errors(text) != errors:
        raise Stop("%s: the compiler reported different errors" % what)


def parse_diagnostics(text):
    found = {}
    for line in text.splitlines():
        name, _, value = line.partition(":")
        value = value.strip()
        if name in COUNTS and re.fullmatch(r"\d+K?", value):
            found[COUNTS[name]] = int(value[:-1]) * 1024 if value.endswith("K") else int(value)
        elif name in TIMES and re.fullmatch(r"[\d.]+s", value):
            found[TIMES[name]] = round(float(value[:-1]) * 1e9)
    missing = (set(COUNTS.values()) | set(TIMES.values())) - set(found)
    if missing:
        raise Stop("the compiler did not report: %s" % ", ".join(sorted(missing)))
    return found


def parse_listing(text):
    """`--explainFiles`: each file in the program, with the files that import it. A second installed
    copy of the same package version is listed too, but the compiler reads the first in its place."""
    files, at = collections.OrderedDict(), None
    for line in text.splitlines():
        if line and not line[0].isspace():
            at = None if ERROR.match(line) else line
            if at:
                files[at] = []
        elif at:
            m = IMPORT.match(line)
            if m:
                files[at].append(m.group(1))
            elif line.strip().startswith("File redirects to file "):
                del files[at]
                at = None
    return files


# --- What the project consists of ------------------------------------------------------------------

DECLARATION = re.compile(r"\.d\.([cm]?ts|[^/]+\.ts)$")
SOURCE = re.compile(r"\.[cm]?tsx?$")
TEST_NAME = re.compile(r"\.(test|spec)\.[cm]?tsx?$")
TEST_DIRECTORIES = {"test", "tests", "__tests__", "e2e"}


def is_own(path):
    """Source code of the project itself: not a dependency and not a declaration file."""
    return "node_modules" not in path.split("/") and bool(SOURCE.search(path)) and not DECLARATION.search(path)


def is_test(path):
    return bool(TEST_NAME.search(path)) or bool(TEST_DIRECTORIES & set(path.split("/")[:-1]))


def group(path):
    if path.startswith("typescript:"):
        return "typescript_libraries"
    if "node_modules" in path.split("/"):
        return "dependency_declarations" if DECLARATION.search(path) else "dependency_source"
    if not is_own(path):
        return "own_declarations_and_json"
    return "own_tests" if is_test(path) else "own_source"


def line_count(data):
    """Lines as the compiler counts them: one more than the number of line terminators."""
    return 1 + len(re.findall("\r\n|[\n\r\u2028\u2029]", data.decode("utf-8")))


def locate(listed, home, directory):
    """A listed path as one that is the same on every machine, and where it is on this one.

    The compiler lists paths from its physical directory, so both places a file may be in are
    resolved first. The file must be in one of them by name, and still be once links are followed."""
    roots = ((os.path.realpath(home), ""), (os.path.realpath(os.path.join(TYPESCRIPT, "lib")), "typescript:"))
    path = os.path.normpath(os.path.join(roots[0][0], directory, listed))
    real = os.path.realpath(path)
    for base, prefix in roots:
        if path.startswith(base + os.sep) and real.startswith(base + os.sep):
            return prefix + os.path.relpath(path, base), path
    raise Stop("the compiler read a file from outside the reference: %s" % listed)


def percentile(values, p):
    """The value at rank p% of the way through the sorted values, rounded down: always a real value."""
    return sorted(values)[p * (len(values) - 1) // 100]


def spread(values):
    return {"median": percentile(values, 50), "p90": percentile(values, 90), "p99": percentile(values, 99), "max": max(values),
            "distribution": sorted(collections.Counter(values).items())}


def components(imports):
    """Tarjan's strongly connected components. Each comes after every component it imports."""
    index, low, stack, active, out = {}, {}, [], set(), []
    for root in sorted(imports):
        if root in index:
            continue
        work = [(root, iter(sorted(imports[root])))]
        index[root] = low[root] = len(index)
        stack.append(root)
        active.add(root)
        while work:
            at, rest = work[-1]
            for to in rest:
                if to not in index:
                    index[to] = low[to] = len(index)
                    stack.append(to)
                    active.add(to)
                    work.append((to, iter(sorted(imports[to]))))
                    break
                if to in active:
                    low[at] = min(low[at], index[to])
            else:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[at])
                if low[at] == index[at]:
                    members = []
                    while not members or members[-1] != at:
                        members.append(stack.pop())
                        active.discard(members[-1])
                    out.append(members)
    return out


def topology(imports):
    """The shape of {file: files it imports}. Per-file figures are for source files, not tests."""
    importers = {f: set() for f in imports}
    for f, targets in imports.items():
        for t in targets:
            importers[t].add(f)
    groups = components(imports)
    of = {f: i for i, members in enumerate(groups) for f in members}
    depth, dependents = [0] * len(groups), [0] * len(groups)
    for i, members in enumerate(groups):
        depth[i] = 1 + max([depth[of[t]] for f in members for t in imports[f] if of[t] != i], default=0)
    # One bit per file: everything that depends on a component, itself included.
    bit = {f: 1 << n for n, f in enumerate(sorted(imports))}
    for i in reversed(range(len(groups))):
        for f in groups[i]:
            dependents[i] |= bit[f]
            for g in importers[f]:
                if of[g] != i:
                    dependents[i] |= dependents[of[g]]
    affected = {f: bin(dependents[of[f]]).count("1") - 1 for f in imports}
    source = [f for f in imports if not is_test(f)]
    edges = sorted("%s > %s" % (f, t) for f in imports for t in imports[f])
    total = len(imports)
    return {
        "files": total, "source_files": len(source), "test_files": total - len(source), "imports_total": len(edges),
        "graph_sha256": hashlib.sha256("\n".join(sorted(imports) + edges).encode()).hexdigest(),
        "imports_per_source_file": spread([len(imports[f]) for f in source]),
        "importers_per_source_file": spread([len(importers[f]) for f in source]),
        "affected_by_changing_a_source_file": spread([affected[f] for f in source]),
        "affected_median_percent": 100 * percentile([affected[f] for f in source], 50) / total,
        "files_in_cycles_percent": 100 * sum(len(g) for g in groups if len(g) > 1) / total,
        "largest_cycle_files": max(len(g) for g in groups),
        "longest_chain": max(depth),
    }


def contents(listing, home, directory):
    """What the compiler read, identified by path and content, and the project's import graph."""
    digest, lines, counts, imports = [], collections.Counter(), collections.Counter(), {}
    named = {listed: locate(listed, home, directory) for listed in listing}
    for name, path in named.values():
        with open(path, "rb") as f:
            data = f.read()
        digest.append("%s  %s" % (hashlib.sha256(data).hexdigest(), name))
        lines[group(name)] += line_count(data)
        counts[group(name)] += 1
        if is_own(name):
            imports[name] = set()
    for listed, importers in listing.items():
        target = named[listed][0]
        for importer in importers:
            source = locate(importer, home, directory)[0]
            if target in imports and source in imports and source != target:
                imports[source].add(target)
    return {
        "inputs_sha256": hashlib.sha256("\n".join(sorted(digest)).encode()).hexdigest(),
        "files_by_origin": dict(sorted(counts.items())), "lines_by_origin": dict(sorted(lines.items())),
    }, topology(imports)


# --- Measuring -------------------------------------------------------------------------------------

def statistics(values):
    """As Redline summarizes samples: the median of an even count is the mean of the middle two.
    None when any value is unknown."""
    if None in values:
        return None
    def median(v):
        v = sorted(v)
        return (v[(len(v) - 1) // 2] + v[len(v) // 2]) / 2
    middle = median(values)
    return {"count": len(values), "median": middle, "min": min(values), "max": max(values), "mad": median([abs(v - middle) for v in values])}


def generator_cost(runs):
    return {"cpu_ns": statistics([r["user_cpu_ns"] + r["system_cpu_ns"] for r in runs]), "wall_ns": statistics([r["wall_ns"] for r in runs]), "peak_rss_bytes": statistics([r["peak_rss_bytes"] for r in runs])}


def generate(into):
    """Writes the project with build/generate-project several times. Each must be the recorded one.
    Returns the first, and what the generator reported and cost."""
    runs, reports = [], []
    for n in range(GENERATIONS):
        home = os.path.join(into, "generated-%d" % n)
        sample, text = run([os.path.join(ROOT, "build", "generate-project"), home], into)
        if sample["exit_status"] != 0:
            raise Stop("the generated project is not the recorded one: run build/generate-project on a new directory to see why")
        runs.append(dict(kind="generate", **sample))
        reports.append(json.loads(text))
        if n:
            shutil.rmtree(home)
    if any(r != reports[0] for r in reports):
        raise Stop("the generator did not make the same project every time")
    return os.path.join(into, "generated-0"), dict(reports[0], runs=runs, **generator_cost(runs))


# Whose test files are counted, and how each selection is chosen.
SELECTED = [("element-web", "sha256"), ("generated", "sha256"), ("generated", "workload")]
GENERATED = {"name": "generated", "role": "candidate", "directory": "repo", "config": "tsconfig.json"}


def describe(ref, home=None, run=run):
    """Everything about a project that must be the same on every machine. `home` is where the
    generated project is; a reference is in its own place, and checked first. RUN starts the compiler."""
    home = home or check_reference(ref)
    args = [os.path.join(TYPESCRIPT, "lib", "tsc"), "-p", ref["config"]] + OUTPUT
    cwd = os.path.join(home, ref["directory"])
    counted, text = run(args + ["--extendedDiagnostics"], cwd)
    diagnostics = parse_diagnostics(text)
    listed_by, listed = run(args + ["--explainFiles"], cwd)
    require_answer("%s, listing its files" % ref["name"], listed_by, listed, counted["exit_status"], parse_errors(text))
    listing = parse_listing(listed)
    content, graph = contents(listing, home, ref["directory"])
    if len(listing) != diagnostics["files"] or sum(content["lines_by_origin"].values()) != diagnostics["lines"]:
        raise Stop("%s: the file listing does not add up to what the compiler counted" % ref["name"])
    facts = dict({k: diagnostics[k] for k in ("files", "lines", "symbols", "types", "instantiations")},
                 exit_status=counted["exit_status"], inputs_sha256=content["inputs_sha256"], graph_sha256=graph["graph_sha256"], errors=parse_errors(text))
    return args, cwd, facts, content, graph


def differences(facts, expected):
    out = []
    for key in sorted(set(facts) | set(expected)):
        if key == "errors":
            # Counted, not only listed: the compiler can report the same code twice in one place.
            found, want = collections.Counter(facts.get(key, [])), collections.Counter(expected.get(key, []))
            out += ["unexpected error: " + e for e in sorted((found - want).elements())] + ["missing error: " + e for e in sorted((want - found).elements())]
        elif facts.get(key) != expected.get(key):
            out.append("%s: found %s, expected %s" % (key, facts.get(key), expected.get(key)))
    return out


def require_expected(ref, facts):
    wrong = differences(facts, load("expected", ref["name"] + ".json"))
    if wrong:
        raise Stop("%s is not the project that was calibrated, so nothing was timed:\n  %s\n%s"
                   % (ref["name"], "\n  ".join(wrong[:40]), "If the generator was changed on purpose, run `calibrate.py accept`." if ref["name"] == "generated"
                      else "If its files were changed, delete .toolchain/calibration/%s* to install it again." % ref["name"]))


def turns(projects):
    """(kind, its arguments, round, project) of every timed run, in order. Round 0 is the warmup."""
    return [(kind, extra, n, project) for kind, extra in KINDS for n in range(1 + RUNS) for project in (projects[::-1] if n % 2 else projects)]


def time_in_turn(described):
    """Runs the compiler on every project in turn, in the opposite order every other round, so that
    heat and other work affect all of them alike. Returns each project's runs."""
    runs = {ref["name"]: [] for ref, _ in described}
    for order, (kind, extra, n, (ref, (args, cwd, facts, _, _))) in enumerate(turns(described)):
        sample, text = run(args + extra, cwd)
        require_answer("%s, timed" % ref["name"], sample, text, facts["exit_status"], facts["errors"])
        if extra:
            sample.update(parse_diagnostics(text))
            if any(sample[k] != facts[k] for k in ("files", "lines", "symbols", "types", "instantiations")):
                raise Stop("%s: a timed run counted differently" % ref["name"])
        runs[ref["name"]].append(dict(kind=kind, warmup=n == 0, order=order, **sample))
    return runs


def cost_of(runs, lines):
    plain = [r for r in runs if r["kind"] == "plain" and not r["warmup"]]
    counted = [r for r in runs if r["kind"] == "diagnostics" and not r["warmup"]]
    cost = {
        "cpu_ns": statistics([r["user_cpu_ns"] + r["system_cpu_ns"] for r in plain]),
        "wall_ns": statistics([r["wall_ns"] for r in plain]),
        "peak_rss_bytes": statistics([r["peak_rss_bytes"] for r in plain]),
        "live_heap_bytes": statistics([r["live_heap_bytes"] for r in counted]),
        "check_ns": statistics([r["check_ns"] for r in counted]),
    }
    # Diagnostics only: the limits are on the totals, which are what a machine must supply.
    cost["median_per_1000_lines"] = {k: cost[k] and 1000 * cost[k]["median"] / lines for k in ("cpu_ns", "live_heap_bytes", "peak_rss_bytes")}
    return cost


def summarize(ref, described, runs):
    _, _, facts, content, graph = described
    return dict({k: ref.get(k) for k in ("name", "role", "repository", "version", "commit", "lockfile_sha256")}, **{
        "known_errors": len(facts["errors"]),
        "complexity": dict({k: facts[k] for k in ("files", "lines", "symbols", "types", "instantiations", "inputs_sha256")},
                           types_per_1000_lines=1000 * facts["types"] / facts["lines"],
                           instantiations_per_1000_lines=1000 * facts["instantiations"] / facts["lines"],
                           files_by_origin=content["files_by_origin"], lines_by_origin=content["lines_by_origin"]),
        "topology": graph,
        "cost": cost_of(runs, facts["lines"]),
        "runs": runs,
    })


# --- The limits from docs/design-typescript-workload.md --------------------------------------------

def within_factor(got, want):
    return want / 1.5 <= got <= want * 1.5


def within_points(points):
    return lambda got, want: abs(got - want) <= points


# (part, measure, where it is in a project's result, the limit in words, the limit)
# A: computational complexity and dependency topology. B: total resources, which decide how many
# agents fit on a machine. A project must meet both: neither stands in for the other.
LIMITS = [
    ("A", "Types per 1,000 lines", ("complexity", "types_per_1000_lines"), "factor of 1.5", within_factor),
    ("A", "Instantiations per 1,000 lines", ("complexity", "instantiations_per_1000_lines"), "factor of 1.5", within_factor),
] + [
    ("A", label % name, ("topology", key, at), "factor of 1.5, or 2 files", lambda got, want: within_factor(got, want) or abs(got - want) <= 2)
    for key, label in (("imports_per_source_file", "Imports, %s"), ("importers_per_source_file", "Importers, %s"))
    for at, name in (("median", "median"), ("p90", "90th percentile"), ("p99", "99th percentile"))
] + [
    ("A", "Files in cycles", ("topology", "files_in_cycles_percent"), "10 points", within_points(10)),
    ("A", "Files affected, median", ("topology", "affected_median_percent"), "15 points", within_points(15)),
    ("B", "CPU time to check", ("cost", "cpu_ns", "median"), "factor of 1.5", within_factor),
    ("B", "Compiler memory", ("cost", "live_heap_bytes", "median"), "factor of 1.5", within_factor),
]


def compare(project, primary):
    out = []
    for part, label, path, limit, passes in LIMITS:
        got, want = project, primary
        for key in path:
            got, want = got[key], want[key]
        out.append({"part": part, "measure": label, "value": got, "primary": want, "limit": limit, "within": passes(got, want)})
    return out


def peak_check(project, primary):
    """Peak memory has no limit yet, but one far from the primary's is worth looking into."""
    got, want = project["cost"]["peak_rss_bytes"], primary["cost"]["peak_rss_bytes"]
    ratio = got["median"] / want["median"] if got and want else None
    return {"ratio": ratio, "investigate": None if ratio is None else not 1 / PEAK_FACTOR <= ratio <= PEAK_FACTOR}


# --- Reporting -------------------------------------------------------------------------------------

def wait_until_quiet(allow_busy):
    """This machine, and its load average once that is low enough to start."""
    host = require_tools()["host"]
    quiet, deadline = host["logical_cpus"] / 4, time.monotonic() + QUIET_WAIT_S
    while os.getloadavg()[0] >= quiet and not allow_busy:
        if time.monotonic() > deadline:
            raise Stop("the load average stayed above %.1f for 10 minutes: stop other work, or pass --allow-busy" % quiet)
        time.sleep(5)
    return host, os.getloadavg()[0]


BUSY = "Measured without waiting for the machine to be quiet: do not use these times."
LOW_POWER = "Measured on battery or in low power mode."


def compared(projects):
    """What follows from the projects' figures alone."""
    against = {p["name"]: compare(p, projects[0]) for p in projects[1:]}
    return {"against_primary": against, "peak_against_primary": {p["name"]: peak_check(p, projects[0]) for p in projects[1:]},
            "generated_passes": all(row["within"] for row in against["generated"])}


def warnings_about(host, allow_busy):
    return [BUSY] * allow_busy + [LOW_POWER] * (host["power_source"] == "battery" or host["power_mode"] == "low_power")


def settings(allow_busy):
    """A result with other ones is not comparable, so changing any of them needs a new schema."""
    return {"allow_busy": allow_busy, "rounds": RUNS, "warmup_rounds": 1, "generations": GENERATIONS, "timeout_s": TIMEOUT_S, "quiet_wait_s": QUIET_WAIT_S,
            "arguments": OUTPUT, "variants": [{"kind": kind, "arguments": extra} for kind, extra in KINDS]}


def measure(allow_busy):
    provenance, scripts = program("calibration/provenance.py"), program("calibration/loaded_scripts.py")
    # Before waiting, because reading every installed file is work too.
    record = provenance.Record("calibration", settings(allow_busy))
    host, load_at_start = wait_until_quiet(allow_busy)
    # The generated project is measured next to the primary reference.
    primary, *others = load("references.json")["references"]
    with tempfile.TemporaryDirectory(dir=STATE) as tmp:
        home, generator = generate(tmp)
        record.note_generated(home, generator)
        for ref in [primary] + others:
            record.require_state(ref)
        generated = dict(GENERATED, commit=generator["commit"])
        described = [(primary, describe(primary)), (generated, describe(generated, home))] + [(ref, describe(ref)) for ref in others]
        for ref, (_, _, facts, _, _) in described:
            require_expected(ref, facts)
        runs = time_in_turn(described)
        load_at_end = os.getloadavg()[0]
        # After the last timed run, so that it cannot affect one.
        counted = scripts.count(primary, home, generator["commit"], lambda: record.known("everything")[primary["name"]])
        scripts.require_expected(counted)
        record.require_generated(home)
    projects = [summarize(ref, about, runs[ref["name"]]) for ref, about in described]
    result = {
        "schema": SCHEMA, "date": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d"),
        "host": host, "typescript": "7.1.2", "node": "24.24.0", "python": platform.python_version(),
        "runs_per_kind": RUNS, "load_average_at_start": load_at_start, "load_average_at_end": load_at_end, "warnings": warnings_about(host, allow_busy),
        "provenance": record.finish(), "generator": generator, "projects": projects,
    }
    result.update(compared(projects), part_c=scripts.part_c(counted))
    provenance.write("calibration.json", to_json(result), provenance.calibration_problem)
    missed = [row["measure"] for row in result["against_primary"]["generated"] if not row["within"]]
    print(to_markdown(result))
    print("Wrote results/calibration.json, with every raw run.")
    if missed:
        raise Stop("the generated project misses %d of %d limits: %s. Do not relax them: the design has to be reviewed." % (len(missed), len(LIMITS), ", ".join(missed)))
    unmet = scripts.unmet(result["part_c"])
    if unmet:
        raise Stop("the generated project does not meet part C: %s. Do not relax it: the design has to be reviewed." % ", ".join(unmet))


def count(accepting=False):
    """What the tests load and what the compiler counts in the generated project, without timing anything:
    also the generator and the compiler are started without a clock. ACCEPTING records what is found, but
    only for the generated project."""
    require_tools()
    provenance, scripts = program("calibration/provenance.py"), program("calibration/loaded_scripts.py")
    record = provenance.Record("counts", None)
    with tempfile.TemporaryDirectory(dir=STATE) as tmp:
        home = os.path.join(tmp, "generated")
        status, text = scripts.h.start([os.path.join(ROOT, "build", "generate-project"), home], tmp, tmp)
        if status != 0:
            raise Stop("the generated project is not the recorded one: run build/generate-project on a new directory to see why")
        generator = json.loads(text)
        record.note_generated(home, generator)

        def untimed(args, cwd):
            status, text = scripts.h.start(args, cwd, tmp)
            return {"exit_status": status}, text
        facts, recorded = describe(GENERATED, home, untimed)[2], load("expected", "scripts.json")["selections"]
        require_no_errors(facts)
        if not accepting:
            require_expected(GENERATED, facts)
        primary = load("references.json")["references"][0]
        counted = scripts.count(primary, home, generator["commit"], lambda: record.known("everything")[primary["name"]])
        if accepting:
            load("expected", "generated.json")  # The record wants to know that it was this one.
            merged = accepted(scripts, counted, recorded)
        else:
            scripts.require_expected(counted)
        record.require_generated(home)
    record.finish()
    print(scripts.markdown(scripts.part_c(counted)))
    if accepting:
        record_expected("generated.json", json.dumps(facts, indent=2) + "\n")
        record_expected("scripts.json", to_json({"selections": merged}))
        print("Recorded for the generated project alone. Nothing was timed.")
        return
    print("Exactly the recorded counts. Nothing was timed, and no result was written.")


def require_no_errors(facts):
    """A reference has known errors. The generated project has none, and `describe` alone would also return them."""
    if facts["exit_status"] != 0 or facts["errors"] != []:
        raise Stop("the generated project does not pass its type check: the compiler exited with %s and reported %d errors" % (facts["exit_status"], len(facts["errors"])))


def accepted(scripts, counted, recorded):
    """What to record of COUNTED: the generated project's selections. Those of a reference stay as RECORDED,
    and have to be what was counted again. No selection may be missing, new or in another place."""
    chosen = lambda selections: [(s["project"], s["chosen"]) for s in selections]
    if chosen(counted) != chosen(recorded) or chosen(recorded) != SELECTED:
        raise Stop("nothing was recorded, because other selections were counted than are recorded")
    wrong = scripts.differences(counted[:1], recorded[:1])
    if wrong:
        raise Stop("nothing was recorded, because a reference does not load what is recorded:\n  %s" % "\n  ".join(wrong[:20]))
    return recorded[:1] + scripts.compared(counted[1:])


def record_expected(name, text):
    with open(os.path.join(HERE, "expected", name), "w", encoding="utf-8") as f:
        f.write(text)


def to_json(value):
    """Indented JSON, with each run, each distribution, each list of counts and each test file on a line of its own."""
    text = json.dumps(value, indent=2)
    short = lambda m: re.sub(r"\s+", " ", m.group(0)).replace("[ ", "[").replace(" ]", "]")
    text = re.sub(r'"[a-z_]+": \[\s*\[.*?\]\s*\]|"by_file": \[.*?\]', short, text, flags=re.S)
    text = re.sub(r'\{\s*"path": "[^"]*",[^{}]*(?:"[a-z_]+": \{[^{}]*\},?\s*)+\}', short, text)
    return re.sub(r'\{\s*"kind":[^{}]*"exit_status":[^{}]*\}', short, text) + "\n"


def origin_notes(result):
    """What whoever reads a result has to know about where it comes from."""
    origin = result.get("provenance")
    if not origin:
        return ["**Which commit of Redline and which programs measured this is not recorded, and cannot be found out now.**"]
    source, build, out = origin["source"], origin["build"], []
    if source["changed_files"]:
        out.append("**Measured with changes that are not committed: %s.**" % ", ".join(source["changed"] + ["added files"] * source["added_files"]))
    if not build:
        out.append("**From which sources and by which compiler build/redline was built is not recorded.**")
    elif build["compiler"]["overridden"]:
        out.append("**Redline was not built by the compiler that it pins.**")
    installed = next(p["installed"] for p in origin["projects"] if p["installed"])
    if installed["basis"] == "pinned":
        return out + ["The references' installed packages were the pinned ones for %s, before and after." % installed["platform"]]
    return out + ["The references' installed packages were the same before and after. Whether they are the right ones has not been checked against an independent record."]


def show(path):
    with open(path, encoding="utf-8") as f:
        result = json.load(f)
    schema = result.get("schema") if isinstance(result, dict) else None
    # The first results are shown as they are, so nothing would check a part that was added to one.
    if schema in FIRST_SCHEMAS and "part_c" in result:
        raise Stop("not a sound calibration result: one of its schema has no part C")
    if schema not in FIRST_SCHEMAS:
        wrong = program("calibration/provenance.py").calibration_problem(result)
        if wrong:
            raise Stop("not a sound calibration result: %s" % wrong)
    print(to_markdown(result))


def to_markdown(result):
    projects = result["projects"]
    out = ["Measured %s on %s, %s %s, TypeScript %s." % (result["date"], result["host"]["cpu_model"], result["host"]["os"], result["host"]["os_version"], result["typescript"]), ""]
    notes = ["**%s**" % w for w in result["warnings"]] + origin_notes(result)
    out += [line for note in notes for line in (note, "")]

    def table(rows):
        out.append("| | %s |" % " | ".join(p["name"] for p in projects))
        out.append("|---|%s" % ("---|" * len(projects)))
        for label, value in rows:
            out.append("| %s | %s |" % (label, " | ".join(value(p) for p in projects)))
        out.append("")

    def of(form, *path):
        def value(p):
            for key in path:
                p = p[key]
            return form(p)
        return value
    whole, mib = "{:,.0f}".format, lambda v: "{:,.0f} MiB".format(v / 2**20)
    seconds = lambda s: "%.2f s (%.2f–%.2f)" % (s["median"] / 1e9, s["min"] / 1e9, s["max"] / 1e9)
    memory = lambda s: "not known" if s is None else "%s (%s–%s)" % (mib(s["median"]), whole(s["min"] / 2**20), whole(s["max"] / 2**20))
    three = lambda s: "%d / %d / %d" % (s["median"], s["p90"], s["p99"])
    percent = lambda v: "%.0f%%" % v
    table([
        ("Files checked", of(whole, "complexity", "files")),
        ("Lines checked, libraries included", of(whole, "complexity", "lines")),
        ("Types", of(whole, "complexity", "types")),
        ("Types per 1,000 lines", of(whole, "complexity", "types_per_1000_lines")),
        ("Type instantiations", of(whole, "complexity", "instantiations")),
        ("Type instantiations per 1,000 lines", of(whole, "complexity", "instantiations_per_1000_lines")),
        ("Known errors", of(whole, "known_errors")),
    ])
    origins = (("Application source", "own_source"), ("Tests", "own_tests"), ("Own declarations and JSON", "own_declarations_and_json"), ("Dependency declarations", "dependency_declarations"),
               ("Dependency source", "dependency_source"), ("TypeScript's standard library", "typescript_libraries"))
    table([
        (label, lambda p, key=key: "%s (%s)" % (whole(p["complexity"]["lines_by_origin"].get(key, 0)), whole(p["complexity"]["files_by_origin"].get(key, 0)))) for label, key in origins])
    table([
        ("Source / test files", lambda p: "%s / %s" % (whole(p["topology"]["source_files"]), whole(p["topology"]["test_files"]))),
        ("Imports per source file, median / 90th / 99th", of(three, "topology", "imports_per_source_file")),
        ("Files importing a source file, median / 90th / 99th", of(three, "topology", "importers_per_source_file")),
        ("Files in import cycles", of(percent, "topology", "files_in_cycles_percent")),
        ("Largest cycle, files", of(whole, "topology", "largest_cycle_files")),
        ("Longest dependency chain", of(whole, "topology", "longest_chain")),
        ("Files affected by changing one, median", lambda p: "%s of %s (%s)" % (whole(p["topology"]["affected_by_changing_a_source_file"]["median"]), whole(p["topology"]["files"]), percent(p["topology"]["affected_median_percent"]))),
    ])
    table([
        ("CPU time", of(seconds, "cost", "cpu_ns")),
        ("Wall time", of(seconds, "cost", "wall_ns")),
        ("CPUs kept busy", lambda p: "%.1f" % (p["cost"]["cpu_ns"]["median"] / p["cost"]["wall_ns"]["median"])),
        ("Compiler memory (live heap)", of(memory, "cost", "live_heap_bytes")),
        ("Peak resident memory", of(memory, "cost", "peak_rss_bytes")),
        ("CPU time per 1,000 lines (diagnostic)", of(lambda v: "%.2f ms" % (v / 1e6), "cost", "median_per_1000_lines", "cpu_ns")),
        ("Compiler memory per 1,000 lines (diagnostic)", of(lambda v: "%.2f MiB" % (v / 2**20), "cost", "median_per_1000_lines", "live_heap_bytes")),
    ])
    if "generator" in result:
        g = result["generator"]
        out += ["The generator wrote %s files, %s MB, in %s, with %s of CPU time and at most %s. This is preparation and is never timed as part of a workload." % (
            whole(g["files"]), whole(g["bytes"] / 1e6), seconds(g["wall_ns"]), seconds(g["cpu_ns"]), memory(g["peak_rss_bytes"])), ""]
    for name, rows in result["against_primary"].items():
        out += ["%s against %s, %s:" % (name, projects[0]["name"], "which must be within every limit" if name == "generated" else "for information only"), "", "| Part | | %s | %s | Limit | Within |" % (name, projects[0]["name"]), "|---|---|---|---|---|---|"]
        show = lambda r, v: "%.2f s" % (v / 1e9) if "CPU" in r["measure"] else mib(v) if "memory" in r["measure"] else percent(v) if "points" in r["limit"] else whole(v)
        out += ["| %s | %s | %s | %s | %s | %s |" % (r["part"], r["measure"], show(r, r["value"]), show(r, r["primary"]), r["limit"], "yes" if r["within"] else "**no**") for r in rows]
        out.append("")
        peak = result.get("peak_against_primary", {}).get(name)
        if peak:
            out += ["Peak resident memory is %s. It has no limit." % ("not known" if peak["ratio"] is None else "%.2f times %s's%s" % (
                peak["ratio"], projects[0]["name"], ", **which should be investigated**" if peak["investigate"] and name == "generated" else "")), ""]
    if result["schema"] in (SCHEMA, UNPAIRED_SCHEMA, UNSIZED_SCHEMA):
        out.append((sys.modules.get("loaded_scripts") or program("calibration/loaded_scripts.py")).markdown(result["part_c"]))
    return "\n".join(out)


def accept():
    require_tools()
    provenance, scripts, pins = program("calibration/provenance.py"), program("calibration/loaded_scripts.py"), load("references.json")
    verified = {}
    for ref in pins["references"]:
        check_reference(ref)
        verified[ref["name"]], about = provenance.reference(ref, pins)
        provenance.require_pinned(ref, about["installed"])
    with tempfile.TemporaryDirectory(dir=STATE) as tmp:
        home, generator = generate(tmp)
        found = [(ref, describe(ref)[2]) for ref in pins["references"]] + [(GENERATED, describe(GENERATED, home)[2])]
        counted = scripts.count(pins["references"][0], home, generator["commit"], lambda: verified[pins["references"][0]["name"]])
    for ref, facts in found:
        record_expected(ref["name"] + ".json", json.dumps(facts, indent=2) + "\n")
        print("%s: %d files, %d types, %d errors" % (ref["name"], facts["files"], facts["types"], len(facts["errors"])))
    record_expected("scripts.json", to_json({"selections": scripts.compared(counted)}))
    print("what the tests load: %d selections of %d test files" % (len(counted), scripts.SAMPLE))


def main(args):
    if args == ["fetch"]:
        fetch()
    elif args in (["measure"], ["measure", "--allow-busy"]):
        measure(len(args) == 2)
    elif args == ["count"]:
        count()
    elif args == ["accept-generated"]:
        count(accepting=True)
    elif args == ["accept"]:
        accept()
    elif len(args) == 2 and args[0] == "show":
        show(args[1])
    elif args in (["building"], ["built"]):
        getattr(program("calibration/provenance.py"), args[0])()
    else:
        sys.stderr.write(__doc__)
        return 2
    return 0


def start(args):
    try:
        return main(args)
    except Stop as e:
        sys.stderr.write("calibrate: %s\n" % e)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    # Once more from its own file, so that the digest is that of the bytes that do the work.
    sys.exit(program("calibration/calibrate.py").start(sys.argv[1:]))
