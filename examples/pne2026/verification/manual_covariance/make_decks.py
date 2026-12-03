"""Hand-written NJOY2016 decks for the covariance verification (Reviewer 1, Comment 6).

Written from the NJOY2016 manual, independently of GenNJOY's input generator: the minimal
chain RECONR - BROADR (600 K) - GROUPR - ERRORR, without the HEATR, GASPR, UNRESR and PURR
steps of the GenNJOY decks. Same evaluation (ENDF/B-VIII.1), tolerance (0.001), temperature,
44-group SCALE structure and weighting spectrum (pin-cell flux, iwt = 1) as Section III.C.
This script only pastes the group boundaries and the weighting spectrum into the decks.
"""
import sys
from pathlib import Path

INP = Path(sys.argv[1])                       # examples/pne2026/sensitivity/inputs
groups = INP.joinpath('groups_scale44.i').read_text().split()
flux = [l.split() for l in INP.joinpath('flux_pincell.i').read_text().strip().splitlines()]
assert len(groups) == 45
GB = ' '.join(groups) + ' /'
WF = '0. 0. 0 0 1 %d\n%d 2\n' % (len(flux), len(flux)) + '\n'.join(' '.join(p) for p in flux) + ' /'

MATS = {'U235': (9228, 'n-092_U_235.endf', True), 'U238': (9237, 'n-092_U_238.endf', True),
        'H1': (125, 'n-001_H_001.endf', False)}

for name, (mat, endf, fis) in MATS.items():
    d = f"""reconr
20 21 /
'{name} ENDF/B-VIII.1, hand-written covariance deck' /
{mat} 0 0 /
0.001 0. /
0 /
broadr
20 21 22 /
{mat} 1 0 0 0. /
0.001 /
600. /
0 /
groupr
20 22 0 23 /
{mat} 1 0 1 3 1 1 1 /
'{name} 44 groups, pin-cell weighting' /
600. /
1.e10 /
44 /
{GB}
{WF}
3 /
"""
    if fis:
        d += "3 452 /\n3 455 /\n3 456 /\n6 18 /\n"
    d += f"""0 /
0 /
errorr
20 22 23 31 0 0 /
{mat} 1 1 1 1 /
1 600. /
0 33 1 1 -1 0. 0. /
44 /
{GB}
{WF}
"""
    if fis:
        for tape, mf, ef in ((32, 31, '/'), (33, 35, '2.53e-2 /')):
            d += f"""errorr
20 22 23 {tape} 0 0 /
{mat} 1 1 1 1 /
1 600. /
0 {mf} 1 1 -1 {ef}
44 /
{GB}
{WF}
"""
    d += "stop\n"
    Path(f'{name}_manual.njoy').write_text(d)
    Path(f'{name}.endf_name').write_text(endf)
print('decks written:', ', '.join(f'{n}_manual.njoy' for n in MATS))
