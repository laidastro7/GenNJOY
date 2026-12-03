#!/usr/bin/env python3
"""
Tests of the origin of the largest ICSBEP deviations (Reviewer 1, comment 7; Section III.A.4 and
Table 4 of the article).

Outliers: models of the statistical set with |C - E| > 1000 pcm or |z| > 3 (GenNJOY library).
For each one:
  (i)   processing  : Delta = k(GenNJOY) - k(reference library, openmc.data.njoy), z_Delta;
  (ii)  code/model  : k(GenNJOY) - C(LANL, MCNP, ENDF/B-VIII.1, NNDC table), with
                      z = difference / sqrt(sigma_MC^2 + sigma_LANL^2);
  (iii) evaluation  : range of C - E over all cases of the same ICSBEP evaluation.
Also prints the statistics by category (Table 3) and the comparison with LANL by category.

Usage: python3 outlier_tests.py Supplementary_ICSBEP.xlsx [--write]
       (--write adds the sheet S6_outliers to the workbook and writes outliers.csv)
"""
import sys

import numpy as np
import pandas as pd

SHORT = {'HEU-COMP-INTER': 'HCI', 'HEU-MET-FAST': 'HMF', 'HEU-SOL-THERM': 'HST', 'LEU-SOL-THERM': 'LST',
         'MIX-MET-FAST': 'MMF', 'PU-MET-FAST': 'PMF', 'PU-SOL-THERM': 'PST', 'U233-MET-FAST': 'UMF',
         'U233-SOL-INTER': 'USI'}


def main():
    xl = sys.argv[1]
    s1 = pd.read_excel(xl, 'S1_per_case')
    for c in ['k_bench', 'sigma_bench']:
        s1[c] = pd.to_numeric(s1[c], errors='coerce')
    s1['evaluation_case'] = s1.case.str.split('/').str[0]
    st = s1[s1.in_CE_statistics == 1].copy()
    st['uE_pcm'] = st.sigma_bench * 1e5
    st['CE_LANL_pcm'] = (st.C_LANL_VIII1 - st.k_bench) * 1e5
    st['dL_pcm'] = st['k_GenNJOY-C_LANL_pcm']
    st['z_dL'] = st.dL_pcm / np.hypot(st.sigma_GenNJOY * 1e5, st.uC_LANL_VIII1 * 1e5)

    rng = s1.groupby('evaluation_case')['C-E_GenNJOY_pcm'].agg(['min', 'max', 'size'])
    out = st[(st['C-E_GenNJOY_pcm'].abs() > 1000) | (st.z_GenNJOY.abs() > 3)].copy()
    out = out.join(rng, on='evaluation_case')
    out['test_i_processing'] = np.where(out.z_Delta.abs() < 3, 'not the processing', 'processing?')

    def origin(r):
        if pd.notna(r.dL_pcm):
            return 'data or benchmark (reproduced by LANL)' if abs(r.z_dL) < 3 else 'OpenMC model of the repository'
        return 'no LANL result'
    out['test_ii_LANL'] = out.apply(origin, axis=1)
    out = out.sort_values(['category', 'case'])
    cols = ['case', 'category', 'k_bench', 'uE_pcm', 'C-E_GenNJOY_pcm', 'z_GenNJOY', 'Delta_pcm', 'z_Delta',
            'CE_LANL_pcm', 'dL_pcm', 'z_dL', 'min', 'max', 'size', 'test_i_processing', 'test_ii_LANL']
    o = out[cols].rename(columns={'min': 'eval_CE_min', 'max': 'eval_CE_max', 'size': 'eval_cases'})
    pd.set_option('display.width', 250)
    print(o.round(2).to_string(index=False))
    print(f'\n{len(o)} outliers; max |z_Delta| {o.z_Delta.abs().max():.2f}, max |Delta| {o.Delta_pcm.abs().max():.1f} pcm')
    w = o[o.dL_pcm.notna()]
    print(f'{len(w)} with a LANL result, {int((w.z_dL.abs() < 3).sum())} reproduced (|z| < 3)')

    c = st[st.C_LANL_VIII1.notna()]
    print('\nGenNJOY - LANL over common models: n %d, mean %.1f, SD %.1f' %
          (len(c), c.dL_pcm.mean(), c.dL_pcm.std()))
    cw = c[c.case != 'mix-met-fast-007/case-20']
    print('without mix-met-fast-007/case-20: n %d, mean %.1f, SD %.1f' % (len(cw), cw.dL_pcm.mean(), cw.dL_pcm.std()))
    cat = c.groupby('category').agg(n=('case', 'size'), CE_GenNJOY=('C-E_GenNJOY_pcm', 'mean'),
                                    CE_LANL=('CE_LANL_pcm', 'mean'), diff=('dL_pcm', 'mean'))
    print(cat.round(1).to_string())
    print('\nmedian u_E (pcm), all:', st.uE_pcm.median())
    print(st.groupby('category').uE_pcm.median().to_string())
    if '--write' in sys.argv:
        o.to_csv('outliers.csv', index=False)
        with pd.ExcelWriter(xl, engine='openpyxl', mode='a', if_sheet_exists='replace') as wr:
            o.to_excel(wr, sheet_name='S6_outliers', index=False)
        print('written outliers.csv and sheet S6_outliers')


if __name__ == '__main__':
    main()
