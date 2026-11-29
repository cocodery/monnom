#!/usr/bin/env python3
# usage: scripts/python/migrate_iface_first.py <bench> [--mode MODE]...
#            [--top N] [--project DIR]
# Finds by brute force the fastest migration path from the fully untyped to
# the fully typed configuration of <bench> that adds the interfaces first:
# every interface unit goes all the way to typed (K -> J -> I) before any
# class unit changes (S -> D -> C). Every order of the interface steps and of
# the class steps is tried; a path's cost is the sum of the measured times
# of its configurations (see migration.py), the time spent at each stage of
# the migration. The path is chosen by each mode's times in turn, or by the
# --mode ones, and shown with its times in every mode, relative to the fully
# untyped configuration in base mode. The next fastest orders follow (--top,
# default 5), since orders within noise of each other are equally good.
# Paths through a configuration with no time in the mode (a failed run) are
# left out and counted.
import collections, math
from migration import arguments


def orders(counts):
    """Every distinct order of a multiset, given as {item: count}."""
    counts = collections.Counter(counts)
    n = sum(counts.values())

    def rec(acc):
        if len(acc) == n:
            yield list(acc)
            return
        for item in sorted(counts):
            if counts[item]:
                counts[item] -= 1
                acc.append(item)
                yield from rec(acc)
                acc.pop()
                counts[item] += 1
    return rec([])


def count(counts):
    return math.factorial(sum(counts.values())) // math.prod(
        math.factorial(c) for c in counts.values())


def main():
    args, lat, modes = arguments(
        "Fastest migration path that adds the interfaces first.",
        lambda p: p.add_argument("--top", type=int, default=5,
                                 help="next fastest orders to list"))
    lat.describe()
    steps = {k: len(v) - 1 for k, v in enumerate(lat.versions)}
    ifaces = {k: s for k, s in steps.items() if lat.is_iface[k]}
    classes = {k: s for k, s in steps.items() if not lat.is_iface[k]}
    print("%d orders: %d of the interface steps x %d of the class steps."
          % (count(ifaces) * count(classes), count(ifaces), count(classes)))
    paths = [lat.walk(lat.bottom, i + c)
             for i in orders(ifaces) for c in orders(classes)]
    for mode in modes:
        timed = sorted((lat.total(p, mode), p) for p in paths
                       if p and lat.total(p, mode) is not None)
        print()
        if not timed:
            print("No interfaces-first path can be timed in %s." % mode)
            continue
        best = timed[0][0]
        lat.table(timed[0][1], "Fastest interfaces-first path by %s times"
                  % mode)
        print("- %d of %d orders timed in %s, %d of them within 1%% of the "
              "fastest" % (len(timed), len(paths), mode,
                           sum(t <= 1.01 * best for t, _ in timed)))
        if args.top > 0 and len(timed) > 1:
            print()
            print("Next fastest by %s (total s per mode, steps after the "
                  "interfaces):" % mode)
            print()
            skip = sum(ifaces.values())
            for t, p in timed[1:args.top + 1]:
                totals = ", ".join(
                    "%s %s" % (m, "%.2f" % lat.total(p, m)
                               if lat.total(p, m) is not None else "n/a")
                    for m in lat.modes)
                print("- %s: %s" % (totals, lat.steps(p[skip:])))


if __name__ == "__main__":
    main()
