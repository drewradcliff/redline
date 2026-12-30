#!/usr/bin/env python3
"""Finds out what a reference's installed packages have to be on this platform. Nothing is measured.

usage: baselines.py

Installs element-web, Playwright and the held-out reference from nothing, twice each. Every installation
has a new directory with its own copy of the project, package manager, home, cache and package store, and
is removed afterwards. What is installed already is neither used nor changed. Only if both have the same
packages is their digest printed. It is compared with the pin, and never written: a person has to review a
new one and add it to references.json. Fails unless every digest is the pinned one. See "How the pins are
made" in docs/calibration.md.
"""
import contextlib
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.append(HERE)
import calibrate as c

p = c.program("calibration/provenance.py")
h = c.program("calibration/held_out.py")
INSTALLATIONS = 2


@contextlib.contextmanager
def new_place():
    """Everything that installing writes goes to a new directory, and none of it was there before."""
    kept = c.STATE, c.INSTALL
    with tempfile.TemporaryDirectory(prefix="baseline-", dir=c.TOOLCHAIN) as place:
        c.STATE = os.path.realpath(place)
        # calibrate.py made these arguments when it was loaded, so they name the usual package store.
        *arguments, store = c.INSTALL["pnpm"]
        p.require(store == os.path.join(kept[0], "cache", "pnpm"), "the package store is not where it was expected")
        c.INSTALL = dict(c.INSTALL, pnpm=arguments + [os.path.join(c.STATE, "cache", "pnpm")])
        os.makedirs(os.path.join(c.STATE, "cache", "home"))
        try:
            yield
        finally:
            c.STATE, c.INSTALL = kept


def install_reference(ref, pins):
    print(c.fetch_reference(ref, pins["package_managers"]), flush=True)
    c.check_reference(ref)
    found, about = p.reference(ref, pins)
    return about["installed"]["sha256"], {path: entry[1] for path, entry in p.identity(found).items()}


def install_held_out(ref):
    h.fetch()
    return h.check_files(ref, h.place(ref)), {}


def baseline(ref, install, pins):
    """Installs it, says what was found, and returns whether that is the pinned digest."""
    here, found = c.this_platform(), []
    for _ in range(INSTALLATIONS):
        with new_place():
            found.append(install())
    (first, before), (second, after) = found
    differing = sorted(path for path in set(before) | set(after) if before.get(path) != after.get(path))
    p.require(first == second and not differing, "two new installations differ, so there is no digest to pin. %s" % ", ".join(differing[:5]))
    pin = pins.get(here) if isinstance(pins, dict) else None
    said = "is pinned" if pin == first else "is NOT THE PINNED ONE, which is %s" % pin if pin else "is NOT PINNED YET"
    print("baseline: %s | %s | commit %s | installed_sha256 %s | %s" % (ref["name"], here, ref["commit"], first, said), flush=True)
    return pin == first


def main(args):
    if args:
        sys.stderr.write(__doc__)
        return 2
    c.require_tools()
    p.require(c.this_platform() in c.PLATFORMS, "%s is not a supported platform" % c.this_platform())
    pins, held_out = c.load("references.json"), h.pins()["reference"]
    todo = [(ref, lambda ref=ref: install_reference(ref, pins), lambda ref=ref: ref.get("installed_sha256")) for ref in pins["references"]]
    todo.append((held_out, lambda: install_held_out(held_out), lambda: h.expected(held_out)["installed_sha256"]))
    failed = []
    for ref, install, pinned in todo:
        try:
            if not baseline(ref, install, pinned()):
                failed.append(ref["name"])
        except c.Stop as problem:
            # Only the first line: what a package manager printed follows it, with times and places.
            print("baseline: %s | %s | none: %s" % (ref["name"], c.this_platform(), str(problem).splitlines()[0]), flush=True)
            failed.append(ref["name"])
    p.require(not failed, "not confirmed: %s" % ", ".join(failed))
    return 0


def start(args):
    try:
        return main(args)
    except c.Stop as problem:
        print("baselines: %s" % str(problem).splitlines()[0], file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(start(sys.argv[1:]))
