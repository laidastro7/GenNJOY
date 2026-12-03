#!/usr/bin/env bash
# =============================================================================
# Nuclear data of the Doppler-defect benchmark (Mosteller), prepared with GenNJOY:
# U234, U235, U238, O16 at 600 K and 900 K; H1, B10, B11, Zr90-96 and H in H2O at 600 K
# (GenNJOY options 4, 5, 6)  ->  library_benchmark/
#
#     cd examples/pne2026/doppler
#     bash prepare_benchmark.sh
#
# The processing is done in a temporary copy of the package code (_gennjoy_benchmark/),
# so the library already in gennjoy/data/ is left untouched.
# Override the ENDF folders with NEUTRON_DATA=... THERMAL_DATA=...
# =============================================================================
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../../.." && pwd)"
NEUTRON_DATA="${NEUTRON_DATA:-$REPO/gennjoy/data/incident_neutron_endf}"
THERMAL_DATA="${THERMAL_DATA:-$REPO/gennjoy/data/thermal_scattering_endf}"
CPUS="${CPUS:-$(nproc)}"
command -v njoy >/dev/null || { echo "njoy not found in PATH"; exit 1; }
command -v openmc >/dev/null || { echo "openmc not found in PATH"; exit 1; }

TMP="$HERE/_gennjoy_benchmark"
rm -rf "$TMP"
mkdir -p "$TMP/gennjoy/data" "$TMP/gennjoy/inputs"
cp "$REPO"/gennjoy/*.py "$REPO"/gennjoy/*.json "$TMP/gennjoy/" 2>/dev/null || cp "$REPO"/gennjoy/*.py "$TMP/gennjoy/"
ln -s "$NEUTRON_DATA" "$TMP/gennjoy/data/incident_neutron_endf"
ln -s "$THERMAL_DATA" "$TMP/gennjoy/data/thermal_scattering_endf"
PKG="$TMP/gennjoy"
LOG="$HERE/prepare_benchmark.log"
: > "$LOG"
T0=$(date +%s)

echo "[1/3] NJOY, incident neutrons ($CPUS CPUs)" | tee -a "$LOG"
printf '\n%s\n%s\n\n' "$NEUTRON_DATA" "$CPUS" | python3 "$PKG/run_neutron_processing.py" \
    "$HERE/neutron_process_batch_benchmark.i" >> "$LOG" 2>&1
echo "[2/3] NJOY, H in H2O at 600 K" | tee -a "$LOG"
printf '\n%s\n%s\n%s\n\n' "$NEUTRON_DATA" "$THERMAL_DATA" "$CPUS" | python3 "$PKG/run_tsl_processing.py" \
    "$HERE/tsl_process_batch_doppler.i" >> "$LOG" 2>&1
echo "[3/3] ACE -> HDF5" | tee -a "$LOG"
printf '\n\n' | python3 "$PKG/compile_openmc_library.py" >> "$LOG" 2>&1
rm -rf "$HERE/library_benchmark"
cp -r "$PKG/data/hdf5_library" "$HERE/library_benchmark"
echo "      $(ls "$HERE/library_benchmark"/*.h5 | wc -l) HDF5 files in library_benchmark/ (expected 13)" | tee -a "$LOG"
grep -i -E "error|fail" "$LOG" | sort | uniq -c | head -20 || true
rm -rf "$TMP"
echo "done in $(( ($(date +%s) - T0) / 60 )) min (log: $LOG)"
