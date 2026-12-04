# Inputs for the results of Yahiaoui et al., Progress in Nuclear Energy (2026)

This folder contains everything needed to reproduce the results reported in the article
with GenNJOY release **v1.1.1** (all releases are archived at https://doi.org/10.5281/zenodo.24818964,
which lists the DOI of each version).

| Item | Version used |
|---|---|
| GenNJOY | v1.1.1 (git tag `v1.1.1`) |
| NJOY2016 | 2016.78 (3 Feb 2025) |
| OpenMC (executable and Python API) | 0.15.0 (git 84fb85977f46) |
| Python | 3.10.20 |
| Ghostscript (`ps2pdf`) | 10.02.1 |
| Nuclear data | ENDF/B-VIII.1 (Nobre et al., Nucl. Data Sheets 210 (2026) 1), neutron and thermal-scattering sublibraries as distributed by NNDC, downloaded with GenNJOY option 1 |
| ICSBEP OpenMC models | mit-crpg/benchmarks, commit `ba41bee5` (17 Sep 2025), folder `icsbep` |
| Operating system | Ubuntu 24.04 LTS under WSL2 |

Install the environment with `conda env create -f environment.yml`, activate it, then install
GenNJOY from the archived release with `pip install -e .` at the repository root, and download
ENDF/B-VIII.1 with option 1 of the `gennjoy` command.

## 1. ICSBEP validation (`icsbep/`)
* `neutron_process_batch_394.i`, `tsl_process_batch_394.i`: the 161 nuclides (293.6 K) and seven
  thermal-scattering evaluations needed by the 394 OpenMC models of mit-crpg/benchmarks (ENDF/B-VIII.1
  file names).
* `process_icsbep_library.sh`: runs GenNJOY options 4, 5, and 6 non-interactively with these batch
  files and records the hardware, software versions, and wall-clock times.
* `build_reference_library.py`: builds the independent reference library from the same ENDF files with
  the NJOY interface of OpenMC (`openmc.data.njoy`), without any GenNJOY code. `--tsl-elastic ace` keeps
  the NJOY incoherent elastic data (used for hydrogen in polyethylene, see the article).
* `run_icsbep_suite.py`: runs a list of models with a given `cross_sections.xml` and identical run
  settings (particles, batches, seed); restartable.
* `analyze_icsbep.py`: per-model results and statistics (Supplementary Tables S1–S4).
* `plot_fig9.py`, `plot_fig10_11.py`: Figures 9, 10, and 11 of the article (TIFF and PNG, 600 dpi).
* `outlier_tests.py Supplementary_ICSBEP.xlsx [--write]`: tests of the origin of the 26 largest
  deviations (|C - E| > 1000 pcm or |z| > 3): reference library (processing), LANL MCNP ENDF/B-VIII.1
  results published by NNDC (code and model), other cases of the same evaluation; Table 4 of the article
  and Supplementary Table S6; also prints the statistics by category of Table 3.
* Corrected model: in `mix-met-fast-007/case-20` of the mit-crpg repository, the outer radius of the HEU
  shell is 5.6104 cm; it is corrected to 5.1604 cm (transposed digits; the other plutonium cores use
  5.1613-5.1655 cm), after which k agrees with the LANL MCNP ENDF/B-VIII.1 result (Section III.A.4 of the
  article). `run_icsbep_validation.sh` applies the correction after the clone; `bash run_icsbep_validation.sh fix`
  applies it to an existing clone and reruns the case with both libraries (`results_*_corrected.csv`, used by
  `analyze`).
* `run_icsbep_validation.sh`: runs the complete chain (clone of the models at commit `ba41bee`,
  C0 conversion, both libraries, OpenMC runs, analysis); `bash run_icsbep_validation.sh pilot` runs
  12 representative models first to estimate the computing time.
* `case_catalog_394.csv`: the 394 models with their status, benchmark value and its source;
  `case_list_394.txt`, `pilot_cases.txt`, `ch2_cases.txt` (models that contain polyethylene).
* `convert_C0.py`: ENDF/B-VIII.1 has no natural-carbon evaluation; this script replaces `C0` in the
  OpenMC models by C12 (0.9893) and C13 (0.0107) atom fractions.
* `check_endf_files.py`: checks that all ENDF files listed in the batch files are present.
* `compare_manual_workflow.py`: comparison of the GenNJOY processing time with a sequential workflow.

## 2. Doppler coefficient (`doppler/`)
* `neutron_process_batch_doppler.i`, `tsl_process_batch_doppler.i`: fuel nuclides at 22 temperatures
  (550-650 K and 850-950 K in 10 K steps) and the other nuclides at 600 K.
* `mosteller_doppler.py`: OpenMC model of the Mosteller pin cell, the 22 calculations, and the
  two-point and least-squares Doppler coefficients.
* Doppler-defect benchmark with the exact specification of Mosteller (UO2 3.1 wt%, fuel at 600 K
  and 900 K, 1400 ppm boron; atom densities of mit-crpg/benchmarks doppler-defect), for the
  comparison with the published MCNP5 values (LA-UR-07-0922):
  `bash prepare_benchmark.sh` (GenNJOY library with U234-U238 and O16 at 600 and 900 K ->
  `library_benchmark/`), then `python3 mosteller_benchmark.py` (resumable: stop with Ctrl+C and run
  the same command again; `--status` shows the progress and the remaining time). Results in
  `benchmark_runs/benchmark_results.csv`.

## 3. Covariance processing (`covariance/`)
* `covariance_process_batch.i`, `groups.i` (70 groups), `flux.i` (OpenMC pin-cell spectrum used as
  weighting function): inputs of GenNJOY option 7 (MF33, MF31, and MF35; efmean = 0.0253 eV) used in
  the first version of the article. The revised sensitivity/uncertainty study uses the inputs of
  `sensitivity/` (SCALE 44-group structure).

## 4. Sensitivity and uncertainty (`sensitivity/`)
Mosteller pin cell at 600 K, ENDF/B-VIII.1, direct perturbations of the HDF5 data with
`gennjoy/perturbation.py` (GenNJOY option 8), central differences with independent seeds,
sandwich rule. Results: `python3 su_analyze.py --preset full` after the campaign
(tables and figures in `results/analysis_full/`).
* `prepare_600K.sh`: processes the library at 600 K (GenNJOY options 4, 5, 6, in a temporary copy of the
  package so that the library already in `gennjoy/data/` is not touched) and the covariance matrices
  (`process_covariances.py`, option 7: SCALE-44 groups, pin-cell spectrum as weighting function, MF33
  with all cross-reaction blocks, MF31, MF35).
* `su_common.py`: model, groups, nuclide-reaction pairs, perturbation sizes, run settings.
* `su_tasks.py`: list of the 1057 OpenMC calculations (10 references with independent seeds, 3
  zero-perturbation tests, whole-range perturbations, linearity study, group-wise perturbations of
  +/-10 %); groups with no data or negligible reaction rates are not computed.
* `su_run.py`: one calculation (perturbed files written and verified, OpenMC run, k recorded).
* `campaign.py`, `run_campaign.sh`, `START_HERE.sh`: the complete campaign in one command
  (OpenMC version check, machine record, restartable runs with progress and remaining time,
  archive of the raw results); `bash START_HERE.sh test` runs a sample of every kind of
  calculation with very few particles. By default all logical CPUs are used, one OpenMC
  calculation per 10 threads (`JOBS`, `THREADS` to change it). `START_HERE.sh` also uses an
  OpenMC 0.15.0 installed without internet in `~/openmc-0.15.0` (or `$OPENMC_ENV`).
* `make_package.sh` builds a self-contained package (library, covariances, scripts) for another
  machine; `README_PACKAGE.md` is its README and `environment_su.yml` its conda environment.
* `su_analyze.py`: sensitivities and their Monte Carlo uncertainties, linearity and sum checks,
  uncertainty of k (sandwich rule with cross-reaction covariances, noise-bias correction), tables
  and figures.
* `plot_covariances.py`: NJOY COVR/VIEWR plots of the covariance matrices.

## 5. Verification of the input decks and data (`verification/`)
Direct verification of GenNJOY (Reviewer 1, comment 6; Section III.A.1 and Table 2 of the article,
Supplementary Table S5), for the 168 materials of the ICSBEP library, against the NJOY interface of
OpenMC (`openmc.data.njoy`, OpenMC 0.15.0) and, for the covariance data, against hand-written NJOY2016
decks. NJOY is not run for the deck and HDF5 comparisons; they need the libraries built in section 1
(`lib_GenNJOY/`, `lib_reference/`, `lib_reference_ace/`).
* `run_verification.sh [ICSBEP_DIR]`: runs the three steps below (about 11 min on a laptop; resumable)
  and writes `results/environment.txt`.
* `compare_decks.py`: captures the decks that `openmc.data.njoy` writes for each material without
  running NJOY and compares every parameter of every module with the GenNJOY deck (NJOY2016 defaults
  for omitted entries); each difference is classified as identical, no effect on the data,
  non-transport (heating) data, or processing option -> `results/deck_comparison.csv`,
  `results/deck_summary.csv`, `results/openmc_decks/`.
* `compare_hdf5.py`: compares the HDF5 files dataset by dataset (cross sections on different grids on the
  union grid; relative difference |a - b| / max(|a|, |b|)) -> `results/hdf5_comparison.csv`,
  `results/hdf5_summary.csv`.
* `recheck_transport.py`: compares again, on the union of the energy grids, the transport datasets that
  differ by more than 1e-5 element by element -> `results/transport_recheck.csv`.
* `manual_covariance/`: hand-written RECONR-BROADR-GROUPR-ERRORR decks for 1H, 235U and 238U
  (`make_decks.py`, `*_manual.njoy`), `run_manual_covariance.sh`, and `compare_covariance.py`, which
  compares the ERRORR tapes record by record with those of GenNJOY (`sensitivity/`, 600 K, 44 groups)
  and with the CSV matrices of GenNJOY -> `manual_covariance/covariance_comparison.csv`.
* `make_supplementary_s5.py --xlsx Supplementary_ICSBEP.xlsx`: prints the counts of Table 2 and writes the
  sheets S5a-S5f of the supplementary workbook.
* `manual_covariance/covariance_checks_manual.csv`: checks of the hand-written ERRORR tapes (module
  `gennjoy/covariance_checks.py`); they give the same remarks as the GenNJOY tapes of Section III.C
  (`verification/results/covariance_checks_gennjoy_600K.csv`, written by
  `python -m gennjoy.covariance_checks sensitivity/covariance_600K <output.csv>`).
