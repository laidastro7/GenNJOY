#!/usr/bin/env bash
# =============================================================================
# Verification of GenNJOY against OpenMC's own NJOY route (Reviewer 1, Comment 6)
#
#   1. deck level : every NJOY2016 deck written by GenNJOY for the ICSBEP library is compared,
#                   module by module, with the deck written by openmc.data.njoy for the same
#                   ENDF file and temperature (NJOY is not run)              -> results/deck_*.csv
#   2. data level : every HDF5 file of the GenNJOY library is compared with the corresponding
#                   file of the reference library built with openmc.data.njoy -> results/hdf5_*.csv
#   3. recheck    : transport datasets differing by more than 1e-5 are compared again on the
#                   union of their energy grids                       -> results/transport_recheck.csv
#   (covariance data: manual_covariance/run_manual_covariance.sh; supplementary Table S5:
#    python3 make_supplementary_s5.py --xlsx Supplementary_ICSBEP.xlsx)
#
#     cd examples/pne2026/verification
#     bash run_verification.sh [ICSBEP_DIR]      (default: /mnt/d/work_ubuntu/ICSBEP_reprocessing)
#
# ICSBEP_DIR must contain lib_GenNJOY/, lib_reference/ and lib_reference_ace/ (run_comment3.sh).
# Step 2 is resumable: run the script again after an interruption (Ctrl+C) and the materials
# already compared are skipped.
# =============================================================================
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../../.." && pwd)"
ICS="${1:-/mnt/d/work_ubuntu/ICSBEP_reprocessing}"
OUT="$HERE/results"
mkdir -p "$OUT"
T0=$(date +%s)
{
  echo "date: $(date -Is)"; echo "host: $(uname -n)"; echo "cpu: $(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2)"
  python3 -c "import openmc, h5py, numpy; print('openmc', openmc.__version__, '| h5py', h5py.__version__, '| numpy', numpy.__version__)"
} > "$OUT/environment.txt"

echo "[1/3] NJOY decks: GenNJOY vs openmc.data.njoy"
python3 "$HERE/compare_decks.py" \
    --neutron-batch "$REPO/examples/pne2026/icsbep/neutron_process_batch_394.i" \
    --tsl-batch "$REPO/examples/pne2026/icsbep/tsl_process_batch_394.i" \
    --neutron-dir "$REPO/gennjoy/data/incident_neutron_endf" \
    --thermal-dir "$REPO/gennjoy/data/thermal_scattering_endf" \
    --gennjoy-decks "$REPO/gennjoy/data/njoy_input_decks" \
    --out "$OUT" | tee "$OUT/compare_decks.log"

echo "[2/3] HDF5 data: lib_GenNJOY vs lib_reference (thermal scattering vs lib_reference_ace)"
python3 "$HERE/compare_hdf5.py" --gennjoy "$ICS/lib_GenNJOY" --reference "$ICS/lib_reference" \
    --reference-thermal "$ICS/lib_reference_ace" --out "$OUT" | tee -a "$OUT/compare_hdf5.log"

echo "[3/3] transport datasets above 1e-5: second comparison on the union of the energy grids"
python3 "$HERE/recheck_transport.py" --gennjoy "$ICS/lib_GenNJOY" --reference "$ICS/lib_reference" \
    --comparison "$OUT/hdf5_comparison.csv" --out "$OUT/transport_recheck.csv" | tee "$OUT/recheck_transport.log"

echo "done in $(( ($(date +%s) - T0) / 60 )) min; results in $OUT"
