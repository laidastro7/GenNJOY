#!/usr/bin/env python3
"""
Supplementary Table S5 (Reviewer 1, Comment 6): verification of the GenNJOY input decks and data
against the NJOY interface of OpenMC (openmc.data.njoy) and against hand-written NJOY decks.

Reads the outputs of compare_decks.py, compare_hdf5.py, recheck_transport.py and
manual_covariance/compare_covariance.py, prints the counts of Table 3 of the manuscript, and
adds (or replaces) the S5 sheets of the supplementary workbook:

  S5a_summary            counts of Table 3
  S5b_decks              deck comparison, one row per material
  S5c_deck_options       every deck parameter classified "option"
  S5d_hdf5               HDF5 comparison, one row per material
  S5e_transport_recheck  transport datasets above 1e-5, compared again on the union grid
  S5f_covariance         hand-written ERRORR decks against GenNJOY

Usage:
  python3 make_supplementary_s5.py --results results \
      --covariance manual_covariance/covariance_comparison.csv --xlsx Supplementary_ICSBEP.xlsx
"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Font, Alignment

LIMIT = 1e-5
NEAR_ZERO = ['Al27', 'Ar36', 'Ca43', 'Ca46', 'Fe56', 'Pu238', 'Ti47']


def summary(res, cov):
    dc = pd.read_csv(res / 'deck_comparison.csv')
    hs = pd.read_csv(res / 'hdf5_summary.csv')
    hc = pd.read_csv(res / 'hdf5_comparison.csv')
    rc = pd.read_csv(res / 'transport_recheck.csv')
    cv = pd.read_csv(cov)
    rows = []
    add = lambda *r: rows.append(r)

    add('Input decks', 'materials', dc.material.nunique(), '161 incident-neutron and 7 thermal-scattering decks')
    add('Input decks', 'parameters compared', len(dc), '')
    for c in ['identical', 'no effect on data', 'non-transport data', 'option']:
        add('Input decks', c, int((dc.category == c).sum()), '')
    o = dc[dc.category == 'option'].groupby(['module', 'parameter']).material.nunique()
    for (m, p), n in o.items():
        add('Input decks', f'option {m}:{p}', int(n), 'number of decks')

    both = int(hs.datasets_both.sum())
    ident = int(hs.identical.sum()) + int(hs.equal_1e12.sum())
    add('HDF5 data', 'datasets present in both libraries', both, '')
    add('HDF5 data', 'identical or within 1e-12', ident, f'bit-for-bit identical: {int(hs.identical.sum())}')
    d = hc[hc.status == 'different']
    tr = d[d.category == 'transport data']
    ok = tr.max_rel_diff.le(LIMIT)
    add('HDF5 data', 'transport data within 1e-5', int(ok.sum()),
        f'median {tr[ok].max_rel_diff.median():.2g}')
    rx = rc.copy()
    a = rx.material.isin(NEAR_ZERO)
    b = rx.material.isin(['Li7', 'F19'])
    c = ~(a | b)
    xa = rx[a & (rx.kind == 'cross section')]
    add('HDF5 data', 'transport data, single near-zero value', int(a.sum()),
        f'value below {xa.value_at_max.max():.2g} b; elsewhere within {xa.max_rel_floor.max():.2g}')
    xb = rx[b]
    add('HDF5 data', 'transport data, threshold energies (Li7, F19)', int(b.sum()),
        f'grid {xb[xb.kind == "energy grid"].max_rel_union.max():.3g}; xs {xb.max_rel_union.max():.2g}')
    xc = rx[c & (rx.kind == 'cross section')]
    add('HDF5 data', 'transport data, different linearisation', int(c.sum()),
        f'{", ".join(sorted(rx[c].material.unique()))}; max {xc.max_rel_union.max():.2g} at '
        f'{xc.loc[xc.max_rel_union.idxmax(), "energy_eV_at_max"]:.4g} eV '
        f'({xc.loc[xc.max_rel_union.idxmax(), "material"]})')
    assert int(a.sum() + b.sum() + c.sum()) == int((~ok).sum())
    ph = d[d.category == 'photon production (coupled transport)']
    add('HDF5 data', 'photon production', len(ph),
        f'within 1e-5: {int(ph.max_rel_diff.le(LIMIT).sum())}; threshold energy of angular tables: '
        f'{int(ph.max_rel_diff.gt(LIMIT).sum())} (max {ph.max_rel_diff.max():.2g}); one more point: '
        f'{int(ph.max_rel_diff.isna().sum())}')
    sab = d[d.category == 'S(a,b) secondary distribution']
    add('HDF5 data', 'S(a,b) secondary distributions', len(sab),
        f'different size (number of cosines): {int(sab.max_rel_diff.isna().sum())}; '
        f'max of the others {sab.max_rel_diff.max():.2g}')
    ht = d[d.category.isin(['heating (non-transport)', 'gas production (non-transport)'])]
    g = d[d.category == 'gas production (non-transport)']
    add('HDF5 data', 'heating and gas production', len(ht), f'gas production max {g.max_rel_diff.max():.2g}')
    only = hc[hc.status == 'only in reference']
    for cat, s in only.groupby('category'):
        add('HDF5 data', f'only in reference: {cat}', len(s), f'{s.material.nunique()} materials')
    add('HDF5 data', 'only in GenNJOY', int((hc.status == 'only in GenNJOY').sum()), '')
    tot = ident + len(tr) + len(ph) + len(sab) + len(ht)
    assert tot == both, (tot, both)

    t = cv[cv.tape != 'csv']
    add('Covariance', 'ERRORR tapes compared', int((t.kind == 'identical except the title line').sum()),
        'identical except the title line')
    add('Covariance', 'covariance blocks', int((t.kind == 'relative covariance').sum()),
        f'max difference {t[t.kind == "relative covariance"].max_abs_or_rel_difference.max():g}')
    add('Covariance', 'group cross sections', int((t.kind == 'group cross section').sum()),
        f'max difference {t[t.kind == "group cross section"].max_abs_or_rel_difference.max():g}')
    s = cv[cv.tape == 'csv']
    r = (s.max_abs_or_rel_difference / s.max_abs_value).max()
    add('Covariance', 'GenNJOY CSV matrices', len(s), f'max difference / largest element {r:.2g}')
    return pd.DataFrame(rows, columns=['part', 'quantity', 'number', 'details']), dc, hs, rc, cv


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--results', default='results')
    p.add_argument('--covariance', default='manual_covariance/covariance_comparison.csv')
    p.add_argument('--xlsx', required=True)
    a = p.parse_args()
    res = Path(a.results)
    s, dc, hs, rc, cv = summary(res, a.covariance)
    pd.set_option('display.width', 250, 'display.max_colwidth', 120)
    print(s.to_string(index=False))

    ds = pd.read_csv(res / 'deck_summary.csv')
    opt = dc[dc.category == 'option'][['material', 'kind', 'module', 'parameter', 'GenNJOY', 'OpenMC', 'note']]
    rmax = rc.groupby('material').agg(transport_recheck_max_union=('max_rel_union', 'max'),
                                      transport_recheck_max_floor=('max_rel_floor', 'max'))
    hs2 = hs.merge(rmax, left_on='material', right_index=True, how='left')
    sheets = {'S5a_summary': s, 'S5b_decks': ds, 'S5c_deck_options': opt, 'S5d_hdf5': hs2,
              'S5e_transport_recheck': rc, 'S5f_covariance': cv}
    with pd.ExcelWriter(a.xlsx, engine='openpyxl', mode='a', if_sheet_exists='replace') as w:
        for n, df in sheets.items():
            df.to_excel(w, sheet_name=n, index=False)
    wb = load_workbook(a.xlsx)
    for n in sheets:
        ws = wb[n]
        ws.freeze_panes = 'A2' if n == 'S5a_summary' else 'B2'
        for c in ws[1]:
            c.font = Font(bold=True)
    ws = wb['README']
    marker = 'Sheets S5 (Reviewer 1, comment 6)'
    if not any(c.value == marker for c in ws['A']):
        lines = ['', marker,
                 '  Verification of the input decks and data of GenNJOY against the NJOY interface of',
                 '  OpenMC (openmc.data.njoy, OpenMC 0.15.0) and against hand-written NJOY2016 decks;',
                 '  scripts in examples/pne2026/verification of the archived release.',
                 '  S5a_summary            counts of Table 3 of the manuscript',
                 '  S5b_decks              parameters of the NJOY decks by category, one row per material',
                 '  S5c_deck_options       parameters that differ by processing option',
                 '  S5d_hdf5               HDF5 datasets compared, one row per material',
                 '  S5e_transport_recheck  transport datasets differing by more than 1e-5, compared again',
                 '                         on the union of the energy grids',
                 '  S5f_covariance         hand-written RECONR-BROADR-GROUPR-ERRORR decks (1H, 235U, 238U)',
                 '                         against the ERRORR tapes and CSV matrices of GenNJOY',
                 '  relative difference     |a - b| / max(|a|, |b|)']
        r = ws.max_row + 1
        for i, t in enumerate(lines):
            ws.cell(row=r + i, column=1, value=t)
    wb.save(a.xlsx)
    print('written', a.xlsx)


if __name__ == '__main__':
    main()
