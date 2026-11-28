# GenNJOY user guide

This guide is also shown by option 9 of the `gennjoy` menu and by `gennjoy --help`.

## Overview

```
GenNJOY turns evaluated nuclear data (ENDF-6 files) into continuous-energy libraries
for Monte Carlo codes, with NJOY2016: ACE files (MCNP, Serpent, OpenMC) and HDF5
libraries (OpenMC). It also produces multigroup covariance matrices and perturbed
libraries for sensitivity and uncertainty (S/U) analysis.

Typical workflow (menu options):

    Step 1  option 1          download the ENDF files
    Step 2  options 2 and 3   inventories of the ENDF files -> copy the lines you need
                              into the batch files (neutrons: 2, thermal scattering: 3)
    Step 3  options 4 and 5   NJOY -> ACE files + xsdir        (MCNP, Serpent, OpenMC)
    Step 4  option 6          ACE -> HDF5 library              (OpenMC)
    Step 5  option 7          covariance matrices              (optional, S/U analysis)
    Step 6  option 8          perturbed HDF5 libraries         (optional, S/U analysis)

  * Option 6 is needed only for OpenMC (the ACE files of options 4/5 can be used
    directly by MCNP or Serpent through the xsdir file).
  * Option 7 needs only the ENDF files; option 8 needs the HDF5 library of option 6.

Where things are (inside the installed package folder, shown by
`python -c "import gennjoy, os; print(os.path.dirname(gennjoy.__file__))"`):

    gennjoy/inputs/   control files you edit (batch files, groups.i, flux.i)
    gennjoy/data/     everything GenNJOY reads or writes:
        incident_neutron_endf/, thermal_scattering_endf/   ENDF files (option 1)
        incident_neutron_ace/,  thermal_scattering_ace/    ACE files + xsdir (options 4, 5)
        hdf5_library/                                      OpenMC library (option 6)
        covariance_matrices/, covariance_plots/            option 7
        hdf5_perturbed_library/                            option 8
        njoy_input_decks/                                  NJOY inputs written by options 4, 5
```

## Prerequisites

```
Before the first use, check in a terminal:

    njoy                     NJOY2016 must start (type `stop` and Enter to leave it)
    openmc --version         OpenMC (needed for options 6 and 8)
    openmc-ace-to-hdf5 -h    converter used by option 6 (comes with OpenMC)
    ps2pdf                   optional: PDF plots of option 7 (Ghostscript)

GenNJOY is installed with `pip install -e .` in the cloned repository and started
with the command `gennjoy`. Every option asks its questions one by one; pressing
Enter accepts the default value shown in brackets.
```

## Option 1 — Download raw nuclear data library (ENDF)

```
What it does
  Downloads and unpacks the incident-neutron and thermal-scattering (TSL)
  sublibraries of an evaluation into gennjoy/data/incident_neutron_endf/ and
  gennjoy/data/thermal_scattering_endf/.

Questions
  * Library: [1] ENDF/B-VIII.1, [2] ENDF/B-VIII.0, [3] ENDF/B-VII.1, or [C] your own
    URLs (zip or tar.gz archives).

Result
  One ENDF file per nuclide (e.g. n-092_U_235.endf) and per TSL material
  (e.g. tsl-HinH2O.endf).

Tips
  * Needs internet. Without internet, copy the ENDF files into the two folders by hand.
  * The files of different evaluations should not be mixed in the same folders.
```

## Option 2 — Generate NJOY inputs (incident neutrons)

```
What it does
  Scans gennjoy/data/incident_neutron_endf/ and writes the inventory
  gennjoy/inputs/neutron_inventory.i: one line per nuclide with the temperatures
  you choose.

Questions
  * Temperatures in kelvin, separated by spaces (Enter = 293.6 600 900).

Result and NEXT STEP (required)
  Open neutron_inventory.i, copy the lines of the nuclides you need, and paste them
  into gennjoy/inputs/neutron_process_batch.i: option 4 processes the batch file,
  not the inventory. Line format (one nuclide per line):

      element_n = n-092_U_235.endf          name = U235     temperatures = 293.6 600

  `name` is the name of the nuclide in the library (OpenMC: U235, Gd157, Am242_m1...).
  Temperatures can be edited nuclide by nuclide.
```

## Option 3 — Generate NJOY inputs (thermal scattering)

```
What it does
  Scans gennjoy/data/thermal_scattering_endf/ and writes the inventory
  gennjoy/inputs/tsl_inventory.i, with the temperatures tabulated in each TSL
  evaluation (also stored in temperature_index.json).

Result and NEXT STEP (required)
  Check the temperatures, then copy the blocks you need into
  gennjoy/inputs/tsl_process_batch.i (processed by option 5). A block is the
  incident-neutron file of the bound nuclide followed by the TSL file:

      element_n = n-001_H_001.endf
      element_t = tsl-HinH2O.endf                name = lwtr   temperatures = 293.6 600

  The temperatures of a TSL must be temperatures tabulated in its evaluation.
```

## Option 4 — Run NJOY processing (incident neutrons)

```
What it does
  Runs NJOY2016 for every line of the batch file (RECONR, BROADR, HEATR, GASPR,
  PURR, ACER...), several nuclides in parallel, the longest first.

Questions
  * Batch file (Enter = gennjoy/inputs/neutron_process_batch.i)
  * NJOY command (Enter = njoy found in PATH)
  * ENDF folder (Enter = gennjoy/data/incident_neutron_endf)
  * Number of CPUs (Enter = all)
  * Reconstruction tolerance (Enter = 0.001, i.e. 0.1 %)

Result
  gennjoy/data/incident_neutron_ace/: one ACE file per nuclide and temperature and
  the xsdir file; NJOY inputs and outputs in gennjoy/data/njoy_input_decks/;
  execution_njoy.log. Processing times are saved and used to order the next runs.

Warning
  The folder incident_neutron_ace/ is emptied at the start of every run: copy
  results you want to keep (or the HDF5 library of option 6) before a new run.
```

## Option 5 — Run NJOY processing (thermal scattering)

```
What it does
  Runs NJOY2016 (THERMR, ACER) for every block of the TSL batch file.

Questions
  * Batch file (Enter = gennjoy/inputs/tsl_process_batch.i)
  * NJOY command, incident-neutron folder, TSL folder, CPUs, tolerance (as option 4)

Result
  gennjoy/data/thermal_scattering_ace/: ACE files and xsdir (emptied at each run,
  as for option 4).
```

## Option 6 — Convert ACE libraries to HDF5 (OpenMC)

```
What it does
  Converts the ACE files of options 4 and 5 with openmc-ace-to-hdf5 and writes the
  OpenMC library gennjoy/data/hdf5_library/ with its cross_sections.xml.

Questions
  * Incident-neutron ACE folder and TSL ACE folder (Enter = the package folders)

Use in OpenMC
      export OPENMC_CROSS_SECTIONS=<package>/gennjoy/data/hdf5_library/cross_sections.xml
  or, in Python:  materials.cross_sections = ".../cross_sections.xml"

Tip
  All temperatures of a nuclide are merged into one HDF5 file.
```

## Option 7 — Generate covariance matrices (ERRORR & COVR)

```
What it does
  Runs NJOY (RECONR, BROADR, PURR, GROUPR, ERRORR, COVR, VIEWR) and writes
  multigroup relative covariance matrices of the cross sections (MF33, including the
  cross-reaction blocks), of nu-bar (MF31) and of the prompt fission spectrum (MF35).

Inputs
  * gennjoy/inputs/covariance_process_batch.i: same line format as option 4, one
    temperature per nuclide.
  * gennjoy/inputs/groups.i: group boundaries in eV, ascending, separated by spaces
    or new lines (N groups = N+1 values). It can be written by option 7 itself (below).
  * gennjoy/inputs/flux.i (optional): weighting spectrum, two columns E (eV) and flux.

Questions
  * Batch file
  * Energy groups:
      1 = the existing inputs/groups.i (its number of groups and range are shown)
      2 = a well-known structure, written to inputs/groups.i: CASMO-2 to CASMO-70,
          SCALE-44, MPACT-51/60/69, XMAS-172, VITAMIN-J-175, SCALE-252, TRIPOLI-315,
          SHEM-361 (Enter = SCALE-44)
      3 = custom: number of groups, lowest and highest energy; the groups are equally
          spaced in lethargy and written to inputs/groups.i
      4 = an NJOY built-in structure (ign=19)
    With 2 and 3 the previous file is kept as inputs/groups.i.bak. Option 8 uses the
    same groups.i, so sensitivities and covariances share one group structure.
  * Weighting function: 1 = flux.i, 2 = constant, 3 = 1/E, 4 = 1/E + fission spectrum
  * NJOY command, ENDF folder, reactions to plot, CPUs, plots y/n
  * nu-bar and fission-spectrum covariances y/n, and efmean: MF35 matrices are given
    for ranges of incident energy, and ERRORR uses the one that contains efmean.
    Choices: 1 = thermal system (0.0253 eV, default), 2 = intermediate spectrum
    (1e5 eV), 3 = fast system (2e6 eV), or any energy in eV. The MF35 ranges of each
    isotope and the range that will be used are printed.

Result (gennjoy/data/covariance_matrices/)
  <nuclide>.coverx (MF33), <nuclide>_mf31.errorr, <nuclide>_mf35.errorr, NJOY
  inputs/outputs, and csv/: one CSV file per block, named
  <nuclide>_MF<mf>_MT<mt>_MT<mt1>.csv (relative covariances, group 1 = lowest
  energy) and <nuclide>_group_bounds_eV.csv. PDF plots in covariance_plots/.
```

## Option 8 — Create perturbed HDF5 library (sensitivity analysis)

```
What it does
  Writes copies of one nuclide of the HDF5 library (option 6) in which one reaction
  is multiplied by (1 + p/100) in one energy group (or over the whole energy range),
  one copy per reaction, group and sign. Run OpenMC with each copy to obtain the
  sensitivity of your result to that reaction, group by group.

Questions (q at any question = back to the menu)
  * HDF5 library folder (Enter = gennjoy/data/hdf5_library)
  * Nuclide (list shown; a misspelt name is asked again)
  * Reactions (list shown): 1 = all of them, 2 = main reactions (default: 2, 4, 16, 18,
    102, 452, 1018 among those available), 3 = MT numbers typed by the user
  * Energy range: 1 = every group of inputs/groups.i, 2 = selected groups (e.g. 1-10, 25),
    3 = whole energy range (one library per reaction, integral sensitivity)
  * For 1 and 2, the group structure: the existing inputs/groups.i (its number of
    groups is shown), a well-known structure or a custom one (as in option 7). If
    covariance matrices of this nuclide exist (option 7), their groups are compared and a
    difference is reported: sensitivities and covariances must share the same groups.
  * p in % (Enter = 10 % per group, 2 % for the whole range) and the signs:
    1 = +p and -p (default, central differences), 2 = +p only, 3 = -p only
  * For MT=2 of a nuclide with S(alpha,beta) data (e.g. H1 in water): also perturb the
    thermal scattering cross sections below their upper energy? (Enter = yes)
  * Before starting: the number of libraries, the disk space they need and the free
    space are shown; existing folders can be replaced, kept or the run cancelled.

Reactions
  * Cross sections: the MT is applied to the reactions OpenMC actually uses
    (e.g. MT=4 -> inelastic levels MT=51-91; MT=18 -> MT=18 or MT=19/20/21/38).
  * nu-bar: MT=452 (total), 455 (delayed), 456 (prompt), as a function of the
    incident energy. Prompt fission spectrum: MT=1018, as a function of the outgoing
    energy, renormalised to 1 (not available for the whole range: no effect).

Result (gennjoy/data/hdf5_perturbed_library/)
  One folder per reaction, group and sign, e.g. U238_MT102_G25_+10pct/ or
  U235_MT452_ALL_-2pct/, with the perturbed HDF5 file(s), a cross_sections.xml
  (perturbed file + every other file of the original library, paths relative to the
  folder: move gennjoy/data as a whole) and perturbation_report.json (what was changed
  and the verification: ratio 1 + p/100 inside the group, data unchanged elsewhere).
  manifest.csv lists every library of the folder: folder, nuclide, MT, reaction,
  group, e_low_eV, e_high_eV, percent, verified, thermal, warnings.

How to compute a sensitivity
  Run the same OpenMC model with the +p and -p libraries (independent seeds) and use
      S = (k+ - k-) / (2 (p/100) k0)
  The statistical uncertainty is sqrt(s+^2 + s-^2) / (2 (p/100) k0). p must be large
  enough for k+ - k- to be much larger than the uncertainty of k (10 % per group).
  Combine S with the covariance matrices of option 7 (sandwich rule, var(k)/k^2 = S^T C S).

From Python (no prompts)
      from gennjoy.perturbation import write_perturbed_library
      write_perturbed_library("hdf5_library/cross_sections.xml", "pert",
                              "U238", 102, 6.0, 10.0, 0.10)
  A complete example: examples/pne2026/sensitivity in the repository.
```

## Troubleshooting

  * "NJOY executable not found": install NJOY2016 and put `njoy` in PATH, or give its
    full path when asked.
  * "openmc-ace-to-hdf5 not found": activate the environment where OpenMC is installed.
  * A nuclide fails in option 4: see its NJOY output in gennjoy/data/njoy_input_decks/
    and execution_njoy.log; the other nuclides are not affected.
  * Option 8 says "no data in this range": the reaction is zero there (e.g. below a
    threshold); nothing is written for that group.
  * Questions, bugs: https://github.com/laidastro7/GenNJOY/issues

