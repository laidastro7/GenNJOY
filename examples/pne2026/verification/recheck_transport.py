#!/usr/bin/env python3
"""
Second look at the transport data that compare_hdf5.py found different by more than 1e-5
(Reviewer 1, Comment 6).

compare_hdf5.py compares two arrays of the same shape element by element. When the two
energy grids have the same number of points but slightly different energies (for example a
threshold written with seven significant digits on one side and in binary on the other), the
element-by-element comparison measures a shift of the grid, not a difference of the cross
sections. This script compares each such cross section again on the union of its two energy
grids (linear interpolation, the interpolation law of the HDF5 data), and reports separately:

  max_rel_union      largest relative difference on the union grid;
  value_at_max       larger of the two values (b) at that energy;
  max_rel_floor      largest relative difference where at least one value exceeds
                     1e-6 of the largest value of the cross section (removes single points
                     where one library has a value below about 1e-9 b and the other zero);
  max_abs_over_max   largest absolute difference divided by the largest value.

Energy grids with a different number of points are listed with both sizes.

Usage:
  python3 recheck_transport.py --gennjoy LIB_GenNJOY --reference LIB_reference \
      --comparison results/hdf5_comparison.csv --out results/transport_recheck.csv
"""
import argparse
import csv
import os
import re

os.environ.setdefault('HDF5_USE_FILE_LOCKING', 'FALSE')
import h5py
import numpy as np

FLOOR = 1e-6


def grid(f, mat, temp):
    return f[f'{mat}/energy/{temp}'][()]


def xs_on_grid(f, mat, path):
    temp = path.split('/')[-2]
    d = f[path]
    e = grid(f, mat, temp)
    i0 = int(d.attrs.get('threshold_idx', 0))
    x = d[()]
    return e[i0:i0 + len(x)], x


def recheck_xs(fa, fb, mat, path):
    ea, xa = xs_on_grid(fa, mat, path)
    eb, xb = xs_on_grid(fb, mat, path)
    e = np.union1d(ea, eb)
    ya = np.interp(e, ea, xa, left=0.0, right=0.0)
    yb = np.interp(e, eb, xb, left=0.0, right=0.0)
    big = np.maximum(np.abs(ya), np.abs(yb))
    m = big.max()
    d = np.abs(ya - yb)
    rel = np.where(big > 0, d / np.where(big > 0, big, 1.0), 0.0)
    i = int(np.argmax(rel))
    relf = np.where(big > FLOOR * m, rel, 0.0)
    j = int(np.argmax(relf))
    return dict(n_gennjoy=len(xa), n_reference=len(xb), n_union=len(e),
                max_rel_union=rel[i], energy_eV_at_max=e[i], value_at_max=big[i],
                max_rel_floor=relf[j], energy_eV_at_max_floor=e[j],
                max_abs_over_max=d.max() / m if m > 0 else 0.0)


def recheck_grid(fa, fb, path):
    a, b = fa[path][()], fb[path][()]
    out = dict(n_gennjoy=len(a), n_reference=len(b))
    if len(a) == len(b):
        rel = np.abs(a - b) / np.maximum(np.maximum(np.abs(a), np.abs(b)), 1e-300)
        i = int(np.argmax(rel))
        out.update(max_rel_union=rel[i], energy_eV_at_max=a[i], value_at_max=a[i])
    else:
        e = np.union1d(a, b)
        out.update(n_union=len(e),
                   only_gennjoy=len(np.setdiff1d(a, b)), only_reference=len(np.setdiff1d(b, a)))
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--gennjoy', required=True)
    p.add_argument('--reference', required=True)
    p.add_argument('--comparison', required=True)
    p.add_argument('--out', required=True)
    p.add_argument('--threshold', type=float, default=1e-5)
    a = p.parse_args()

    rows = []
    with open(a.comparison, newline='') as fh:
        for r in csv.DictReader(fh):
            if r['category'] != 'transport data' or r['status'] != 'different':
                continue
            v = r['max_rel_diff']
            if v not in ('', 'nan') and float(v) <= a.threshold:
                continue
            rows.append(r)

    out = []
    files = {}
    for r in rows:
        mat, path = r['material'], r['dataset']
        if mat not in files:
            files[mat] = (h5py.File(os.path.join(a.gennjoy, f'{mat}.h5'), 'r'),
                          h5py.File(os.path.join(a.reference, f'{mat}.h5'), 'r'))
        fa, fb = files[mat]
        rec = dict(material=mat, dataset=path, max_rel_elementwise=r['max_rel_diff'])
        if path.endswith('/xs') and '/reactions/' in path:
            rec.update(kind='cross section', **recheck_xs(fa, fb, mat, path))
        elif re.search(r'/energy/[^/]+$', path):
            rec.update(kind='energy grid', **recheck_grid(fa, fb, path))
        else:
            rec.update(kind='other')
        out.append(rec)
    for fa, fb in files.values():
        fa.close(); fb.close()

    keys = ['material', 'dataset', 'kind', 'max_rel_elementwise', 'n_gennjoy', 'n_reference', 'n_union',
            'only_gennjoy', 'only_reference', 'max_rel_union', 'energy_eV_at_max', 'value_at_max',
            'max_rel_floor', 'energy_eV_at_max_floor', 'max_abs_over_max']
    with open(a.out, 'w', newline='') as fh:
        w = csv.DictWriter(fh, fieldnames=keys)
        w.writeheader()
        for rec in out:
            w.writerow({k: (f'{v:.6g}' if isinstance(v, (float, np.floating)) else v)
                        for k, v in rec.items()})

    xs = [r for r in out if r['kind'] == 'cross section']
    print(f'{len(rows)} transport datasets above {a.threshold:g} (element by element), '
          f'{len(xs)} cross sections, {len(out) - len(xs)} other')
    if xs:
        mats = sorted({r['material'] for r in xs})
        for m in mats:
            s = [r for r in xs if r['material'] == m]
            print(f'  {m:8s} {len(s):4d} xs  union max {max(r["max_rel_union"] for r in s):.3g}'
                  f'  floor max {max(r["max_rel_floor"] for r in s):.3g}'
                  f'  abs/max {max(r["max_abs_over_max"] for r in s):.3g}')
    for r in out:
        if r['kind'] != 'cross section':
            print('  ', r['dataset'], {k: r.get(k) for k in ('n_gennjoy', 'n_reference', 'max_rel_union',
                                                         'only_gennjoy', 'only_reference')})
    print('results:', a.out)


if __name__ == '__main__':
    main()
