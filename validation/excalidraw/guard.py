"""Runs one sandboxed command for the private Excalidraw replay and shows that nothing it started is left.

    with guard.Guard(profile) as g:
        g.start(["pnpm", "test:typecheck"], cwd=worktree, env=env)
        ended = g.wait(timeout=900)

Only for the offline replay of docs/excalidraw-local.md on macOS ARM64. Not part of the benchmark.

pnpm puts what it starts in other process groups and sessions, and one of its helpers ignores signals. So
neither a group nor a session finds everything. A sandbox does: every descendant inherits it, and none can
leave it. Finding and killing are kept apart, and a process dies only if both agree that it is ours:

- Finding. Each guard adds two random names to the profile, and lets the sandbox look up only one. A process
  that is refused the other and granted this one is in the sandbox of this guard.
- Killing. This process signals nothing but the command, its own child. For the rest it gives pids to a small
  shell that it started in the sandbox before the command. The profile lets that shell signal only its own
  sandbox, so for a wrong or reused pid the kernel refuses.

What this rests on, and does not cover:
- `sandbox_check` is not documented by Apple. Every guard first tries all of this on processes of its own, one
  outside the sandbox, and refuses to start anything unless only the one inside dies.
- The profile must deny by default, or a program could ask launchd to start something outside the sandbox. It
  must allow /bin/sh.
- The command can kill the shell. What is left then stays, and the guard fails.
- If this process is killed with SIGKILL, nothing is cleaned up.
- A program that forks faster than it can be stopped makes cleanup fail after a time limit.
"""
import collections
import ctypes
import errno
import fcntl
import math
import os
import platform
import re
import secrets
import selectors
import signal
import subprocess
import threading
import time

SANDBOX = "/usr/bin/sandbox-exec"
TICK = 0.02
CLEANUP_SECONDS = 10
MOST_OUTPUT = 64 << 20
STOPPING = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)

# Starts the shell that kills, tells its pid and then becomes the command. The shell reads pids from what was
# our input, and ends when that is closed. It is no child of the command, which has no input.
SHELL = r'''
exec 3<&0 </dev/null
(
    {
        trap "" HUP INT QUIT TERM
        while read -r pid; do
            case $pid in "" | *[!0-9]* | 0* | 1) continue ;; esac
            kill -0 "$pid" && kill -KILL "$pid"
        done
    } <&3 >/dev/null 2>&1 &
    echo "$!"
)
exec 3<&-
exec "$@"
'''


class Unsupported(Exception):
    """The guard cannot work here, so the command was not started."""


class CleanupFailed(Exception):
    """It could not be shown that everything ended. Do not use the result, and look at the machine."""


Process = collections.namedtuple("Process", "pid unique version")

# returncode: of the command, as in `subprocess`. leftovers: how many descendants outlived it and had to be
# killed. timed_out, interrupted (by `interrupt_when`) and too_much_output say why it was stopped.
Ended = collections.namedtuple("Ended", "returncode stdout stderr leftovers timed_out interrupted too_much_output")


class Kernel:
    """What the guard asks about processes. Nothing here can change one, and nothing needs privileges."""

    def __init__(self):
        if platform.system() != "Darwin" or platform.machine() != "arm64":
            raise Unsupported("only macOS on ARM64")
        try:
            self.proc = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
            box = ctypes.CDLL("/usr/lib/system/libsystem_sandbox.dylib", use_errno=True)
            self.check = box.sandbox_check
            # A name to look up, without a line in the system's log.
            self.by_name = 2 | ctypes.c_int.in_dll(box, "SANDBOX_CHECK_NO_REPORT").value
        except (OSError, AttributeError, ValueError):
            raise Unsupported("this macOS lacks a call that the guard needs") from None
        # The name is a variable argument, which ARM64 passes differently. So it is left out here.
        self.check.argtypes, self.check.restype = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int], ctypes.c_int

    def pids(self):
        """Every process at one moment, those that ended but were not waited for included."""
        room = self.proc.proc_listallpids(None, 0) + 512
        buffer = (ctypes.c_int * room)()
        count = self.proc.proc_listallpids(buffer, ctypes.sizeof(buffer))
        if not 0 < count < room:
            raise CleanupFailed("the processes cannot be listed")
        return buffer[:count]

    def identify(self, pid):
        """The process now at `pid`, or None once it has ended. Its version changes when it runs another program."""
        info = (ctypes.c_uint64 * 7)()  # PROC_PIDUNIQIDENTIFIERINFO
        ctypes.set_errno(0)
        count = self.proc.proc_pidinfo(pid, 17, ctypes.c_uint64(0), info, ctypes.sizeof(info))
        if count != ctypes.sizeof(info):
            if count <= 0 and ctypes.get_errno() == errno.ESRCH:
                return None
            raise CleanupFailed("a process identity cannot be checked")
        return Process(pid, info[2], info[4] & 0xFFFFFFFF)

    def may_look_up(self, pid, name):
        """True or False, or None when there is no clear answer."""
        return {0: True, 1: False}.get(self.check(pid, b"mach-lookup", self.by_name, ctypes.c_char_p(name.encode())))


class Guard:
    """One command. Must be used in the main thread, and with `with`."""

    def __init__(self, profile):
        if "(deny default)" not in profile or re.search(r"allow\s+default|no-sandbox", profile):
            raise ValueError("the profile must deny by default, and let nothing out of the sandbox")
        self.kernel = Kernel()
        self.granted = "redline.guard." + secrets.token_hex(16)
        self.refused = self.granted + ".refused"
        # The last rule that matches decides, so these hold whatever the profile says before them.
        self.profile = "\n".join([
            profile,
            '(deny mach-lookup (global-name "%s"))' % self.refused,
            '(allow mach-lookup (global-name "%s"))' % self.granted,
            "(deny signal)",
            "(allow signal (target same-sandbox))",
            "",
        ])
        self.child, self.shell, self.stopped_by = None, None, None
        self.entered, self.started, self.previous = False, False, {}

    def __enter__(self):
        if self.entered or threading.current_thread() is not threading.main_thread():
            raise RuntimeError("a guard is for one command, in the main thread")
        self.entered = True
        # A signal is only noted, so that it can never arrive between starting a command and guarding it.
        for number in STOPPING:
            self.previous[number] = signal.signal(number, self.note)
        try:
            self.prove()
        except BaseException:
            self.restore()
            raise
        return self

    def __exit__(self, kind, *_):
        try:
            self.clean()
        finally:
            self.restore()
            self.close()
        if kind is None:
            self.stop()

    def note(self, number, _):
        self.stopped_by = self.stopped_by or number

    def restore(self):
        self.started = True  # No start after leaving the context, even if no command was run.
        for number, handler in self.previous.items():
            signal.signal(number, handler)

    def stop(self):
        """Ends this process as the signal that it got would have."""
        if self.stopped_by == signal.SIGINT:
            raise KeyboardInterrupt
        if self.stopped_by:
            raise SystemExit(128 + self.stopped_by)

    def close(self):
        """Closing its input also ends the shell."""
        if self.child:
            for stream in (self.child.stdin, self.child.stdout, self.child.stderr):
                stream.close()

    def prove(self):
        """Tries the guard on two processes of its own, each of which ends when this process closes a pipe."""
        kept, outside = [], None
        try:
            outside = subprocess.Popen(["/bin/cat"], cwd="/", env={}, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            kept.append(outside.stdin.close)
            read, write = os.pipe()
            kept.append(lambda: os.close(write))
            try:
                number = fcntl.fcntl(read, fcntl.F_DUPFD_CLOEXEC, 40)  # Above those that the shell uses.
            finally:
                os.close(read)
            try:
                self.launch(["/bin/sh", "-c", "read -r line <&%d" % number], "/", {"PATH": "/usr/bin:/bin"}, (number,))
            finally:
                os.close(number)
            inside = self.child
            ours, found, end = {inside.pid, self.shell.pid}, None, time.monotonic() + CLEANUP_SECONDS
            while found != ours:  # It gives no clear answer while it turns into another program.
                found = {p.pid for p in self.scan()[0]}
                if found - ours or time.monotonic() > end:
                    raise Unsupported("the guard does not find exactly its own processes")
            # The shell checks permission with signal 0 before each kill. Both targets are
            # unreaped direct children. Neither pid can be recycled during this check.
            self.request(outside.pid)
            self.request(inside.pid)
            if inside.wait(CLEANUP_SECONDS) != -signal.SIGKILL:
                raise Unsupported("the guard does not stop its own process")
            outside.stdin.close()
            if outside.wait(CLEANUP_SECONDS) != 0:
                raise Unsupported("the sandbox does not protect other processes")
            self.clean()
        except (OSError, CleanupFailed, subprocess.TimeoutExpired):
            raise Unsupported("the guard cannot check itself") from None
        finally:
            for close in kept:
                close()
            self.close()
            for child in (outside, self.child):
                try:
                    if child:
                        child.wait(CLEANUP_SECONDS)
                except subprocess.TimeoutExpired:
                    pass  # Only after a failure, which is already being reported. It is never killed.
        self.child, self.shell = None, None

    def launch(self, command, cwd, env, pass_fds=()):
        self.child = subprocess.Popen([SANDBOX, "-p", self.profile, "/bin/sh", "-c", SHELL, "sh"] + list(command), cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0, start_new_session=True, pass_fds=pass_fds)
        os.set_blocking(self.child.stdin.fileno(), False)
        # The first line is the pid of the shell. The command starts only after it, so it cannot write one.
        line, end = b"", time.monotonic() + CLEANUP_SECONDS
        with selectors.DefaultSelector() as ready:
            ready.register(self.child.stdout, selectors.EVENT_READ)
            while not line.endswith(b"\n"):
                byte = os.read(self.child.stdout.fileno(), 1) if ready.select(max(0, end - time.monotonic())) else b""
                if not byte or len(line) > 10:
                    raise Unsupported("the sandbox did not start, so neither did the command")
                line += byte
        self.shell = self.kernel.identify(int(line)) if line.strip().isdigit() else None
        if self.shell not in self.scan()[0]:
            raise Unsupported("the shell in the sandbox cannot be found")

    def scan(self):
        """This guard's processes, the pids that had already ended, and how many gave no clear answer."""
        marked, ended, unclear = [], set(), 0
        for pid in self.kernel.pids():
            process = self.kernel.identify(pid)
            if process is None:
                ended.add(pid)
                continue
            # In this order. A process can enter a sandbox at any moment, but never leave one. So one that is
            # refused the first name is in its sandbox for good, and only ours then grants the second. Asked
            # the other way round, a stranger that enters its own sandbox in between would pass for ours.
            refused = self.kernel.may_look_up(pid, self.refused)
            granted = self.kernel.may_look_up(pid, self.granted)
            # The same process before and after, or the answers may be about another.
            if refused is None or granted is None or self.kernel.identify(pid) != process:
                unclear += 1
            elif granted and not refused:
                # This process is outside the sandbox. If it seems to be inside, the answers mean nothing.
                if pid == os.getpid():
                    raise CleanupFailed("the sandbox cannot be told from other processes")
                marked.append(process)
        return marked, ended, unclear

    def request(self, pid):
        """Asks the shell in the sandbox to kill `pid`. The kernel refuses unless it is in there too."""
        if pid <= 1 or pid == os.getpid():
            raise CleanupFailed("the guard was about to ask for a wrong process")
        message = b"%d\n" % pid
        try:
            if self.child.stdin.write(message) != len(message):
                raise CleanupFailed("the helper did not receive a complete request")
        except (OSError, ValueError):
            raise CleanupFailed("the helper cannot be reached") from None

    def clean(self):
        """Has everything killed that this guard started. Returns how many processes that took.

        It is over after a scan that found none, had a clear answer for every process, and met no ended one
        that the scan before had not met. Every process was then alive and not ours after the list was made,
        or had ended before it was. So none of ours existed at that moment, and only ours start others.
        """
        asked, before, end = set(), set(), time.monotonic() + CLEANUP_SECONDS
        while True:
            # Before the sandbox applies, the command is known only as our child. It is not waited for yet,
            # so its pid cannot belong to another process.
            if self.child and self.child.poll() is None:
                self.child.kill()
                try:
                    self.child.wait(CLEANUP_SECONDS)
                except subprocess.TimeoutExpired:
                    raise CleanupFailed("the command does not end") from None
            marked, ended, unclear = self.scan()
            others = [p for p in marked if p != self.shell]
            certain = not unclear and ended <= before
            if certain and self.shell and self.shell not in marked and not self.child.stdin.closed:
                raise CleanupFailed("the helper disappeared before cleanup")
            if not marked and certain:
                return len(asked)
            if time.monotonic() > end:
                raise CleanupFailed("processes of the command may still be running")
            if not others and certain:
                self.child.stdin.close()  # Only the shell is left, and this ends it.
            for process in others:
                self.request(process.pid)
                asked.add(process.unique)
            before = ended
            time.sleep(TICK / 4)

    def start(self, command, cwd, env):
        """Starts `command` in the sandbox, with no input and with its output kept for `wait`."""
        if not self.entered or self.started:
            raise RuntimeError("a guard is for one command, inside `with`")
        self.started = True
        self.launch(command, cwd, env)

    def wait(self, timeout, settle=2, interrupt_when=None, grace=15):
        """Waits at most `timeout` seconds, stops whatever is left and returns what happened.

        Descendants have `settle` seconds to end by themselves after the command. Once `interrupt_when()` is
        true, the command alone gets SIGINT, and has `grace` seconds. SIGINT, SIGTERM or SIGHUP for this
        process stops everything, and then raises KeyboardInterrupt or SystemExit.
        """
        if not all(isinstance(s, (int, float)) and math.isfinite(s) and s >= 0 for s in (timeout, settle, grace)):
            raise ValueError("every limit must be a number of seconds")
        if not self.child or self.child.returncode is not None:
            raise RuntimeError("no command is running")
        output = {self.child.stdout: bytearray(), self.child.stderr: bytearray()}
        timed_out = interrupted = False
        end, settled = time.monotonic() + timeout, None
        with selectors.DefaultSelector() as ready:
            for stream in output:
                os.set_blocking(stream.fileno(), False)
                ready.register(stream, selectors.EVENT_READ)
            while True:
                self.read(ready, output)
                too_much = sum(map(len, output.values())) > MOST_OUTPUT
                now = time.monotonic()
                if self.stopped_by or too_much:
                    break
                if self.child.poll() is None:
                    if now > end:
                        timed_out = True
                        break
                    if interrupt_when and not interrupted and interrupt_when():
                        interrupted, end = True, min(end, time.monotonic() + grace)
                        self.child.send_signal(signal.SIGINT)
                else:
                    settled = settled or now + settle
                    if now > settled or not [p for p in self.scan()[0] if p != self.shell]:
                        break
            # Stopped early, so what was still running did not outlive the command.
            early = self.child.poll() is None
            leftovers = self.clean()
            # Nobody is left to write, so what remains ends at once unless something else holds the pipe.
            end = time.monotonic() + CLEANUP_SECONDS
            while ready.get_map() and not too_much:
                self.read(ready, output)
                too_much = sum(map(len, output.values())) > MOST_OUTPUT
                if time.monotonic() > end:
                    raise CleanupFailed("something still holds the output of the command")
        self.stop()
        return Ended(self.child.returncode, bytes(output[self.child.stdout]), bytes(output[self.child.stderr]), 0 if early else leftovers, timed_out, interrupted, too_much)

    @staticmethod
    def read(ready, output):
        """Takes what is there, without waiting longer than one tick."""
        if not ready.get_map():
            time.sleep(TICK)
        for key, _ in ready.select(TICK) if ready.get_map() else ():
            data = os.read(key.fd, 1 << 16)
            output[key.fileobj] += data
            if not data:
                ready.unregister(key.fileobj)
