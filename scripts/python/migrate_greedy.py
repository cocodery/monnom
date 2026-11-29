#!/usr/bin/env python3
# usage: scripts/python/migrate_greedy.py <bench> [--mode MODE]...
#            [--project DIR]
# Finds a migration path from the fully untyped to the fully typed
# configuration of <bench> greedily: from each configuration it steps to the
# fastest of the configurations that add types to one unit (one version, e.g.
# S -> D -> C, K -> J -> I), using the measured times of all configurations
# (see migration.py). The path is chosen by each mode's times in turn, or by
# the --mode ones, and shown with its times in every mode, relative to the
# fully untyped configuration in base mode.
# A configuration with no time in the mode (a failed run) is never stepped
# to. If every next step has none, the path stops there.
# The greedy path need not be the one with the lowest total time;
# migrate_iface_first.py searches every path that adds the interfaces first.
from migration import arguments


def greedy(lat, mode):
    """The path from fully untyped, and whether it reached fully typed."""
    path = [lat.bottom]
    while path[-1] != lat.top:
        options = []
        for unit in range(len(lat.units)):
            if lat.rank[path[-1]][unit] > 0:
                n = lat.step(path[-1], unit, -1)
                if n is not None and lat.time(n, mode) is not None:
                    options.append((lat.time(n, mode), n))
        if not options:
            return path, False
        path.append(min(options)[1])
    return path, True


def main():
    _, lat, modes = arguments(
        "Greedy migration path from fully untyped to fully typed.")
    lat.describe()
    for mode in modes:
        path, done = greedy(lat, mode)
        lat.table(path, "Greedy path chosen by %s times" % mode)
        if not done:
            print("- stopped at %s: no configuration one step more typed "
                  "has a time in %s" % (path[-1], mode))


if __name__ == "__main__":
    main()
