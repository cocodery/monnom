#!/usr/bin/env python3
# Shared code of migrate_greedy.py and migrate_iface_first.py, which look for
# a migration path through a benchmark's performance lattice: a sequence of
# configurations from fully untyped to fully typed in which each step adds
# types to one unit. It loads the measured running time of every
# configuration in every mode, so a path can be timed in all modes.
#
# Runs come from charts/benchmark/raw/<bench>/ or charts/gtp/raw/<bench>/,
# one <config>.p<N>.csv per run, the rows run-benchmark.sh --compare and
# run-gtp.sh write: config, mode, run, exit code, ok, seconds. A
# configuration's time in a mode is the mean of its runs, as in lattice.py.
# A configuration has no time in a mode where one of its runs failed (exit
# code not 0, ok not 1, or no seconds) or that it never ran in, and a path
# through it cannot be timed in that mode.
#
# Units and their versions are lattice.py's: a unit is a group of letters
# that always change together (with nombench --byfile, a file's classes or
# its interfaces), and its versions are ordered most typed first (C < D < S
# for classes, I < J < K for interfaces). A unit is named after its file,
# found in the benchmark's .mnp project: nombench orders the letters by the
# qualified names of the classes and interfaces. If that does not match the
# configurations, units are named unit0, unit1, ...
import argparse, collections, csv, glob, math, os, re, statistics as st
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lattice import find_units, unit_ranks

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
# (runs, projects) of each benchmark suite
SUITES = [("charts/benchmark/raw", "experiments/monnom"),
          ("charts/gtp/raw", "gtp-benchmark-monnom")]
INTERFACE_LETTERS = set("IJK")
# comments, strings, braces and declarations of MonNom source
TOKEN = re.compile(r'#[^\n]*|"(?:\\.|[^"\\\n])*"|[{}]'
                   r'|\b(class|interface)\s+(\w+)')


def load_runs(raw_dir):
    """Returns {config: {mode: [seconds]}}, without the modes in which a
    run of the configuration failed."""
    runs = collections.defaultdict(lambda: collections.defaultdict(list))
    failed = set()
    for path in glob.glob(os.path.join(raw_dir, "*.csv")):
        for row in csv.reader(open(path)):
            if len(row) != 6:
                continue
            name, mode, _, code, ok, secs = row
            if code != "0" or ok != "1" or not secs:
                failed.add((name, mode))
            else:
                runs[name][mode].append(float(secs))
    for name, mode in failed:
        runs[name].pop(mode, None)
    return runs, failed


def declarations(text):
    """The qualified names of the classes and interfaces declared in a
    MonNom source, with their kinds, in source order."""
    out, stack, depth, pending = [], [], 0, None
    for m in TOKEN.finditer(text):
        tok = m.group(0)
        if tok[0] in '#"':
            continue
        if tok == "{":
            depth += 1
            if pending:
                stack.append((pending, depth))
                pending = None
        elif tok == "}":
            if stack and stack[-1][1] == depth:
                stack.pop()
            depth -= 1
        else:
            pending = m.group(2)
            out.append((".".join([s[0] for s in stack] + [pending]),
                        m.group(1)))
    return out


def unit_labels(project_dir, names, units, is_iface):
    fallback = ["unit%d" % k for k in range(len(units))]
    mnp = glob.glob(os.path.join(project_dir or "", "*.mnp"))
    if not project_dir or len(mnp) != 1:
        return fallback
    decls = []
    for f in ET.parse(mnp[0]).getroot().findall("./files/file"):
        stem = os.path.splitext(f.get("name"))[0]
        with open(os.path.join(project_dir, f.get("name"))) as src:
            decls += [(q, kind, stem) for q, kind in declarations(src.read())]
    if len(decls) != len(names[0]):
        return fallback
    # close to .NET's default string order, which nombench sorts by
    decls.sort(key=lambda d: (d[0].lower(), d[0].swapcase()))
    unit_files = []
    for unit, iface in zip(units, is_iface):
        if any((decls[i][1] == "interface") != iface for i in unit):
            return fallback
        unit_files.append(sorted({decls[i][2] for i in unit}))
    kinds = collections.defaultdict(set)
    for files, iface in zip(unit_files, is_iface):
        for f in files:
            kinds[f].add(iface)
    labels = []
    for files, iface in zip(unit_files, is_iface):
        label = "+".join(files)
        if any(len(kinds[f]) > 1 for f in files):
            label += " interfaces" if iface else " classes"
        labels.append(label)
    return labels


def markdown_table(header, rows, right):
    """Prints a markdown table with each column padded to one width;
    right[i] aligns column i to the right."""
    widths = [max(3, *(len(r[i]) for r in [header] + rows))
              for i in range(len(header))]

    def line(cells):
        return "| %s |" % " | ".join(
            c.rjust(w) if r else c.ljust(w)
            for c, w, r in zip(cells, widths, right))
    print(line(header))
    print("|%s|" % "|".join("-" * (w + 1) + ":" if r else "-" * (w + 2)
                            for w, r in zip(widths, right)))
    for row in rows:
        print(line(row))


def find_dirs(bench, project):
    """The runs and the project of <bench>, a benchmark name or its runs
    directory."""
    if os.path.isdir(bench):
        raw = os.path.abspath(bench)
    else:
        found = [os.path.join(ROOT, r, bench) for r, _ in SUITES
                 if os.path.isdir(os.path.join(ROOT, r, bench))]
        if not found:
            sys.exit("no runs of %s in %s" % (
                bench, " or ".join(r + "/" for r, _ in SUITES)))
        raw = found[0]
    name = os.path.basename(raw.rstrip("/"))
    if project is None:
        candidates = [os.path.join(ROOT, p, name) for r, p in SUITES
                      if os.path.dirname(raw.rstrip("/"))
                      == os.path.join(ROOT, r)]
        candidates += [os.path.join(ROOT, p, name) for _, p in SUITES]
        project = next((c for c in candidates if os.path.isdir(c)), None)
    return raw, project


class Lattice:
    def __init__(self, raw_dir, project_dir):
        self.raw_dir = raw_dir
        self.runs, self.failed = load_runs(raw_dir)
        if not self.runs:
            sys.exit("no runs in " + raw_dir)
        self.names = sorted(self.runs)
        self.units = find_units(self.names)
        self.rank, versions = unit_ranks(self.names, self.units)
        self.by_rank = {r: n for n, r in self.rank.items()}
        self.versions = [sorted(v, key=v.get) for v in versions]
        self.is_iface = [all(self.names[0][i] in INTERFACE_LETTERS
                             for i in unit) for unit in self.units]
        self.labels = unit_labels(project_dir, self.names, self.units,
                                  self.is_iface)
        modes = {m for r in self.runs.values() for m in r} | \
            {m for _, m in self.failed}
        self.modes = sorted(modes, key=lambda m: (m != "base", m))
        self.top = self.by_rank.get(tuple(0 for _ in self.units))
        self.bottom = self.by_rank.get(tuple(len(v) - 1
                                             for v in self.versions))
        if self.top is None or self.bottom is None:
            sys.exit("the fully typed or the fully untyped configuration "
                     "has no runs in " + raw_dir)
        # times are shown relative to the fully untyped configuration in
        # the first mode (base), as lattice.py does with --baseline
        self.baseline = next(t for t in (self.time(self.bottom, m)
                                         for m in self.modes) if t)

    def time(self, name, mode):
        """Mean seconds of the configuration in the mode, or None."""
        t = self.runs.get(name, {}).get(mode)
        return st.mean(t) if t else None

    def step(self, name, unit, delta):
        """The configuration that moves the unit by delta versions (-1 is
        more typed), or None."""
        r = self.rank[name]
        return self.by_rank.get(r[:unit] + (r[unit] + delta,) + r[unit + 1:])

    def walk(self, start, units, delta=-1):
        """The configurations visited by moving the units in turn, or None
        if one of them has no runs."""
        path = [start]
        for unit in units:
            path.append(self.step(path[-1], unit, delta))
            if path[-1] is None:
                return None
        return path

    def total(self, path, mode):
        """Seconds summed over the path, or None if a configuration on it
        has no time in the mode."""
        times = [self.time(n, mode) for n in path]
        return None if None in times else sum(times)

    def version(self, unit, rank):
        v = self.versions[unit][rank]
        return v[0] if len(set(v)) == 1 else v

    def change(self, a, b):
        for k, (ra, rb) in enumerate(zip(self.rank[a], self.rank[b])):
            if ra != rb:
                return "%s %s->%s" % (self.labels[k], self.version(k, ra),
                                      self.version(k, rb))
        return "start"

    def steps(self, path):
        return ", ".join(self.change(a, b) for a, b in zip(path, path[1:]))

    def describe(self):
        print("# %s" % os.path.basename(self.raw_dir.rstrip("/")))
        print()
        print("%d configurations with runs, modes %s." % (
            len(self.names), ", ".join(self.modes)))
        lattice_size = math.prod(len(v) for v in self.versions)
        if len(self.names) < lattice_size:
            print("%d of the %d configurations of the lattice have no runs."
                  % (lattice_size - len(self.names), lattice_size))
        for m in self.modes:
            missing = [n for n in self.names if self.time(n, m) is None]
            if missing:
                print("No time in %s for %d configurations (a failed run): %s"
                      % (m, len(missing), " ".join(missing[:8])
                         + (" ..." if len(missing) > 8 else "")))
        print("Units (most typed first): " + "; ".join(
            "%s %s" % (label, "<".join(self.version(k, r)
                                       for r in range(len(v))))
            for k, (label, v) in enumerate(zip(self.labels, self.versions))))
        print("x is relative to the fully untyped configuration %s in %s, "
              "%.3f s." % (self.bottom, self.modes[0], self.baseline))

    def table(self, path, title):
        base = self.modes[0]
        others = self.modes[1:]
        print()
        print("## " + title)
        print()
        # "<mode> step faster" compares a configuration with the one before
        # it on the path, "<mode> faster" with base; positive is faster
        header = ["step", "change", "config"]
        for m in self.modes:
            header += ["%s s" % m, "%s x" % m, "%s step faster" % m]
        header += ["%s faster" % m for m in others]
        rows, prev, prev_times = [], None, None
        for i, n in enumerate(path):
            times = [self.time(n, m) for m in self.modes]
            cells = [str(i), self.change(prev, n) if prev else "start", n]
            for k, t in enumerate(times):
                cells += ["%.3f" % t, "%.2f" % (t / self.baseline)] if t \
                    else ["n/a", "n/a"]
                if prev_times is None:
                    cells.append("")
                elif t and prev_times[k]:
                    cells.append("%+.1f%%" % (100 * (1 - t / prev_times[k])))
                else:
                    cells.append("n/a")
            for t in times[1:]:
                cells.append("%+.1f%%" % (100 * (1 - t / times[0]))
                             if t and times[0] else "n/a")
            rows.append(cells)
            prev, prev_times = n, times
        markdown_table(header, rows, [True, False, False]
                       + [True] * (len(header) - 3))
        print()
        for m in self.modes:
            total = self.total(path, m)
            if total is None:
                print("- %s: no time for every configuration" % m)
            else:
                worst = max(path, key=lambda n: self.time(n, m))
                print("- %s: total %.2f s, slowest %s %.3f s (%.2fx)" % (
                    m, total, worst, self.time(worst, m),
                    self.time(worst, m) / self.baseline))


def arguments(description, extra=None):
    p = argparse.ArgumentParser(description=description)
    p.add_argument("bench", help="benchmark name (runs in "
                   "charts/benchmark/raw/<bench> or charts/gtp/raw/<bench>)"
                   " or its runs directory")
    p.add_argument("--mode", action="append",
                   help="choose the path by this mode's times (repeatable;"
                   " default every mode)")
    p.add_argument("--project", help="the benchmark's project directory, "
                   "for the unit names (default experiments/monnom/<bench>"
                   " or gtp-benchmark-monnom/<bench>)")
    if extra:
        extra(p)
    args = p.parse_args()
    lat = Lattice(*find_dirs(args.bench, args.project))
    for m in args.mode or []:
        if m not in lat.modes:
            sys.exit("no runs in mode %s; modes: %s"
                     % (m, ", ".join(lat.modes)))
    return args, lat, args.mode or lat.modes
