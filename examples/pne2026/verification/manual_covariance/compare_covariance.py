#!/usr/bin/env python3
"""
Covariance verification (Reviewer 1, Comment 6): ERRORR output tapes of the hand-written
NJOY decks (make_decks.py) versus those of GenNJOY (sensitivity/covariance_600K), and the
CSV matrices that GenNJOY exported from its tapes (used in Section III.C).

The tapes are read here with a few lines of code that follow the ENDF-6 record layout of the
ERRORR output (MF1/MT451 group boundaries, MF3 group cross sections, MF31/MF33/MF35 relative
covariances written row by row as LIST records), independently of GenNJOY's ERRORR reader.

Usage: python3 compare_covariance.py MANUAL_DIR GENNJOY_COV_DIR OUT_CSV
  MANUAL_DIR      folder with run_<nuclide>/tape31 (MF33), tape32 (MF31), tape33 (MF35)
  GENNJOY_COV_DIR covariance_600K/ (<nuclide>.coverx, <nuclide>_mf31.errorr, <nuclide>_mf35.errorr, csv/)
"""
import csv
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np


def fnum(s):
    s = s.strip()
    if not s:
        return 0.0
    for i in range(len(s) - 1, 0, -1):          # ENDF floats: 1.234567+5 / 1.234567-5
        if s[i] in '+-' and s[i - 1] not in 'eE':
            return float(s[:i] + 'e' + s[i:])
    return float(s)


def records(path):
    """{(mf, mt): [line fields]} with the six 11-character fields of each line."""
    sec = defaultdict(list)
    for line in open(path):
        if len(line) < 75:
            continue
        mf, mt = int(line[70:72]), int(line[72:75])
        if mt == 0 or mf == 0:
            continue
        sec[(mf, mt)].append([line[11 * k:11 * k + 11] for k in range(6)])
    return sec


class Reader:
    def __init__(self, lines):
        self.lines, self.i = lines, 0

    def cont(self):
        f = self.lines[self.i]
        self.i += 1
        return fnum(f[0]), fnum(f[1]), int(fnum(f[2])), int(fnum(f[3])), int(fnum(f[4])), int(fnum(f[5]))

    def peek_n1(self):
        return int(fnum(self.lines[self.i][4]))

    def list(self):
        c = self.cont()
        n, vals = c[4], []
        while len(vals) < n:
            vals += [fnum(x) for x in self.lines[self.i]]
            self.i += 1
        return c, vals[:n]

    def done(self):
        return self.i >= len(self.lines)


def read_tape(path):
    sec = records(path)
    out = {'groups': None, 'xs': {}, 'cov': {}}
    if (1, 451) in sec:
        r = Reader(sec[(1, 451)])
        r.cont()
        c, vals = r.list()
        out['groups'] = np.array(vals)
    for (mf, mt), lines in sec.items():
        r = Reader(lines)
        if mf == 3:
            c, vals = r.list()
            out['xs'][mt] = np.array(vals)
        elif mf in (31, 33, 35):
            head = r.cont()
            for _ in range(head[5]):
                c = r.cont()
                mt1, ng = c[3], c[5]
                m = np.zeros((ng, ng))
                while not r.done() and r.peek_n1() > 0:
                    (c1, c2, ng2, ig2lo, npl, ig), vals = r.list()
                    m[ig - 1, ig2lo - 1:ig2lo - 1 + ng2] = vals[:ng2]
                    if ig == ng:
                        break
                out['cov'][(mf, mt, mt1)] = m
    return out


def main():
    man, gcov, outcsv = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    rows = []
    for nuc in ('H1', 'U235', 'U238'):
        pairs = [('tape31', f'{nuc}.coverx')]
        if nuc != 'H1':
            pairs += [('tape32', f'{nuc}_mf31.errorr'), ('tape33', f'{nuc}_mf35.errorr')]
        for tm, tg in pairs:
            pm, pg = man / f'run_{nuc}' / tm, gcov / tg
            if not pm.exists():
                print(f'{nuc}: {pm} missing')
                continue
            M, G = read_tape(pm), read_tape(pg)
            gb = float(np.max(np.abs(M['groups'] - G['groups']))) if M['groups'] is not None else float('nan')
            rows.append([nuc, tm, 'group boundaries', '', len(M['groups']), f'{gb:.3e}', ''])
            for mt in sorted(set(M['xs']) | set(G['xs'])):
                if mt not in M['xs'] or mt not in G['xs']:
                    rows.append([nuc, tm, f'MF3 MT{mt}', 'in one tape only', '', '', ''])
                    continue
                a, b = M['xs'][mt], G['xs'][mt]
                den = np.maximum(np.abs(a), np.abs(b))
                r = np.where(den > 0, np.abs(a - b) / np.where(den > 0, den, 1), 0)
                rows.append([nuc, tm, f'MF3 MT{mt}', 'group cross section', len(a), f'{r.max():.3e}', ''])
            for k in sorted(set(M['cov']) | set(G['cov'])):
                if k not in M['cov'] or k not in G['cov']:
                    rows.append([nuc, tm, f'MF{k[0]} MT{k[1]}/MT{k[2]}', 'in one tape only', '', '', ''])
                    continue
                a, b = M['cov'][k], G['cov'][k]
                rows.append([nuc, tm, f'MF{k[0]} MT{k[1]}/MT{k[2]}', 'relative covariance', a.size,
                             f'{np.max(np.abs(a - b)):.3e}', f'{np.max(np.abs(a)):.3e}'])
                f = gcov / 'csv' / f'{nuc}_MF{k[0]}_MT{k[1]}_MT{k[2]}.csv'
                if f.exists():
                    c = np.loadtxt(f, delimiter=',')
                    if c.shape == a.shape:
                        rows.append([nuc, 'csv', f'MF{k[0]} MT{k[1]}/MT{k[2]}', 'GenNJOY CSV vs hand-written tape',
                                     a.size, f'{np.max(np.abs(a - c)):.3e}', f'{np.max(np.abs(a)):.3e}'])
            ident = (pm.read_text().splitlines()[1:] == pg.read_text().splitlines()[1:])
            rows.append([nuc, tm, 'whole tape', 'identical except the title line' if ident else 'not identical',
                         '', '', ''])
    with open(outcsv, 'w', newline='') as fh:
        w = csv.writer(fh)
        w.writerow(['nuclide', 'tape', 'quantity', 'kind', 'n_values', 'max_abs_or_rel_difference',
                    'max_abs_value'])
        w.writerows(rows)
    for r in rows:
        if r[2] == 'whole tape':
            print(r[0], r[1], r[3])
    print('written', outcsv)


if __name__ == '__main__':
    main()
