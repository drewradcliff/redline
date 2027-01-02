#!/usr/bin/env python3
"""Tests of guard.py against a made-up system. No process is started, looked at or signalled.

`World` has the processes, the sandboxes and the rule that a signal from inside one stays inside. It notes a
request for a stranger, so a test can tell a refusal by the kernel from a guard that never asked.
"""
import ast
import errno
import itertools
import os
import signal
import subprocess
import sys
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import guard

PROFILE = '(version 1)(deny default)(allow process-exec (literal "/bin/sh"))'
OURS, OTHER, OUTSIDE = "ours", "another sandbox", None


class World:
    """Stands in for `guard.Kernel` and `subprocess.Popen`."""

    def __init__(self, test):
        self.test, self.numbers, self.processes, self.zombies = test, itertools.count(os.getpid() + 100), {}, set()
        self.asked, self.refused, self.direct, self.commands = [], [], [], []
        self.kernel_protects, self.shell_works, self.listing_works = True, True, True
        self.on_scan, self.answers, self.command, self.shell_stays = [], {}, lambda child: None, False
        self.kill_status = -signal.SIGKILL
        self.add(1, OUTSIDE)
        self.add(os.getpid(), OUTSIDE)

    def add(self, pid=None, sandbox=OURS, **more):
        pid = pid or next(self.numbers)
        self.processes[pid] = types.SimpleNamespace(pid=pid, unique=next(self.numbers), version=1, sandbox=sandbox, respawn=0, **more)
        return pid

    def end(self, pid, status=0):
        process = self.processes.pop(pid, None)
        if process and getattr(process, "child", None):
            process.child.ended = status
        if process and process.respawn:
            self.processes[self.add()].respawn = process.respawn - 1

    def signal(self, pid):
        """What `kill -KILL` in the sandbox does."""
        self.asked.append(pid)
        if pid in self.processes:
            if self.processes[pid].sandbox == OURS or not self.kernel_protects:
                self.end(pid, self.kill_status)
            else:
                self.refused.append(pid)

    # guard.Kernel

    def pids(self):
        if not self.listing_works:
            raise guard.CleanupFailed("the processes cannot be listed")
        listed = list(self.processes) + list(self.zombies)
        if self.on_scan:
            self.on_scan.pop(0)()
        return listed

    def identify(self, pid):
        process = self.processes.get(pid)
        return process and guard.Process(pid, process.unique, process.version)

    def may_look_up(self, pid, name):
        if pid in self.answers:
            return self.answers[pid](name)
        sandbox = self.processes[pid].sandbox if pid in self.processes else OTHER
        return sandbox is OUTSIDE or sandbox == OURS and not name.endswith(".refused")

    # subprocess.Popen

    def popen(self, command, **options):
        return Child(self, command, options)


class Child:
    def __init__(self, world, command, options):
        self.world, self.returncode, self.ended, self.shell = world, None, None, None
        world.commands.append((command, options))
        self.stdin, self.open = self, True
        sandboxed = command[0] == guard.SANDBOX
        self.pid = world.add(sandbox=OURS if sandboxed else OUTSIDE, child=self)
        self.stdout = self.stderr = None
        if sandboxed:
            self.null = os.open(os.devnull, os.O_WRONLY)
            world.test.addCleanup(os.close, self.null)
            (self.stdout, self.out), (self.stderr, self.err) = self.pipe(), self.pipe()
            self.shell = world.add()
            os.write(self.out, b"%d\n" % self.shell)
            if "read -r line" not in command[-1]:  # Not the guard's trial of itself.
                world.command(self)

    def pipe(self):
        read, write = os.pipe()
        end = os.fdopen(write, "wb", 0)
        self.world.test.addCleanup(end.close)
        return os.fdopen(read, "rb", 0), end.fileno()

    def finish(self, status=0):
        """The command ends by itself, and with it its output."""
        self.world.end(self.pid, status)

    # Its input, which the shell reads.

    def fileno(self):
        return self.null

    @property
    def closed(self):
        return not self.open

    def write(self, data):
        if not self.open:
            raise ValueError("closed")
        self.world.test.assertRegex(data, rb"\A[1-9][0-9]*\n\Z")
        if self.shell not in self.world.processes:
            raise BrokenPipeError
        if self.world.shell_works:
            self.world.signal(int(data))
        return len(data)

    def close(self):
        self.open = False
        if self.shell:
            if not self.world.shell_stays:
                self.world.end(self.shell)
        elif self.ended is None:
            self.world.end(self.pid)

    # The child itself.

    def poll(self):
        if self.returncode is None and self.ended is not None:
            self.returncode = self.ended
        return self.returncode

    def wait(self, timeout):  # The limit is no option: a wait without one could last forever.
        if self.poll() is None:
            raise subprocess.TimeoutExpired("command", timeout)
        return self.returncode

    def kill(self):
        self.send_signal(signal.SIGKILL)

    def send_signal(self, number):
        self.world.test.assertIsNone(self.returncode, "a pid that may belong to another process was signalled")
        self.world.direct.append((self.pid, number))
        if number == signal.SIGKILL:
            self.world.end(self.pid, -number)
        elif getattr(self, "on_interrupt", None):
            self.on_interrupt()


class GuardTest(unittest.TestCase):
    def setUp(self):
        self.world = World(self)

        def forbidden(*_, **__):
            raise AssertionError("a test reached the real system")
        for target, name, new in (
            (guard, "Kernel", lambda: self.world), (guard.subprocess, "Popen", lambda *a, **o: self.world.popen(*a, **o)), (guard, "CLEANUP_SECONDS", .3), (guard, "TICK", .001),
            (os, "kill", forbidden), (os, "killpg", forbidden), (guard.ctypes, "CDLL", forbidden), (os, "posix_spawn", forbidden), (os, "fork", forbidden),
        ):
            patch = mock.patch.object(target, name, new)
            patch.start()
            self.addCleanup(patch.stop)

    def run_guarded(self, command, timeout=5, inside=None, **limits):
        """`command(child)` says what the command does when it starts, and `inside(guard)` what happens then."""
        self.world.command = command
        with guard.Guard(PROFILE) as g:
            self.world.asked.clear()
            self.world.refused.clear()
            g.start(["command", "argument"], "/work", {"A": "b"})
            if inside:
                inside(g)
            return g.wait(timeout, settle=.02, **limits)

    def strangers(self):
        return {self.world.add(sandbox=s): s for s in (OUTSIDE, OTHER, OUTSIDE)}

    def only_strangers(self, strangers=()):
        self.assertEqual(set(self.world.processes), {1, os.getpid(), *strangers})
        self.assertEqual(self.world.refused, [])

    # What a command can leave

    def test_command_that_leaves_nothing(self):
        def command(child):
            os.write(child.out, b"out")
            os.write(child.err, b"err")
            os.close(os.dup(child.out))
            child.finish(3)
        strangers = self.strangers()
        # The pipes end with the command in reality. Here the test holds them, so they are closed on the way.
        ended = self.run_guarded(lambda child: (command(child), self.hang_up(child)))
        self.assertEqual(ended, guard.Ended(3, b"out", b"err", 0, False, False, False))
        self.assertEqual((self.world.asked, self.world.direct), ([], []))
        self.only_strangers(strangers)

    def hang_up(self, child):
        """Nothing holds the output any more."""
        null = os.open(os.devnull, os.O_WRONLY)
        for end in (child.out, child.err):
            os.dup2(null, end)
        os.close(null)

    def test_descendants_that_outlive_the_command(self):
        left = []
        strangers = self.strangers()
        ended = self.run_guarded(lambda child: (left.extend(self.world.add() for _ in range(3)), child.finish(), self.hang_up(child)))
        self.assertEqual((ended.returncode, ended.leftovers), (0, 3))
        self.assertEqual(sorted(self.world.asked), left)
        self.assertEqual(self.world.direct, [])
        self.only_strangers(strangers)

    def test_descendant_that_ends_in_time(self):
        def command(child):
            pid = self.world.add()
            self.world.on_scan = [lambda: None] * 2 + [lambda: self.world.end(pid)]
            child.finish()
            self.hang_up(child)
        ended = self.run_guarded(command)
        self.assertEqual((ended.leftovers, self.world.asked), (0, []))
        self.only_strangers()

    def test_process_that_starts_another_as_it_dies(self):
        def command(child):
            self.world.processes[self.world.add()].respawn = 4
            child.finish()
            self.hang_up(child)
        self.assertEqual(self.run_guarded(command).leftovers, 5)
        self.only_strangers()

    def test_timeout(self):
        ended = self.run_guarded(lambda child: (self.world.add(), self.hang_up(child)), timeout=.05)
        self.assertEqual((ended.returncode, ended.timed_out, ended.leftovers), (-signal.SIGKILL, True, 0))
        self.assertEqual([number for _, number in self.world.direct], [signal.SIGKILL])
        self.only_strangers()

    def test_interrupting_the_command(self):
        def command(child):
            self.world.add()
            child.on_interrupt = lambda: child.finish(-signal.SIGINT)
            self.hang_up(child)
        ended = self.run_guarded(command, interrupt_when=lambda: True)
        self.assertEqual((ended.returncode, ended.interrupted, ended.timed_out, ended.leftovers), (-signal.SIGINT, True, False, 1))
        self.assertEqual([number for _, number in self.world.direct], [signal.SIGINT])
        self.only_strangers()

    def test_interrupt_that_is_ignored(self):
        ended = self.run_guarded(self.hang_up, interrupt_when=lambda: True, grace=.05)
        self.assertEqual((ended.returncode, ended.interrupted, ended.timed_out), (-signal.SIGKILL, True, True))
        self.assertEqual([number for _, number in self.world.direct], [signal.SIGINT, signal.SIGKILL])
        self.only_strangers()

    def test_too_much_output(self):
        with mock.patch.object(guard, "MOST_OUTPUT", 10):
            ended = self.run_guarded(lambda child: os.write(child.out, b"x" * 11))
        self.assertTrue(ended.too_much_output)
        self.only_strangers()

    def test_output_that_something_else_holds(self):
        with self.assertRaisesRegex(guard.CleanupFailed, "still holds"):
            self.run_guarded(lambda child: child.finish())

    def test_signal_for_this_process(self):
        for number, error in ((signal.SIGINT, KeyboardInterrupt), (signal.SIGTERM, SystemExit), (signal.SIGHUP, SystemExit)):
            before = signal.getsignal(number)
            with self.subTest(number), self.assertRaises(error):
                self.run_guarded(lambda child: (self.world.add(), self.hang_up(child)), inside=lambda g: signal.getsignal(number)(number, None), interrupt_when=lambda: self.fail("it went on"))
            self.assertEqual(signal.getsignal(number), before)
            self.only_strangers()

    def test_signal_after_the_command_is_not_lost(self):
        self.world.command = lambda child: (child.finish(), self.hang_up(child))
        with self.assertRaises(KeyboardInterrupt), guard.Guard(PROFILE) as g:
            g.start(["command"], "/", {})
            g.wait(5)
            signal.getsignal(signal.SIGINT)(signal.SIGINT, None)

    def test_error_in_the_launcher(self):
        with self.assertRaises(ZeroDivisionError):
            self.run_guarded(lambda child: self.world.add(), inside=lambda g: 1 / 0)
        self.only_strangers()

    # Who may be asked for

    def test_stranger_that_enters_its_own_sandbox_during_a_scan(self):
        """Once the guard asked the other way round, and took such a process for its own."""
        stranger = self.world.add(sandbox=OUTSIDE)
        g = guard.Guard(PROFILE)
        for outside in range(4):
            asked = []
            self.world.answers[stranger] = lambda name: asked.append(name) or len(asked) <= outside
            with self.subTest(outside=outside):
                self.assertEqual(g.scan()[0], [])
                self.assertEqual(len(asked), 2)

    def test_pid_that_is_reused_after_the_scan(self):
        """The kernel refuses, and the guard does not count on its own check alone."""
        def command(child):
            pid = self.world.add()
            reuse = lambda: (self.world.end(pid), self.world.add(pid, OUTSIDE))
            real, self.reused = self.world.signal, pid
            self.world.signal = lambda asked: (reuse() if asked == pid and not self.world.asked else None, real(asked))
            child.finish()
            self.hang_up(child)
        self.run_guarded(command)
        self.assertEqual(self.world.refused, [self.reused])
        self.assertIn(self.reused, self.world.processes)

    def test_no_clear_answer(self):
        for answer in (lambda name: None, lambda name: None if name.endswith(".refused") else True, lambda name: False if name.endswith(".refused") else None):
            self.world = World(self)
            pid = []
            with self.assertRaises(guard.CleanupFailed):
                self.run_guarded(lambda child: (pid.append(self.world.add()), self.world.answers.update({pid[0]: answer}), child.finish(), self.hang_up(child)))
            self.assertEqual(self.world.asked, [])

    def test_identity_that_changes_during_a_scan(self):
        pid = []

        def changing(name):
            self.world.processes[pid[0]].version += 1
            return not name.endswith(".refused")
        with self.assertRaises(guard.CleanupFailed):
            self.run_guarded(lambda child: (pid.append(self.world.add()), self.world.answers.update({pid[0]: changing}), child.finish(), self.hang_up(child)))
        self.assertEqual(self.world.asked, [])

    def test_this_process_seems_to_be_ours(self):
        """Then the answers mean nothing, and nobody may be asked for."""
        with self.assertRaisesRegex(guard.CleanupFailed, "cannot be told"):
            self.run_guarded(lambda child: (self.world.add(), self.world.answers.update({os.getpid(): lambda name: not name.endswith(".refused")}), child.finish()))
        self.assertEqual(self.world.asked, [])

    def test_pids_that_are_never_asked_for(self):
        g = guard.Guard(PROFILE)
        g.child = mock.Mock()
        for pid in (-1, 0, 1, os.getpid()):
            with self.assertRaises(guard.CleanupFailed):
                g.request(pid)
        g.child.stdin.write.assert_not_called()

    # When cleanup cannot be shown

    def test_shell_that_is_gone(self):
        def command(child):
            self.world.end(child.shell)
            self.world.add()
            child.finish()
            self.hang_up(child)
        with self.assertRaises(guard.CleanupFailed):
            self.run_guarded(command)
        self.assertEqual((self.world.asked, self.world.direct), ([], []))

    def test_lost_helper_even_if_no_survivors_are_visible(self):
        def command(child):
            child.finish()
            self.hang_up(child)
        with self.assertRaisesRegex(guard.CleanupFailed, "helper disappeared"):
            self.run_guarded(command, inside=lambda g: self.world.end(g.shell.pid))

    def test_unused_guard_cannot_start_after_exit(self):
        with guard.Guard(PROFILE) as g:
            pass
        with self.assertRaises(RuntimeError):
            g.start(["command"], "/", {})

    def test_unwritten_request_fails_the_trial(self):
        with mock.patch.object(Child, "write", return_value=None):
            self.refused_to_start("cannot check itself")

    def test_shell_that_does_nothing(self):
        with self.assertRaises(guard.CleanupFailed):
            self.run_guarded(lambda child: (setattr(self.world, "shell_works", False), self.world.add(), child.finish(), self.hang_up(child)))

    def test_shell_that_stays(self):
        """It is ours too, so the command is not over before it has ended."""
        with self.assertRaises(guard.CleanupFailed):
            self.run_guarded(lambda child: (setattr(self.world, "shell_stays", True), child.finish(), self.hang_up(child)))

    def test_list_that_fails(self):
        with self.assertRaises(guard.CleanupFailed):
            self.run_guarded(lambda child: self.world.on_scan.append(lambda: setattr(self.world, "listing_works", False)))
        self.assertEqual(self.world.asked, [])

    def test_command_that_cannot_be_killed(self):
        def command(child):
            child.kill = lambda: None
        with self.assertRaisesRegex(guard.CleanupFailed, "does not end"):
            self.run_guarded(command, timeout=.01)

    def test_scan_in_which_something_ended(self):
        """A process may have started another before it ended, so such a scan shows nothing."""
        g = guard.Guard(PROFILE)
        scans = [([], {1}, 0), ([], {1, 2}, 0), ([], {2}, 1), ([], {2}, 0), ([], {9}, 9)]
        with mock.patch.object(g, "scan", side_effect=scans) as scan:
            self.assertEqual(g.clean(), 0)
        self.assertEqual(scan.call_count, 4)

    # The trial before every command

    def refused_to_start(self, pattern):
        strangers = self.strangers()
        with self.assertRaisesRegex(guard.Unsupported, pattern), guard.Guard(PROFILE):
            self.fail("the guard started")
        self.assertEqual(self.world.direct, [])
        self.assertLessEqual(set(strangers), set(self.world.processes))
        for number in guard.STOPPING:
            self.assertNotIsInstance(signal.getsignal(number), types.MethodType)

    def test_trial(self):
        strangers = self.strangers()
        with guard.Guard(PROFILE):
            (outside, _), (inside, options) = self.world.commands
            self.assertEqual((outside, inside[:2]), (["/bin/cat"], [guard.SANDBOX, "-p"]))
            self.assertEqual((len(self.world.asked), len(self.world.refused)), (2, 1))
            self.assertEqual(self.world.asked[0], self.world.refused[0])
            self.only_strangers_remain = set(self.world.processes) == {1, os.getpid(), *strangers}
        self.assertTrue(self.only_strangers_remain)
        self.assertEqual(self.world.direct, [])

    def test_trial_when_the_kernel_protects_nobody(self):
        self.world.kernel_protects = False
        self.refused_to_start("does not protect")

    def test_trial_when_the_shell_does_nothing(self):
        self.world.shell_works = False
        self.refused_to_start("cannot check itself")

    def test_trial_when_the_process_ends_otherwise(self):
        """So nothing shows that the shell can kill one."""
        self.world.kill_status = 0
        self.refused_to_start("does not stop")

    def test_trial_when_a_stranger_seems_to_be_ours(self):
        self.world.answers[1] = lambda name: not name.endswith(".refused")
        self.refused_to_start("exactly its own")
        self.assertEqual(self.world.asked, [])

    def test_trial_when_nobody_or_everybody_seems_to_be_ours(self):
        for answer in (lambda pid, name: False, lambda pid, name: True, lambda pid, name: None, lambda pid, name: not name.endswith(".refused")):
            self.world.may_look_up = answer
            self.refused_to_start("")
            self.assertEqual(self.world.asked, [])

    def test_sandbox_that_does_not_start(self):
        real = self.world.popen

        def popen(command, **options):
            child = real(command, **options)
            if child.shell:
                os.read(child.stdout.fileno(), 100)
                self.hang_up(child)
                self.world.end(child.shell)
                child.finish(65)
            return child
        with mock.patch.object(guard.subprocess, "Popen", popen):
            self.refused_to_start("did not start")
        with mock.patch.object(guard.subprocess, "Popen", side_effect=OSError):
            self.refused_to_start("cannot check itself")

    def test_shell_that_lies_about_its_pid(self):
        for said in (b"1\n", b"%d\n" % os.getpid(), b"-5\n", b"\n", b"12345678901234\n", b"99999\n", b"x\n"):
            real = self.world.popen

            def popen(command, **options):
                child = real(command, **options)
                if child.shell:
                    os.read(child.stdout.fileno(), 100)
                    os.write(child.out, said)
                return child
            with self.subTest(said), mock.patch.object(guard.subprocess, "Popen", popen):
                self.refused_to_start("")
                self.assertEqual(self.world.asked, [])

    # How the command is started

    def test_profile_and_command(self):
        self.run_guarded(lambda child: (child.finish(), self.hang_up(child)))
        command, options = self.world.commands[-1]
        self.assertEqual(command[:2] + command[3:], [guard.SANDBOX, "-p", "/bin/sh", "-c", guard.SHELL, "sh", "command", "argument"])
        rules = command[2].splitlines()
        name = rules[2].split('"')[1]
        self.assertRegex(name, r"\Aredline\.guard\.[0-9a-f]{32}\Z")
        self.assertEqual(rules, [PROFILE, '(deny mach-lookup (global-name "%s.refused"))' % name, '(allow mach-lookup (global-name "%s"))' % name, "(deny signal)", "(allow signal (target same-sandbox))"])
        self.assertEqual((options["cwd"], options["env"], options["pass_fds"], options["start_new_session"]), ("/work", {"A": "b"}, (), True))
        self.assertNotEqual(guard.Guard(PROFILE).granted, guard.Guard(PROFILE).granted)

    def test_profiles_that_let_something_out(self):
        for profile in ("(version 1)(allow default)", "(version 1)(deny default)(allow  default)", PROFILE + "(allow process-exec (with no-sandbox))"):
            with self.assertRaises(ValueError):
                guard.Guard(profile)

    def test_misuse(self):
        g = guard.Guard(PROFILE)
        with self.assertRaises(RuntimeError):
            g.start(["command"], "/", {})
        with g:
            with self.assertRaises(RuntimeError):
                g.wait(1)
            g.start(["command"], "/", {})
            for limit in (float("nan"), float("inf"), -1, None):
                with self.assertRaises(ValueError):
                    g.wait(limit)
            with self.assertRaises(RuntimeError):
                g.start(["command"], "/", {})
        with self.assertRaises(RuntimeError), g:
            pass

    def test_only_its_own_child_can_be_signalled(self):
        """guard.py has no other way to send a signal, so a mistake in it cannot either."""
        with open(guard.__file__) as f:
            tree = ast.parse(f.read())
        names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)} | {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        self.assertFalse(names & {"killpg", "pthread_kill", "raise_signal", "proc_signal_with_audittoken", "proc_terminate_with_audittoken", "terminate", "run", "call", "check_output", "popen", "preexec_fn"})
        self.assertNotIn("os.system", ast.unparse(tree) if hasattr(ast, "unparse") else "")
        sends = [ast.dump(n.func.value) for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("kill", "send_signal")]
        self.assertEqual(sends, [ast.dump(ast.parse("self.child", mode="eval").body)] * 2)


class ElsewhereTest(unittest.TestCase):
    def test_only_a_missing_process_counts_as_gone(self):
        kernel = object.__new__(guard.Kernel)
        kernel.proc = mock.Mock()
        with mock.patch.object(guard.ctypes, "get_errno") as error:
            kernel.proc.proc_pidinfo.return_value = 0
            error.return_value = errno.ESRCH
            self.assertIsNone(kernel.identify(10))
            for code in (0, errno.EPERM, errno.EINVAL):
                error.return_value = code
                with self.assertRaises(guard.CleanupFailed):
                    kernel.identify(10)

    def test_other_systems_are_refused(self):
        for system, machine in (("Linux", "arm64"), ("Darwin", "x86_64")):
            with mock.patch.object(guard.platform, "system", lambda: system), mock.patch.object(guard.platform, "machine", lambda: machine):
                with self.assertRaises(guard.Unsupported):
                    guard.Guard(PROFILE)

    def test_missing_calls_are_refused(self):
        with mock.patch.object(guard.platform, "system", lambda: "Darwin"), mock.patch.object(guard.platform, "machine", lambda: "arm64"):
            for error in (OSError, AttributeError):
                with mock.patch.object(guard.ctypes, "CDLL", side_effect=error), self.assertRaises(guard.Unsupported):
                    guard.Guard(PROFILE)


if __name__ == "__main__":
    unittest.main()
