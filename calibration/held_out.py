#!/usr/bin/env python3
"""Installs the held-out reference, and checks that its tests do what they should. Nothing is timed.

usage: held_out.py fetch     download and install it (network)
       held_out.py check     check every file, then run the three selections without a network
       held_out.py accept    record what is found now as what is expected

The generator must never be tuned to this project, so until the generator is finished nobody may know
what its tests cost: no time, memory, coverage or count of modules. That is why it is not in
references.json, whose projects `make calibrate` measures, and why this file has its own way to start
a program: `calibrate.run` measures whatever it runs. See "The held-out reference" in
docs/calibration.md.
"""
import collections
import ctypes
import hashlib
import json
import os
import platform
import re
import shutil
import signal
import socket
import stat
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import calibrate as c
from calibrate import Stop

NODE = os.path.join(c.NODE, "bin", "node")
REPORTER = os.path.join(c.HERE, "outcomes-reporter.mjs")
TIMEOUT_S = 600
# Vitest fails a test after 5 s by default. An outcome must not depend on how fast the machine is.
TEST_TIMEOUT_MS = 300_000
TEST_FILE = re.compile(r"\.test\.[cm]?tsx?$")
SPEC_FILE = re.compile(r"\.spec\.[cm]?[jt]sx?$")
# What pnpm writes that depends on the place and time of the installation. Nothing here reads it.
VARIES = {".bin", ".modules.yaml", ".pnpm-workspace-state-v1.json"}


def pins():
    return c.load("held-out.json")


def place(ref):
    return os.path.join(c.STATE, ref["name"])


def this_platform():
    return "%s %s" % (platform.system(), platform.machine())


# --- Installing: the only part that uses the network ------------------------------------------------

def install_arguments(ref):
    """Exactly the lockfile, no code from any package, and only what the tests need."""
    filters = [part for name in ref["installed_packages"] for part in ("--filter", name)]
    return c.INSTALL["pnpm"] + filters


def fetch():
    c.require_tools()
    pin = pins()
    ref = pin["reference"]
    home = place(ref)
    if os.path.lexists(home):
        check_files(ref, home)
        return print("%s already installed" % ref["name"])
    os.makedirs(os.path.join(c.STATE, "cache", "home"), exist_ok=True)
    manager = c.package_manager(ref["package_manager"], pin["package_managers"])
    # It gets its name only when it is complete, so an interrupted installation is never used.
    with tempfile.TemporaryDirectory(dir=c.STATE) as tmp:
        tree = os.path.join(tmp, "tree")
        os.mkdir(tree)
        c.command(["git", "init", "-q"], tree)
        c.command(["git", "fetch", "-q", "--depth", "1", ref["repository"], ref["commit"]], tree)
        c.command(["git", "checkout", "-q", "--detach", ref["commit"]], tree)
        if c.sha256_file(os.path.join(tree, ref["lockfile"])) != ref["lockfile_sha256"]:
            raise Stop("%s: the lockfile is not the pinned one" % ref["name"])
        c.command(manager + install_arguments(ref), tree, log=os.path.join(c.STATE, ref["name"] + ".install.log"))
        os.rename(tree, home)
    shutil.rmtree(os.path.join(c.STATE, "cache"))
    print("%s %s installed" % (ref["name"], ref["version"]))


# --- Checking that everything is what it should be ---------------------------------------------------

def installed_roots(ref):
    return ["node_modules", ref["directory"] + "/node_modules"]


def installed_sha256(ref, home):
    """One hash for every installed file, and for every link and where it leads. It covers contents and
    not permissions."""
    lines, inside = [], os.path.realpath(home) + os.sep

    def refuse(error):
        raise Stop("%s: cannot read what is installed" % ref["name"])
    for root in installed_roots(ref):
        if os.path.islink(os.path.join(home, root)):
            raise Stop("%s: %s is a link" % (ref["name"], root))
        for at, directories, names in os.walk(os.path.join(home, root), onerror=refuse):
            directories[:] = [d for d in directories if d not in VARIES]
            for name in directories + [n for n in names if n not in VARIES]:
                path = os.path.join(at, name)
                shown, mode = os.path.relpath(path, home), os.lstat(path).st_mode
                if stat.S_ISLNK(mode):
                    if os.path.isabs(os.readlink(path)) or not os.path.realpath(path).startswith(inside):
                        raise Stop("%s: %s leads out of the project" % (ref["name"], shown))
                    lines.append((shown.encode(), "-> " + os.readlink(path)))
                elif stat.S_ISREG(mode):
                    lines.append((shown.encode(), c.sha256_file(path)))
                elif not stat.S_ISDIR(mode):
                    raise Stop("%s: %s is neither a file, a link nor a directory" % (ref["name"], shown))
    return hashlib.sha256(b"".join(what.encode() + b"  " + name + b"\n" for name, what in sorted(lines))).hexdigest()


def check_files(ref, home, installed=None):
    """The project's files are those of the pinned commit with nothing added, and with INSTALLED the
    packages are the recorded ones for this platform."""
    again = "Delete .toolchain/calibration/%s to install it again." % ref["name"]
    if not os.path.isdir(home) or os.path.islink(home):
        raise Stop("%s is not installed: use `make held-out`" % ref["name"])
    if c.command(["git", "rev-parse", "HEAD"], home).strip() != ref["commit"]:
        raise Stop("%s is not at the pinned commit. %s" % (ref["name"], again))
    # Ignored files count too: a second node_modules somewhere could replace a package.
    found = set(c.command(["git", "status", "--porcelain", "--untracked-files=all", "--ignored=matching"], home).splitlines())
    # Git's index can hide a changed file, so the contents are compared without it.
    found |= set(c.unlike_commit(home, ref["commit"]))
    extra = found - {"!! %s/" % root for root in installed_roots(ref)}
    if extra:
        raise Stop("%s has files that are not in the pinned commit, or changed ones: %s. %s" % (ref["name"], ", ".join(sorted(extra)[:5]), again))
    if c.sha256_file(os.path.join(home, ref["lockfile"])) != ref["lockfile_sha256"]:
        raise Stop("%s: the lockfile is not the pinned one. %s" % (ref["name"], again))
    got = installed_sha256(ref, home)
    if installed is not None:
        if this_platform() not in installed:
            raise Stop("%s: no recorded installation for %s, which has %s" % (ref["name"], this_platform(), got))
        if got != installed[this_platform()]:
            raise Stop("%s: the installed packages are not the recorded ones for %s: got %s, want %s. %s" % (ref["name"], this_platform(), got, installed[this_platform()], again))
    return got


# --- Which tests -------------------------------------------------------------------------------------

def in_order(paths):
    """By the SHA-256 of the path below the package, as element-web's sample in validation/costs.py."""
    return sorted(paths, key=lambda p: hashlib.sha256(p.encode()).hexdigest())


def paths_sha256(paths):
    return hashlib.sha256("".join(p + "\n" for p in paths).encode()).hexdigest()


def eligible(ref, tracked):
    """The package's unit test files in their fixed order. Every file that is left out has to be a
    declared one, so that none goes missing without a reason."""
    tests = [p for p in tracked if TEST_FILE.search(p)]
    left_out = {p for p in tracked if SPEC_FILE.search(p)}
    if left_out != set(ref["excluded_tests"]):
        raise Stop("%s: the test files left out are not the declared ones: %s" % (ref["name"], ", ".join(sorted(left_out ^ set(ref["excluded_tests"])))))
    if len(tests) != ref["eligible_test_files"]:
        raise Stop("%s has %d eligible test files, not %d" % (ref["name"], len(tests), ref["eligible_test_files"]))
    return in_order(tests)


def selections(ref, order):
    """The first files of the order, for each size."""
    if any(not 0 < n <= len(order) for n in ref["selections"]):
        raise Stop("%s has too few test files for a selection" % ref["name"])
    return {n: order[:n] for n in ref["selections"]}


# --- Running without a network, and without measuring --------------------------------------------------

SOCKET = {"x86_64": (0xC000003E, 41), "aarch64": (0xC00000B7, 198)}


def deny_sockets():
    """For a new process on Linux: the kernel refuses to make a socket from here on, for it and all
    that it starts. Needs no privileges. Pipes between processes still work."""
    arch, call = SOCKET[platform.machine()]
    refuse, allow, kill = 0x00050000 | 1, 0x7FFF0000, 0x80000000  # 1 is EPERM
    program = [
        (0x20, 0, 0, 4), (0x15, 1, 0, arch), (0x06, 0, 0, kill),  # Another instruction set: stop.
        (0x20, 0, 0, 0), (0x15, 1, 0, call), (0x15, 0, 1, 425),   # socket, and io_uring_setup, which could make one.
        (0x06, 0, 0, refuse), (0x06, 0, 0, allow)]
    code = ctypes.create_string_buffer(b"".join(struct.pack("=HBBI", *line) for line in program))

    class Filter(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ushort), ("code", ctypes.c_void_p)]
    libc = ctypes.CDLL(None, use_errno=True)
    libc.prctl.argtypes = [ctypes.c_int] + [ctypes.c_ulong] * 4
    filter_ = Filter(len(program), ctypes.addressof(code))
    if libc.prctl(38, 1, 0, 0, 0) or libc.prctl(22, 2, ctypes.addressof(filter_), 0, 0):  # NO_NEW_PRIVS, SECCOMP
        raise OSError(ctypes.get_errno(), "cannot refuse sockets")


def isolated(args, work, online=False, extra=None):
    """How a program is started with a fixed environment and without a network: its arguments, its whole
    environment, and what the new process does before it."""
    env = dict({"PATH": os.path.join(c.NODE, "bin") + ":/usr/bin:/bin", "HOME": work, "TMPDIR": work, "LC_ALL": "C", "TZ": "UTC", "CI": "1", "NO_COLOR": "1"}, **(extra or {}))
    before = None
    if not online and platform.system() == "Darwin":
        args = ["/usr/bin/sandbox-exec", "-p", "(version 1)(allow default)(deny network*)"] + args
    elif not online:
        before = deny_sockets
    return args, env, before


def start(args, cwd, work, online=False, extra=None):
    """Runs a program as `isolated` says, and returns its exit status and output. No clock and no resource
    usage is read, except to stop it after TIMEOUT_S."""
    args, env, before = isolated(args, work, online, extra)
    with tempfile.TemporaryFile() as out:
        child = subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, start_new_session=True, preexec_fn=before)
        try:
            child.wait(TIMEOUT_S)
        except subprocess.TimeoutExpired:
            raise Stop("%s did not finish within %d s" % (os.path.basename(args[0]), TIMEOUT_S))
        finally:
            # Whatever it started goes too. The group is gone already when nothing is left.
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            child.wait()
        out.seek(0)
        return child.returncode, out.read().decode("utf-8", "replace")


CONNECT = "require('net').connect(+process.argv[1], '127.0.0.1').on('connect', () => { console.log('connected'); process.exit() }).on('error', e => { console.log(e.code); process.exit() })"


def require_offline(work):
    """The restriction works here: a server on this machine can be reached without it, and not with it."""
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        args = [NODE, "-e", CONNECT, str(server.getsockname()[1])]
        said = [start(args, work, work, online=online)[1].strip() for online in (True, False)]
    if said != ["connected", "EPERM"]:
        raise Stop("cannot show that the tests run without a network: %s" % said)


def vitest(ref, home):
    return [NODE, os.path.join(home, "node_modules", "vitest", "vitest.mjs")], os.path.join(home, ref["directory"])


def require_same_files(ref, home, order, work):
    """Vitest, with the project's own settings, finds exactly the eligible files."""
    program, package = vitest(ref, home)
    listed = os.path.join(work, "files.json")
    status, text = start(program + ["list", "--filesOnly", "--json=" + listed], package, work)
    if status != 0 or not os.path.exists(listed):
        raise Stop("%s: Vitest cannot list its test files:\n%s" % (ref["name"], text[-2000:]))
    with open(listed, encoding="utf-8") as f:
        found = [os.path.relpath(os.path.realpath(entry["file"]), os.path.realpath(package)) for entry in json.load(f)]
    if sorted(found) != sorted(order):
        raise Stop("%s: Vitest finds other test files: %s" % (ref["name"], ", ".join(sorted(set(found) ^ set(order))) or "one of them twice"))


def run_tests(ref, home, files, work):
    program, package = vitest(ref, home)
    report = os.path.join(work, "outcomes.json")
    if os.path.exists(report):
        os.remove(report)
    # --no-cache: Vitest would otherwise keep how long each file took, and order the next run by it.
    status, text = start(program + ["run", "--no-cache", "--testTimeout=%d" % TEST_TIMEOUT_MS, "--reporter=" + REPORTER] + files, package, work, extra={"REDLINE_OUTCOMES": report})
    try:
        with open(report, encoding="utf-8") as f:
            said = json.load(f)
    except (OSError, ValueError):
        raise Stop("%s: Vitest exited with %d and reported nothing:\n%s" % (ref["name"], status, text[-2000:]))
    return outcomes(ref, status, said, files)


def outcomes(ref, status, report, files):
    """What each test file did, or a Stop if the run was not a clean one of exactly FILES."""
    def exactly(value, *keys):
        if set(value) != set(keys):
            raise Stop("the report has other fields than names and outcomes: %s" % ", ".join(sorted(set(value) ^ set(keys))))
    exactly(report, "reason", "unhandled_errors", "files")
    found, wrong = {}, ["not in a test: " + e for e in report["unhandled_errors"]]
    for file in report["files"]:
        exactly(file, "path", "state", "errors", "tests")
        if file["path"] in found:
            raise Stop("%s: %s ran twice" % (ref["name"], file["path"]))
        wrong += ["%s: %s" % (file["path"], e) for e in file["errors"]]
        for test in file["tests"]:
            exactly(test, "name", "state", "errors")
            if test["state"] not in ("passed", "skipped", "todo"):
                wrong.append("%s: %s: %s: %s" % (file["path"], test["name"], test["state"], "; ".join(test["errors"])))
        # A file whose tests are all skipped is itself "skipped", which no eligible one is.
        if file["state"] != "passed":
            wrong.append("%s: %s" % (file["path"], file["state"]))
        states = collections.Counter(t["state"] for t in file["tests"])
        lines = sorted("%s\t%s\n" % (t["state"], json.dumps(t["name"])) for t in file["tests"])
        found[file["path"]] = {
            "passed": states["passed"], "not_run": sorted(t["name"] for t in file["tests"] if t["state"] != "passed"),
            "outcomes_sha256": hashlib.sha256("".join(lines).encode()).hexdigest()}
    if sorted(found) != sorted(files):
        raise Stop("%s: other test files ran than the selected ones: %s" % (ref["name"], ", ".join(sorted(set(found) ^ set(files)))))
    if wrong or status != 0 or report["reason"] != "passed":
        raise Stop("%s: Vitest exited with %d (%s):\n  %s" % (ref["name"], status, report["reason"], "\n  ".join(wrong[:20])))
    return found


# --- What is expected --------------------------------------------------------------------------------

def expected(ref):
    """What is recorded, which counts only for the commit that it was recorded from."""
    try:
        want = c.load("expected", ref["name"] + ".json")
    except FileNotFoundError:
        raise Stop("nothing is recorded about the held-out reference: use `held_out.py accept`")
    if want.get("commit") != ref["commit"]:
        raise Stop("%s: what is recorded is about commit %s, not the pinned %s" % (ref["name"], want.get("commit"), ref["commit"]))
    return want


def summary(chosen, by_file):
    """What identifies each selection, and what its tests should do together."""
    return {str(n): {
        "files": n, "paths_sha256": paths_sha256(files), "passed": sum(by_file[p]["passed"] for p in files), "not_run": sum(len(by_file[p]["not_run"]) for p in files),
    } for n, files in chosen.items()}


def record(chosen, by_file):
    order = chosen[max(chosen)]
    return {"selections": summary(chosen, by_file), "files": [dict(path=p, **by_file[p]) for p in order]}


def require_selections(want, chosen):
    """The selections are the frozen ones. Known before any test runs."""
    frozen = [f["path"] for f in want["files"]]
    if {str(n) for n in chosen} != set(want["selections"]):
        raise Stop("the selections are not those of the frozen sizes")
    for n, files in chosen.items():
        if files != frozen[:n] or paths_sha256(files) != want["selections"][str(n)]["paths_sha256"]:
            raise Stop("the selection of %d test files is not the frozen one" % n)


def require_outcomes(want, n, found):
    recorded = {f["path"]: {k: v for k, v in f.items() if k != "path"} for f in want["files"][:n]}
    wrong = ["%s: found %s, expected %s" % (p, json.dumps(found.get(p)), json.dumps(recorded.get(p))) for p in sorted(set(found) | set(recorded)) if found.get(p) != recorded.get(p)]
    total, whole = summary({n: sorted(found)}, found)[str(n)], want["selections"][str(n)]
    wrong += ["%s: found %s, expected %s" % (k, total[k], whole[k]) for k in ("files", "passed", "not_run") if total[k] != whole[k]]
    if wrong:
        raise Stop("the selection of %d test files did not do what is recorded:\n  %s" % (n, "\n  ".join(wrong[:20])))


def examine(ref, want=None):
    """Runs every selection. With WANT, each has to be exactly what is recorded."""
    home = place(ref)
    before = check_files(ref, home, want and want["installed_sha256"])
    order = eligible(ref, [os.path.relpath(p, ref["directory"]) for p in c.committed(home, ref["commit"], ref["directory"])])
    chosen, by_file = selections(ref, order), {}
    if want:
        require_selections(want, chosen)
    with tempfile.TemporaryDirectory(dir=c.STATE) as work:
        require_offline(work)
        require_same_files(ref, home, order, work)
        for n, files in chosen.items():
            found = run_tests(ref, home, files, work)
            if want:
                require_outcomes(want, n, found)
            for path, facts in found.items():
                if by_file.setdefault(path, facts) != facts:
                    raise Stop("%s: %s did not do the same in every selection" % (ref["name"], path))
            total = summary({n: files}, found)[str(n)]
            print("%2d test files: %d tests passed, %d not run by the project's own choice, 0 failed" % (n, total["passed"], total["not_run"]))
    if check_files(ref, home) != before:
        raise Stop("%s: running the tests changed the installed packages" % ref["name"])
    return before, record(chosen, by_file)


def check():
    c.require_tools()
    ref = pins()["reference"]
    examine(ref, expected(ref))
    print("%s %s is the pinned one on %s, and its tests did what is recorded, without a network." % (ref["name"], ref["version"], this_platform()))


def accept():
    c.require_tools()
    ref = pins()["reference"]
    installed, found = examine(ref)
    try:
        known = expected(ref)["installed_sha256"]
    except Stop:
        known = {}  # None yet, or about another commit: that says nothing about this one.
    with open(os.path.join(c.HERE, "expected", ref["name"] + ".json"), "w", encoding="utf-8") as f:
        f.write(json.dumps(dict({"commit": ref["commit"], "installed_sha256": dict(sorted(dict(known, **{this_platform(): installed}).items()))}, **found), indent=2, ensure_ascii=False) + "\n")
    print("Recorded in calibration/expected/%s.json. Review the change." % ref["name"])


def main(args):
    commands = {("fetch",): fetch, ("check",): check, ("accept",): accept}
    if tuple(args) not in commands:
        print(__doc__.strip().split("\n\n")[1], file=sys.stderr)
        return 2
    try:
        commands[tuple(args)]()
    except Stop as problem:
        print("held-out: %s" % problem, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
