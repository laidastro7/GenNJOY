#!/usr/bin/env python3
"""
Deck-level verification of GenNJOY (Reviewer 1, Comment 6).

For every material of the ICSBEP library, the NJOY2016 input deck written by GenNJOY is
compared, module by module and parameter by parameter, with the deck that OpenMC's own
NJOY interface writes for the same ENDF file and temperatures (openmc.data.njoy.make_ace
and make_ace_thermal, as called by IncidentNeutron.from_njoy and ThermalScattering.from_njoy,
i.e. the route of the reference library of Section III.A). NJOY is not run: the OpenMC
deck is captured when make_ace passes it to openmc.data.njoy.run.

Both decks are parsed into NJOY modules and cards; every parameter is filled with its
NJOY2016 default when a card ends early ("/"), and each difference is classified:

  identical            same value
  no effect on data    titles, print flags, tape (unit) numbers
  non-transport data   partial KERMA (HEATR npk / mtk): heating data, not used to transport neutrons
  option               a different processing option; its effect on the data is quantified by
                       compare_hdf5.py

Usage:
  python3 compare_decks.py --neutron-batch ../icsbep/neutron_process_batch_394.i \
      --tsl-batch ../icsbep/tsl_process_batch_394.i \
      --neutron-dir ../../../gennjoy/data/incident_neutron_endf \
      --thermal-dir ../../../gennjoy/data/thermal_scattering_endf \
      --gennjoy-decks ../../../gennjoy/data/njoy_input_decks --out results
Outputs: <out>/deck_comparison.csv (one row per parameter), <out>/deck_summary.csv
(one row per material), <out>/openmc_decks/*.njoy (the captured OpenMC decks).
"""
import argparse
import csv
import re
import shlex
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

import openmc.data
import openmc.data.njoy as njoy
import openmc.data.thermal

# same name extension as build_reference_library.py (ENDF/B-VIII.1 BeO evaluations)
openmc.data.thermal._THERMAL_NAMES['c_Be_in_BeO'] += ('be_beo',)
openmc.data.thermal._THERMAL_NAMES['c_O_in_BeO'] += ('o_beo',)

MODULES = {'moder', 'reconr', 'broadr', 'heatr', 'gaspr', 'unresr', 'purr', 'acer', 'thermr',
           'groupr', 'errorr', 'covr', 'viewr', 'plotr', 'leapr', 'gaminr', 'dtfr', 'matxsr', 'stop'}


# ------------------------------------------------------------------ parsing
class Captured(Exception):
    pass


def capture(commands, tapein, tapeout, **kw):
    raise Captured(commands)


def openmc_deck_neutron(endf, temps, error):
    njoy.run, saved = capture, njoy.run
    try:
        with tempfile.TemporaryDirectory() as tmp:
            kw = {k: str(Path(tmp) / k) for k in ('acer', 'pendf', 'heatr', 'broadr', 'gaspr', 'purr')}
            njoy.make_ace(endf, temps, output_dir=tmp, error=error, **kw)
    except Captured as c:
        return c.args[0]
    finally:
        njoy.run = saved
    raise RuntimeError('make_ace did not call run')


def openmc_deck_thermal(endf_n, endf_t, temps, error):
    njoy.run, saved = capture, njoy.run
    try:
        with tempfile.TemporaryDirectory() as tmp:
            njoy.make_ace_thermal(endf_n, endf_t, temps, output_dir=tmp, ace=str(Path(tmp) / 'ace'),
                                  error=error)
    except Captured as c:
        return c.args[0]
    finally:
        njoy.run = saved
    raise RuntimeError('make_ace_thermal did not call run')


def card_tokens(line):
    """Tokens of one NJOY free-format card; text after '/' (outside quotes) is ignored."""
    out, buf, q = [], '', False
    for ch in line:
        if ch == "'":
            q = not q
            buf += ch
        elif ch == '/' and not q:
            break
        else:
            buf += ch
    try:
        toks = shlex.split(buf, posix=False)
    except ValueError:
        toks = buf.split()
    return toks


def parse_deck(text):
    """[(module, [card tokens, ...]), ...]; a card is one line, comment lines ('--') dropped."""
    mods = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith('--') or line.startswith('#'):
            continue
        word = re.split(r'[\s/]', line, 1)[0].lower()
        if word in MODULES:
            mods.append((word, []))
            continue
        if mods:
            mods[-1][1].append(card_tokens(line))
    return [(m, c) for m, c in mods if m != 'stop']


def num(t):
    t = t.strip("'")
    try:
        return int(t)
    except ValueError:
        try:
            return float(t.replace('d', 'e').replace('D', 'e'))
        except ValueError:
            return t


def fill(tokens, names, defaults):
    vals = [num(t) for t in tokens]
    d = {}
    for i, n in enumerate(names):
        d[n] = vals[i] if i < len(vals) else defaults.get(n)
    return d


# ------------------------------------------------------------------ module semantics (NJOY2016 manual)
def p_reconr(cards):
    c3 = fill(cards[2], ['mat', 'ncards', 'ngrid'], {'ncards': 0, 'ngrid': 0})
    c4 = fill(cards[3], ['err', 'tempr', 'errmax', 'errint'], {'tempr': 0.0})
    if c4['errmax'] is None:
        c4['errmax'] = 10 * c4['err']
    if c4['errint'] is None:
        c4['errint'] = c4['err'] / 20000
    return {'mat': c3['mat'], 'ngrid': c3['ngrid'], 'err': c4['err'], 'tempr': c4['tempr'],
            'errmax': c4['errmax'], 'errint': c4['errint'],
            'title': ' '.join(cards[1]), 'ncards (descriptive text)': c3['ncards']}


def p_broadr(cards):
    c2 = fill(cards[1], ['mat1', 'ntemp2', 'istart', 'istrap', 'temp1'],
              {'istart': 0, 'istrap': 0, 'temp1': 0.0})
    c3 = fill(cards[2], ['errthn', 'thnmax', 'errmax', 'errint'], {'thnmax': 1.0e6})
    if c3['errmax'] is None:
        c3['errmax'] = 10 * c3['errthn']
    if c3['errint'] is None:
        c3['errint'] = c3['errthn'] / 20000
    temps = [num(t) for t in cards[3]]
    return {**{k: c2[k] for k in ('mat1', 'ntemp2', 'istart', 'istrap', 'temp1')}, **c3,
            'temperatures': ' '.join(f'{float(t):g}' for t in temps)}


def p_heatr(cards):
    c2 = fill(cards[1], ['matd', 'npk', 'nqa', 'ntemp', 'local', 'iprint', 'ed'],
              {'npk': 0, 'nqa': 0, 'ntemp': 0, 'local': 0, 'iprint': 0, 'ed': None})
    mtk = ' '.join(cards[2]) if c2['npk'] and len(cards) > 2 else ''
    return {**{k: c2[k] for k in ('matd', 'npk', 'nqa', 'ntemp', 'local', 'iprint')}, 'mtk': mtk}


def p_gaspr(cards):
    return {}


def _sig(cards, i):
    return ' '.join(f'{float(num(t)):g}' for t in cards[i]) if len(cards) > i else ''


def p_unresr(cards):
    c2 = fill(cards[1], ['matd', 'ntemp', 'nsigz', 'iprint'], {'iprint': 0})
    return {**c2, 'temperatures': _sig(cards, 2), 'sigz': _sig(cards, 3)}


def p_purr(cards):
    c2 = fill(cards[1], ['matd', 'ntemp', 'nsigz', 'nbin', 'nladr', 'iprint', 'nunx'],
              {'iprint': 1, 'nunx': 0})
    return {**c2, 'temperatures': _sig(cards, 2), 'sigz': _sig(cards, 3)}


def p_thermr(cards):
    c2 = fill(cards[1], ['matde', 'matdp', 'nbin', 'ntemp', 'iin', 'icoh', 'iform', 'natom', 'mtref',
                         'iprint'], {'iform': 0, 'natom': 1, 'iprint': 0})
    c4 = fill(cards[3], ['tol', 'emax'], {})
    return {**c2, 'temperatures': _sig(cards, 2), **c4}


def p_acer(cards):
    c2 = fill(cards[1], ['iopt', 'iprint', 'itype', 'suff', 'nxtra'],
              {'iprint': 1, 'itype': 1, 'suff': '.00', 'nxtra': 0})
    d = {k: c2[k] for k in ('iopt', 'iprint', 'itype', 'suff', 'nxtra')}
    d['suff'] = f"{float(str(d['suff']).lstrip('.') or 0):g}"
    i = 3 + (1 if c2['nxtra'] else 0)             # card 3 = title (index 2), card 4 only if nxtra > 0
    if c2['iopt'] == 1:
        c5 = fill(cards[i], ['matd', 'tempd'], {'tempd': 300.0})
        c6 = fill(cards[i + 1] if len(cards) > i + 1 else [], ['newfor', 'iopp', 'ismooth'],
                  {'newfor': 1, 'iopp': 1, 'ismooth': 1})
        c7 = fill(cards[i + 2] if len(cards) > i + 2 else [], ['thin1', 'thin2', 'thin3'], {})
        d.update(c5)
        d.update(c6)
        d.update({k: v for k, v in c7.items()})
    elif c2['iopt'] == 2:
        c8 = fill(cards[i], ['matd', 'tempd', 'tname', 'nza'], {'nza': 1})
        zaids = ' '.join(cards[i + 1])
        c9 = fill(cards[i + 2], ['mti', 'nbint', 'mte', 'ielas', 'nmix', 'emax', 'iwt'],
                  {'nmix': 1, 'emax': 1000.0, 'iwt': 1})
        d.update(c8)
        d['zaids'] = zaids
        d.update(c9)
    d['title'] = ' '.join(cards[2])
    return d


PARSERS = {'reconr': p_reconr, 'broadr': p_broadr, 'heatr': p_heatr, 'gaspr': p_gaspr, 'unresr': p_unresr,
           'purr': p_purr, 'thermr': p_thermr, 'acer': p_acer}

NO_EFFECT = {('reconr', 'title'), ('reconr', 'ncards (descriptive text)'), ('acer', 'title'),
             ('acer', 'iprint'), ('heatr', 'iprint'), ('unresr', 'iprint'), ('purr', 'iprint'),
             ('thermr', 'iprint'), ('acer', 'suff'), ('acer', 'tname')}
NON_TRANSPORT = {('heatr', 'npk'), ('heatr', 'mtk')}
NOTES = {
    ('heatr', 'npk'): 'partial KERMA factors (MT 302, 318, 402, 444) requested by OpenMC; total KERMA (MT 301) '
                      'computed by both',
    ('heatr', 'mtk'): 'list of partial KERMA factors',
    ('purr', 'nsigz'): 'number of background cross sections of the Bondarenko factors in MF2/MT153; the '
                       'probability tables used by ACER are the same',
    ('purr', 'sigz'): 'background cross sections of the Bondarenko factors',
    ('unresr', '*'): 'UNRESR writes MF2/MT152 self-shielded cross sections, which ACER does not use when PURR '
                     'probability tables are present',
    ('purr', '*'): 'PURR run by OpenMC for every nuclide; it writes nothing for a nuclide without unresolved '
                   'resonance parameters',
    ('thermr', '*'): 'additional free-gas THERMR run (MT 221) of OpenMC; the ACE table is made from the bound '
                     'S(alpha,beta) THERMR run',
    ('moder', '*'): 'format conversion of the tapes (ASCII/binary)',
    ('thermr', 'mtref'): 'MT number under which THERMR stores the bound inelastic data on the PENDF tape',
    ('acer', 'mti'): 'MT number of the inelastic data read by ACER (same data, see thermr mtref)',
    ('acer', 'mte'): 'MT number of the elastic data read by ACER (same data)',
    ('thermr', 'nbin'): 'number of equiprobable outgoing angles per incident/outgoing energy pair',
}


LABELS = {('thermr', 'mtref'), ('acer', 'mti'), ('acer', 'mte')}


def classify(mod, key, a, b):
    if (mod, key) in LABELS and a and b and a != b:
        return 'no effect on data'          # MT numbers used to label the same data on the PENDF tape
    if a == b or (isinstance(a, (int, float)) and isinstance(b, (int, float)) and
                  abs(float(a) - float(b)) <= 1e-9 * max(1.0, abs(float(a)), abs(float(b)))):
        return 'identical'
    if (mod, key) in NO_EFFECT:
        return 'no effect on data'
    if (mod, key) in NON_TRANSPORT:
        return 'non-transport data'
    return 'option'


# ------------------------------------------------------------------ alignment
def semantic_modules(mods):
    """Modules with their parameters; MODER dropped (format only). For TSL decks, keep only the
    bound THERMR run (iin = 2) as 'thermr' and report the free-gas run (iin = 1) separately."""
    out = []
    for m, cards in mods:
        if m == 'moder':
            continue
        try:
            p = PARSERS[m](cards)
        except Exception as e:      # malformed or unexpected card layout
            p = {'parse error': repr(e)}
        if m == 'thermr' and p.get('iin') == 1:
            out.append(('thermr (free gas)', p))
        else:
            out.append((m, p))
    return out


def compare(name, kind, gdeck, odeck, rows):
    g = semantic_modules(parse_deck(gdeck))
    o = semantic_modules(parse_deck(odeck))
    gi, oi = defaultdict(list), defaultdict(list)
    for m, p in g:
        gi[m].append(p)
    for m, p in o:
        oi[m].append(p)
    for m in sorted(set(gi) | set(oi), key=lambda s: [x for x, _ in g + o].index(s)):
        for k in range(max(len(gi[m]), len(oi[m]))):
            pg = gi[m][k] if k < len(gi[m]) else None
            po = oi[m][k] if k < len(oi[m]) else None
            occ = f'{m}#{k + 1}' if max(len(gi[m]), len(oi[m])) > 1 else m
            base = m.split(' ')[0]
            if pg is None or po is None:
                note = NOTES.get((base, '*'), '')
                rows.append([name, kind, occ, '(module)', 'present' if pg else 'absent',
                             'present' if po else 'absent', 'module only in one deck',
                             'no effect on data' if (base, '*') in NOTES else 'option', note])
                continue
            for key in list(pg) + [x for x in po if x not in pg]:
                a, b = pg.get(key), po.get(key)
                cat = classify(base, key, a, b)
                rows.append([name, kind, occ, key, a, b, 'same' if cat == 'identical' else 'different', cat,
                             NOTES.get((base, key), '') if cat != 'identical' else ''])
    return


def parse_batch(path):
    pat = re.compile(r'(element_n|element_t|name|temperatures)\s*=\s*(.+?)'
                     r'(?=\s+(?:element_n|element_t|name|temperatures)\s*=|$)')
    jobs = []
    for line in open(path):
        kv = dict(pat.findall(line.split('#')[0].strip()))
        if not kv:
            continue
        if 'element_t' in kv and jobs and 'element_t' not in jobs[-1]:
            jobs[-1].update(kv)
        else:
            jobs.append(kv)
    for j in jobs:
        j['temperatures'] = [float(t) for t in j['temperatures'].replace(',', ' ').split()]
    return jobs


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--neutron-batch', required=True)
    ap.add_argument('--tsl-batch', required=True)
    ap.add_argument('--neutron-dir', required=True)
    ap.add_argument('--thermal-dir', required=True)
    ap.add_argument('--gennjoy-decks', required=True)
    ap.add_argument('--error', type=float, default=0.001)
    ap.add_argument('--out', default='results')
    a = ap.parse_args()
    out = Path(a.out)
    (out / 'openmc_decks').mkdir(parents=True, exist_ok=True)
    gd = Path(a.gennjoy_decks)
    rows, problems = [], []

    jobs = [('neutron', j) for j in parse_batch(a.neutron_batch) if 'element_t' not in j]
    jobs += [('thermal', j) for j in parse_batch(a.tsl_batch) if 'element_t' in j]
    for kind, j in jobs:
        name = j['name']
        gfile = gd / f'{name}.njoy'
        if not gfile.exists():
            problems.append(f'{name}: GenNJOY deck not found ({gfile})')
            continue
        try:
            if kind == 'neutron':
                od = openmc_deck_neutron(str(Path(a.neutron_dir) / j['element_n']), j['temperatures'], a.error)
            else:
                od = openmc_deck_thermal(str(Path(a.neutron_dir) / j['element_n']),
                                         str(Path(a.thermal_dir) / j['element_t']), j['temperatures'], a.error)
        except Exception as e:
            problems.append(f'{name}: OpenMC deck not generated ({e!r})')
            continue
        (out / 'openmc_decks' / f'{name}.njoy').write_text(od)
        compare(name, kind, gfile.read_text(), od, rows)
        print(f'  {kind:8s} {name}')

    hdr = ['material', 'kind', 'module', 'parameter', 'GenNJOY', 'OpenMC', 'status', 'category', 'note']
    with open(out / 'deck_comparison.csv', 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(hdr)
        w.writerows(rows)
    per = defaultdict(Counter)
    for r in rows:
        per[(r[0], r[1])][r[7]] += 1
    cats = ['identical', 'no effect on data', 'non-transport data', 'option']
    with open(out / 'deck_summary.csv', 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['material', 'kind'] + cats + ['options differing'])
        for (m, k), c in per.items():
            opts = sorted({f'{r[2]}:{r[3]}' for r in rows if r[0] == m and r[7] == 'option'})
            w.writerow([m, k] + [c[x] for x in cats] + ['; '.join(opts)])
    tot = Counter(r[7] for r in rows)
    print(f'\n{len(per)} materials, {len(rows)} parameters compared:', dict(tot))
    byopt = Counter(f'{r[2].split("#")[0]}:{r[3]}' for r in rows if r[7] == 'option')
    for k, v in byopt.most_common():
        print(f'  option differing  {k:40s} in {v} decks')
    for p in problems:
        print('PROBLEM:', p)


if __name__ == '__main__':
    main()
