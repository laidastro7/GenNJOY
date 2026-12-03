#!/usr/bin/env bash
# Hand-written NJOY2016 covariance decks (RECONR-BROADR-GROUPR-ERRORR) for H1, U235, U238 at 600 K,
# run with NJOY directly, and compared with the GenNJOY covariance outputs of sensitivity/covariance_600K.
#     cd examples/pne2026/verification/manual_covariance && bash run_manual_covariance.sh
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../../../.." && pwd)"
ENDF="${NEUTRON_DATA:-$REPO/gennjoy/data/incident_neutron_endf}"
NJOY="${NJOY:-$(command -v njoy)}"
cd "$HERE"
python3 make_decks.py "$REPO/examples/pne2026/sensitivity/inputs"
for n in H1 U235 U238; do
  mkdir -p "run_$n"; cp "${n}_manual.njoy" "run_$n/input"; cp "$ENDF/$(cat $n.endf_name)" "run_$n/tape20"
  ( cd "run_$n" && s=$(date +%s) && "$NJOY" < input > output 2>&1 && echo "$n: $(( $(date +%s) - s )) s" ) &
done
wait
rm -f run_*/tape20 run_*/tape21 run_*/tape22 run_*/tape23
python3 compare_covariance.py "$HERE" "$REPO/examples/pne2026/sensitivity/covariance_600K" "$HERE/covariance_comparison.csv"
