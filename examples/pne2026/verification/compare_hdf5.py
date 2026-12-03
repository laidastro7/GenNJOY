#!/usr/bin/env python3
"""
Data-level verification of GenNJOY (Reviewer 1, Comment 6): numerical comparison of the
OpenMC HDF5 files of the GenNJOY library with those of the reference library built with
openmc.data.njoy (Section III.A), material by material.

Every dataset and attribute of each file is compared. Datasets of the same shape are
compared element by element. Cross sections tabulated on different energy grids
(reactions/reaction_MT/<T>/xs on energy/<T>) are compared on the union of the two grids
by linear interpolation (the interpolation law of the HDF5 data). (The intermediate NJOY tapes of GenNJOY are binary, those of OpenMC are ASCII ENDF records with
about seven significant digits, so differences of a few 1e-6 are expected.) The relative difference
of an element is |a - b| / max(|a|, |b|), with elements where both values are below
1e-12 of the largest value of the array counted as equal.

Datasets present in one library only are listed with their category. The reference route
(IncidentNeutron.from_njoy) adds data that the ACE-to-HDF5 conversion used by GenNJOY
(openmc-ace-to-hdf5) does not write: the 0 K elastic cross section (used only by the
resonance-upscattering methods of OpenMC), the fission energy release, the local heating
number (MT 901) and partial KERMA factors (MT 302, 318, 402, 444); these are heating data
or optional data, not used to transport neutrons with the default settings.

Usage:
  python3 compare_hdf5.py --gennjoy LIB_GenNJOY --reference LIB_reference \
      [--reference-thermal LIB_reference_ace] --out results [--only U235 H1 ...]
Outputs: <out>/hdf5_comparison.csv (one row per dataset that is not identical, and per
dataset present in one library only), <out>/hdf5_summary.csv (one row per material).
The comparison is resumable: materials already in hdf5_summary.csv are skipped.
"""
import argparse
import csv
import os
import re
import sys
import time
from pathlib import Path

os.environ.setdefault('HDF5_USE_FILE_LOCKING', 'FALSE')
import h5py
import numpy as np

HEATING = {301, 302, 318, 402, 444, 901}
GAS = {203, 204, 205, 206, 207}


def category(path, f=None):
    """Category of a dataset; f (an open HDF5 file) is used to read the particle of a product."""
    if '/0K' in path or path.endswith('energy/0K'):
        return '0 K elastic (optional)'
    if 'fission_energy_release' in path:
        return 'fission energy release (heating)'
    m = re.search(r'reaction_(\d+)', path)
    if m and int(m.group(1)) in HEATING:
        return 'heating (non-transport)'
    if m and int(m.group(1)) in GAS:
        return 'gas production (non-transport)'
    m = re.match(r'(.+/reactions/reaction_\d+/product_\d+)', path)
    if m and f is not None and m.group(1) in f:
        part = f[m.group(1)].attrs.get('particle', b'neutron')
        part = part.decode() if isinstance(part, bytes) else str(part)
        if part != 'neutron':
            return f'{part} production (coupled transport)'
    if re.search(r'/\d+K/(inelastic|elastic)/distribution', path):
        return 'S(a,b) secondary distribution'
    return 'transport data'


def walk(f):
    out = {}

    def visit(name, obj):
        if isinstance(obj, h5py.Dataset):
            out[name] = obj
    f.visititems(visit)
    return out


def attrs(f):
    out = {}

    def visit(name, obj):
        for k, v in obj.attrs.items():
            out[f'{name}@{k}'] = v
    f.visititems(visit)
    for k, v in f.attrs.items():
        out[f'@{k}'] = v
    return out


def reldiff(a, b):
    a = np.asarray(a, dtype=float).ravel()
    b = np.asarray(b, dtype=float).ravel()
    scale = max(np.max(np.abs(a)) if a.size else 0.0, np.max(np.abs(b)) if b.size else 0.0)
    den = np.maximum(np.abs(a), np.abs(b))
    tiny = den <= 1e-12 * scale if scale > 0 else np.ones_like(den, bool)
    r = np.zeros_like(den)
    ok = ~tiny
    r[ok] = np.abs(a[ok] - b[ok]) / den[ok]
    return r


def xs_on_union(fg, fr, path):
    """Cross section of `path` (reactions/reaction_MT/T/xs) of both files on the union grid."""
    m = re.match(r'(.+)/reactions/reaction_\d+/([^/]+)/xs$', path)
    root, T = m.group(1), m.group(2)
    out = []
    for f in (fg, fr):
        E = f[f'{root}/energy/{T}'][()]
        ds = f[path]
        y = ds[()]
        i0 = int(ds.attrs.get('threshold_idx', 0))
        x = E[i0:i0 + len(y)]
        out.append((x, y))
    (xg, yg), (xr, yr) = out
    u = np.union1d(xg, xr)
    lo, hi = max(xg[0], xr[0]), min(xg[-1], xr[-1])
    u = u[(u >= lo) & (u <= hi)]
    return np.interp(u, xg, yg), np.interp(u, xr, yr), (len(xg), len(xr))


def compare_files(name, pg, pr, rows):
    t0 = time.time()
    s = dict(material=name, datasets_both=0, identical=0, equal_1e12=0, max_rel_transport=0.0,
             max_rel_transport_path='', n_transport_gt_1e6=0, n_transport_gt_1e3=0, max_rel_other=0.0,
             only_gennjoy='', only_reference='', attrs_different='', seconds=0.0)
    with h5py.File(pg, 'r') as fg, h5py.File(pr, 'r') as fr:
        dg, dr = walk(fg), walk(fr)
        for p in sorted(set(dg) | set(dr)):
            if p not in dr or p not in dg:
                rows.append([name, p, category(p, fg if p in dg else fr),
                             'only in GenNJOY' if p in dg else 'only in reference',
                             '', '', '', ''])
                continue
            s['datasets_both'] += 1
            a, b = dg[p], dr[p]
            av, bv = a[()], b[()]
            if a.shape == b.shape and a.dtype == b.dtype and np.array_equal(av, bv):
                s['identical'] += 1
                continue
            cat = category(p, fg)
            note = ''
            if re.search(r'/urr/[^/]+/table$', p) and a.shape == b.shape and av.ndim == 3:
                for rows_idx, c2, lab in (((0, 1, 2, 3, 4), 'transport data', 'probability, total, elastic, '
                                           'fission, capture rows'), ((5,), 'heating (non-transport)', 'heating row')):
                    r = reldiff(av[:, list(rows_idx), :], bv[:, list(rows_idx), :])
                    mx = float(r.max())
                    if mx <= 1e-12:
                        continue
                    if c2 == 'transport data':
                        if mx > s['max_rel_transport']:
                            s['max_rel_transport'], s['max_rel_transport_path'] = mx, p
                        s['n_transport_gt_1e6'] += int(mx > 1e-6)
                        s['n_transport_gt_1e3'] += int(mx > 1e-3)
                    else:
                        s['max_rel_other'] = max(s['max_rel_other'], mx)
                    rows.append([name, p, c2, 'different', f'{mx:.3e}', f'{float((r > 1e-3).mean()):.4f}', r.size, lab])
                continue
            if a.dtype.kind in 'fiu' and b.dtype.kind in 'fiu':
                if a.shape == b.shape:
                    r = reldiff(av, bv)
                    n = r.size
                elif p.endswith('/xs') and '/reactions/' in p:
                    ya, yb, (na, nb) = xs_on_union(fg, fr, p)
                    r = reldiff(ya, yb)
                    n = r.size
                    note = f'union grid ({na} and {nb} points)'
                else:
                    r = None
                    note = f'shape {a.shape} vs {b.shape}'
                if r is not None:
                    mx = float(r.max()) if r.size else 0.0
                    if mx <= 1e-12:
                        s['equal_1e12'] += 1
                        continue
                    frac3 = float((r > 1e-3).mean()) if r.size else 0.0
                    if cat == 'transport data':
                        if mx > s['max_rel_transport']:
                            s['max_rel_transport'], s['max_rel_transport_path'] = mx, p
                        s['n_transport_gt_1e6'] += int(mx > 1e-6)
                        s['n_transport_gt_1e3'] += int(mx > 1e-3)
                    else:
                        s['max_rel_other'] = max(s['max_rel_other'], mx)
                    rows.append([name, p, cat, 'different', f'{mx:.3e}', f'{frac3:.4f}', n, note])
                    continue
            else:
                note = f'non-numeric ({a.dtype} vs {b.dtype})'
            rows.append([name, p, cat, 'different', '', '', a.size, note])
            if cat == 'transport data':
                s['n_transport_gt_1e3'] += 1
        ag, ar = attrs(fg), attrs(fr)
        diff = []
        for k in sorted(set(ag) & set(ar)):
            va, vb = ag.get(k), ar.get(k)
            try:
                same = np.array_equal(np.asarray(va), np.asarray(vb))
            except Exception:
                same = str(va) == str(vb)
            if not same:
                def short(v):
                    a = np.asarray(v)
                    return repr(v) if a.size <= 4 else f'array of {a.size}'
                diff.append(f'{k}: {short(va)} / {short(vb)}')
        s['attrs_different'] = ' | '.join(diff)[:2000]
        og = [category(p, fg) for p in dg if p not in dr]
        orf = [category(p, fr) for p in dr if p not in dg]
        s['only_gennjoy'] = '; '.join(f'{c} ({og.count(c)})' for c in sorted(set(og)))
        s['only_reference'] = '; '.join(f'{c} ({orf.count(c)})' for c in sorted(set(orf)))
    s['seconds'] = round(time.time() - t0, 1)
    return s


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--gennjoy', required=True)
    ap.add_argument('--reference', required=True)
    ap.add_argument('--reference-thermal', default=None,
                    help='reference library for the c_* thermal-scattering files (e.g. lib_reference_ace)')
    ap.add_argument('--out', default='results')
    ap.add_argument('--only', nargs='+', default=None)
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    fsum, fdet = out / 'hdf5_summary.csv', out / 'hdf5_comparison.csv'
    done = set()
    if fsum.exists():
        done = {r['material'] for r in csv.DictReader(open(fsum))}
    files = sorted(p.stem for p in Path(a.gennjoy).glob('*.h5'))
    if a.only:
        files = [f for f in files if f in a.only]
    keys = ['material', 'datasets_both', 'identical', 'equal_1e12', 'max_rel_transport',
            'max_rel_transport_path', 'n_transport_gt_1e6', 'n_transport_gt_1e3', 'max_rel_other',
            'only_gennjoy', 'only_reference', 'attrs_different', 'seconds']
    new_sum = not fsum.exists()
    new_det = not fdet.exists()
    with open(fsum, 'a', newline='') as fs, open(fdet, 'a', newline='') as fd:
        ws, wd = csv.writer(fs), csv.writer(fd)
        if new_sum:
            ws.writerow(keys)
        if new_det:
            wd.writerow(['material', 'dataset', 'category', 'status', 'max_rel_diff', 'fraction_rel_gt_1e-3',
                         'n_compared', 'note'])
        for i, name in enumerate(files):
            if name in done:
                continue
            ref_dir = a.reference_thermal if (name.startswith('c_') and a.reference_thermal) else a.reference
            pr = Path(ref_dir) / f'{name}.h5'
            if not pr.exists():
                print(f'  {name}: no reference file {pr}')
                continue
            rows = []
            s = compare_files(name, Path(a.gennjoy) / f'{name}.h5', pr, rows)
            wd.writerows(rows)
            ws.writerow([s[k] for k in keys])
            fs.flush()
            fd.flush()
            print(f'[{i + 1}/{len(files)}] {name:14s} {s["datasets_both"]:6d} datasets, identical {s["identical"]}, '
                  f'max rel. diff. (transport) {s["max_rel_transport"]:.2e}, {s["seconds"]} s', flush=True)
    print(f'\nresults: {fsum}, {fdet}')


if __name__ == '__main__':
    main()
