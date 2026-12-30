"""TEMPORARY, to be removed before this is merged. Why element-web's installed packages are not always the
pinned ones on macOS. Installs it from nothing up to TIMES times, each in a new place, and says which files
are left-over copies of pnpm's (NAME_pacquet-stage_PROCESS_TIME_NUMBER) and what the digest is without those
that equal the file beside them. It changes no package, pin or rule, measures nothing and always fails.

usage: diagnose.py [TIMES]
"""
import collections
import hashlib
import os
import re
import sys

sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import baselines as b

STAGE = re.compile(r"(.+)_pacquet-stage_\d+_\d+_\d+")


def digest(found):
    return b.p.digest({path: (None, what) for path, what in found.items()})


def explain(found, pin):
    """Whether left-over copies are all that differs from the pinned packages."""
    left = {path: STAGE.fullmatch(path).group(1) for path in found if STAGE.fullmatch(path)}
    same = {path for path, target in left.items() if found.get(target) == found[path]}
    without = {path: what for path, what in found.items() if path not in same}
    print("diagnose: as installed %s, %d entries, pinned: %s" % (digest(found), len(found), digest(found) == pin))
    print("diagnose: left-over copies %d, equal to the file beside them %d" % (len(left), len(same)))
    for target in sorted(left.values())[:5]:
        print("diagnose: left over beside %s" % target[-200:])
    print("diagnose: without the equal ones %s, pinned: %s" % (digest(without), digest(without) == pin), flush=True)
    if digest(without) != pin:
        # 16 groups by package, and one for each other place, to compare with a known good installation.
        groups = collections.defaultdict(dict)
        for path, what in without.items():
            parts = path.split("/")
            groups["packages %s" % hashlib.sha256(parts[2].encode()).hexdigest()[0] if parts[:2] == ["node_modules", ".pnpm"] and len(parts) > 3 else b.p.root_of(path)][path] = what
        for name in sorted(groups):
            print("diagnose: group %s: %d entries, %s" % (name, len(groups[name]), digest(groups[name])[:16]), flush=True)
    return bool(same) and digest(without) == pin


def main(times):
    pins = b.c.load("references.json")
    ref = pins["references"][0]
    _, pin = b.c.pinned_packages(ref)
    for n in range(times):
        print("diagnose: installation %d of at most %d on %s" % (n + 1, times, b.c.this_platform()))
        with b.new_place():
            _, found = b.install_reference(ref, pins)
        if explain(found, pin):
            print("diagnose: CONFIRMED: only left-over copies differ from the pinned packages")
            break
    else:
        print("diagnose: NOT CONFIRMED in %d installations" % times)
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main(int(sys.argv[1]) if len(sys.argv) > 1 else 4))
    except b.c.Stop as problem:
        sys.exit("diagnose: %s" % str(problem).splitlines()[0])
