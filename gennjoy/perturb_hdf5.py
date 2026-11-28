"""
Option 8 of GenNJOY: perturbed HDF5 libraries for sensitivity analysis.

One library is written per (reaction, energy group, sign) in
gennjoy/data/hdf5_perturbed_library/<nuclide>_MT<mt>_G<g>_<+|-><p>pct/ (or _ALL_ for a
perturbation of the whole energy range), with a cross_sections.xml (paths relative to
the folder) and perturbation_report.json. manifest.csv lists every library of the folder.
The perturbation itself is gennjoy.perturbation.write_perturbed_library.
"""
import csv
import json
import re
import shutil
import textwrap
from pathlib import Path

import numpy as np

try:
    from gennjoy import fission_perturbation as fp
    from gennjoy import perturbation as P
    from gennjoy import group_structures as GS
except ImportError:  # running as a script from the package folder
    import fission_perturbation as fp
    import perturbation as P
    import group_structures as GS

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_HDF5_DIR = BASE_DIR / "data" / "hdf5_library"
PERT_DIR = BASE_DIR / "data" / "hdf5_perturbed_library"
GROUPS_FILE = BASE_DIR / "inputs" / "groups.i"
COV_CSV_DIR = BASE_DIR / "data" / "covariance_matrices" / "csv"

DEFAULT_PCT_GROUPS = 10.0      # per group: large enough for k+ - k- to stand out of the noise
DEFAULT_PCT_WHOLE = 2.0        # whole energy range (integral sensitivity)
# main reactions for a reactor S/U study: elastic, inelastic, (n,2n), fission, capture, nu-bar, chi
MAIN_MTS = [2, 4, 16, 18, 102, 452, 1018]

MANIFEST_FIELDS = ["folder", "nuclide", "mt", "reaction", "group", "e_low_eV", "e_high_eV",
                   "percent", "verified", "thermal", "warnings"]


class _Cancel(Exception):
    pass


def _ask(prompt, default=""):
    ans = input(prompt).strip()
    if ans.lower() in ("q", "quit"):
        raise _Cancel
    return ans if ans else default


def _yes(prompt, default=True):
    ans = _ask(f"{prompt} (y/n) [Default: {'y' if default else 'n'}]: ", "y" if default else "n")
    return ans.lower().startswith("y")


def _fmt_size(nbytes):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if nbytes < 1024 or unit == "TB":
            return f"{nbytes:.1f} {unit}" if unit != "B" else f"{nbytes} B"
        nbytes /= 1024.0


def _label(mt):
    return P.REACTION_LABELS.get(mt, fp.NU_MTS.get(mt, "reaction"))


def _compact(mts):
    mts = sorted(mts)
    out, start, prev = [], mts[0], mts[0]
    for m in mts[1:] + [None]:
        if m is not None and m == prev + 1:
            prev = m
            continue
        out.append(f"{start}-{prev}" if prev > start else f"{start}")
        if m is not None:
            start = prev = m
    return ", ".join(out)


def parse_group_selection(text, n_groups):
    """'1-10, 25' -> [1, ..., 10, 25] (validated against 1..n_groups)."""
    sel = set()
    for part in text.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r"(\d+)\s*-\s*(\d+)", part)
        if m:
            a, b = sorted((int(m.group(1)), int(m.group(2))))
            sel.update(range(a, b + 1))
        elif part.isdigit():
            sel.add(int(part))
        else:
            raise ValueError(f"cannot read '{part}'")
    bad = sorted(g for g in sel if not 1 <= g <= n_groups)
    if bad:
        raise ValueError(f"groups outside 1-{n_groups}: {bad[:5]}")
    if not sel:
        raise ValueError("no group given")
    return sorted(sel)


def folder_name(nuclide, mt, group, percent):
    g = "ALL" if group == "all" else f"G{group}"
    return f"{nuclide}_MT{mt}_{g}_{percent:+g}pct"


# ---------------------------------------------------------------------------
# questions
# ---------------------------------------------------------------------------
def _choose_library():
    print(f"\n[?] HDF5 library folder (Enter = {DEFAULT_HDF5_DIR})")
    while True:
        d = Path(_ask("    Path: ", str(DEFAULT_HDF5_DIR))).expanduser()
        if (d / "cross_sections.xml").exists():
            return d
        print(f"    [-] No cross_sections.xml in {d} (run option 6 first, or give another folder).")


def _neutron_nuclides(lib):
    names = set()
    for e in lib.libraries:
        if e["type"] == "neutron":
            names.update(e["materials"])

    def key(s):
        m = re.match(r"([A-Za-z]+)(\d*)(.*)", s)
        return (m.group(1), int(m.group(2) or 0), m.group(3)) if m else (s, 0, "")
    return sorted(names, key=key)


def _choose_nuclide(names):
    print(f"\n[*] Incident-neutron nuclides of the library ({len(names)}):")
    print(textwrap.fill("  ".join(names), width=92, initial_indent="    ", subsequent_indent="    "))
    lower = {n.lower(): n for n in names}
    while True:
        ans = _ask("\n[?] Nuclide to perturb: ")
        if ans.lower() in lower:
            return lower[ans.lower()]
        if ans.startswith("c_"):
            print("    [-] Thermal-scattering tables are perturbed through MT=2 of their nuclide (e.g. H1).")
        elif ans:
            close = [n for n in names if n.lower().startswith(ans.lower()[:2])][:8]
            print(f"    [-] '{ans}' is not in the library." + (f" Similar: {', '.join(close)}" if close else ""))


def _choose_mts(nuc):
    options = P.perturbable_mts(nuc)
    print("-" * 74)
    print(f" Reactions of {nuc.name} that can be perturbed (data used by OpenMC in transport):")
    print("-" * 74)
    for mt, comps in options.items():
        if comps == [mt]:
            acts = " (outgoing energy, renormalised)" if mt == fp.CHI_MT else ""
        else:
            acts = f" -> applied to MT {_compact(comps)}"
        red = " [redundant sum]" if mt in nuc.reactions and nuc.reactions[mt].redundant else ""
        print(f"    MT = {mt:<5} | {_label(mt)}{red}{acts}")
    print("-" * 74)
    allm = [int(m) for m in options]
    main = [m for m in MAIN_MTS if m in options]
    print("[*] Reactions to perturb:")
    print(f"    1 = All the reactions listed above ({len(allm)})"
          + (" - sums such as MT=4 and their components are both included"
             if any(c != [m] and set(c) & set(allm) for m, c in options.items()) else ""))
    print(f"    2 = Main reactions: {', '.join(map(str, main)) if main else 'none available'}")
    print("    3 = Choose the MT numbers")
    default = "2" if main else "3"
    while True:
        c = _ask(f"[?] Enter option [Default: {default}]: ", default)
        if c == "1":
            return allm
        if c == "2" and main:
            return main
        if c == "3":
            break
        print("    [-] Please enter 1, 2 or 3." if c != "2" else "    [-] No main reaction available: choose 1 or 3.")
    while True:
        txt = _ask("[?] MT numbers separated by commas (e.g. 2, 102): ")
        try:
            mts = [int(x) for x in txt.replace(",", " ").split()]
        except ValueError:
            print("    [-] Please enter integers separated by commas.")
            continue
        bad = [m for m in mts if m not in options]
        if not mts:
            print("    [-] Please enter at least one MT number.")
        elif bad:
            print(f"    [-] Cannot be perturbed: {bad}")
        else:
            return list(dict.fromkeys(mts))


def _check_covariance_groups(nuclide, bounds):
    """Warn when the covariance matrices of option 7 use other groups. True = go on."""
    f = COV_CSV_DIR / f"{nuclide}_group_bounds_eV.csv"
    if not f.exists():
        print(f"    [i] No covariance matrices of {nuclide} found (option 7): group check skipped.")
        return True
    try:
        cov = np.array(sorted(float(v) for v in f.read_text().replace(",", " ").split()))
    except ValueError:
        return True
    if len(cov) == len(bounds) and np.allclose(cov, bounds, rtol=1e-4):
        print(f"    [+] Same {len(bounds) - 1} groups as the covariance matrices of {nuclide} (option 7).")
        return True
    print(f"    [!] The covariance matrices of {nuclide} ({f.name}) use {len(cov) - 1} groups "
          f"({cov[0]:.3g} - {cov[-1]:.4g} eV);")
    print(f"        these libraries would use {len(bounds) - 1} groups ({bounds[0]:.3g} - {bounds[-1]:.4g} eV).")
    print("        Sensitivities and covariances must share the same groups for the sandwich rule:")
    print("        choose the same structure here, or run option 7 again with this one.")
    return _yes("    Continue anyway?", default=False)


def _choose_energy_range(nuclide, mts):
    """[(group, e_low, e_high)], group = 'all' (energies filled later) for the whole range."""
    print("\n[*] Energy range of the perturbation:")
    print("    1 = Every group of inputs/groups.i (one library per group)")
    print("    2 = Selected groups (e.g. 1-10, 25)")
    print("    3 = Whole energy range (one library per reaction: integral sensitivity)")
    while True:
        c = _ask("[?] Enter option [Default: 1]: ", "1")
        if c in ("1", "2", "3"):
            break
        print("    [-] Please enter 1, 2 or 3.")
    if c == "3":
        if fp.CHI_MT in mts:
            print(f"    [!] MT={fp.CHI_MT}: a spectrum scaled over its whole range is unchanged after "
                  "renormalisation; it is skipped.")
        return [("all", None, None)]

    print()
    GS.choose_interactively(GROUPS_FILE, allow_njoy=False)
    bounds = np.asarray(P.group_bounds_from_file(GROUPS_FILE), dtype=float)
    ng = len(bounds) - 1
    print(f"    [+] {ng} groups ({bounds[0]:.3g} - {bounds[-1]:.4g} eV); group 1 is the lowest energy.")
    if not _check_covariance_groups(nuclide, bounds):
        raise _Cancel
    groups = list(range(1, ng + 1))
    if c == "2":
        while True:
            try:
                groups = parse_group_selection(_ask(f"[?] Groups (1-{ng}), e.g. 1-10, 25: "), ng)
                break
            except ValueError as e:
                print(f"    [-] {e}")
        print(f"    [+] {len(groups)} groups selected: {_compact(groups)}")
    return [(g, float(bounds[g - 1]), float(bounds[g])) for g in groups]


def _choose_percent(whole):
    d = DEFAULT_PCT_WHOLE if whole else DEFAULT_PCT_GROUPS
    print("\n[*] Perturbation size p in %. The sensitivity is obtained by central differences,")
    print("    S = (k+ - k-) / (2 (p/100) k0): p must be large enough for k+ - k- to stand out of")
    print("    the statistical uncertainty of k. Typical values: 10 % per group, 2 % for the whole range.")
    while True:
        try:
            p = abs(float(_ask(f"[?] p in % [Default: {d:g}]: ", str(d))))
            if p == 0.0:
                raise ValueError
            if p > 50:
                print("    [!] p > 50 %: the response may no longer be linear.")
            break
        except ValueError:
            print("    [-] Please enter a non-zero number.")
    print("[*] Signs:  1 = +p and -p (central differences)   2 = +p only   3 = -p only")
    while True:
        c = _ask("[?] Enter option [Default: 1]: ", "1")
        if c in ("1", "2", "3"):
            return {"1": [p, -p], "2": [p], "3": [-p]}[c]
        print("    [-] Please enter 1, 2 or 3.")


# ---------------------------------------------------------------------------
# manifest
# ---------------------------------------------------------------------------
def update_manifest(pert_dir=PERT_DIR):
    """Rebuild pert_dir/manifest.csv from the perturbation_report.json of every sub-folder."""
    pert_dir = Path(pert_dir)
    rows = []
    for rep_file in sorted(pert_dir.glob("*/perturbation_report.json")):
        try:
            rep = json.loads(rep_file.read_text())
        except (OSError, ValueError):
            continue
        folder = rep_file.parent.name
        group = rep.get("group")
        if group is None:          # folders written by older versions
            m = re.search(r"_G(\d+)_", folder)
            group = int(m.group(1)) if m else ("all" if "_ALL_" in folder else "")
        ver = rep.get("verification") or {}
        thermal = rep.get("thermal", [])
        ok = ver.get("ok", "")
        if ok is True and thermal:
            ok = all(t.get("verification", {}).get("ok", False) for t in thermal)
        mt = rep.get("mt", "")
        rows.append(dict(folder=folder, nuclide=rep.get("nuclide", folder.split("_MT")[0]), mt=mt,
                         reaction=_label(int(mt)) if mt != "" else "", group=group,
                         e_low_eV=f"{rep.get('e_low', 0):.6e}", e_high_eV=f"{rep.get('e_high', 0):.6e}",
                         percent=f"{100 * rep.get('fraction', 0):+g}", verified=ok,
                         thermal=" ".join(t.get("name", "") for t in thermal),
                         warnings=len(rep.get("warnings", []))))
    with open(pert_dir / "manifest.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=MANIFEST_FIELDS)
        w.writeheader()
        w.writerows(rows)
    return len(rows)


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def create_perturbed_library():
    print("\n" + "=" * 60)
    print(" GenNJOY Exact Perturbation Module (Option 8)")
    print("=" * 60)
    print("    Type q at any question to go back to the main menu.")
    try:
        import openmc.data
    except ImportError:
        print("[-] Error: OpenMC is required to read and write the HDF5 libraries.")
        print("    Please activate the environment where OpenMC is installed.")
        return
    try:
        _run(openmc.data)
    except _Cancel:
        print("\n[*] Cancelled, back to the main menu.")


def _run(odata):
    hdf5_dir = _choose_library()
    xml = (hdf5_dir / "cross_sections.xml").resolve()
    lib = odata.DataLibrary.from_xml(str(xml))
    nuclide = _choose_nuclide(_neutron_nuclides(lib))
    entry = next(e for e in lib.libraries if e["type"] == "neutron" and nuclide in e["materials"])
    orig_file = Path(entry["path"])
    if not orig_file.is_absolute():
        orig_file = (xml.parent / orig_file).resolve()

    print(f"\n[*] Reading {orig_file.name} ...")
    original = odata.IncidentNeutron.from_hdf5(str(orig_file))
    mts = _choose_mts(original)
    ranges = _choose_energy_range(nuclide, mts)
    whole = ranges[0][0] == "all"
    if whole:
        mts = [m for m in mts if m != fp.CHI_MT]
        if not mts:
            print("[-] Nothing to perturb.")
            return
        lo = min(float(np.asarray(original.energy[T])[0]) for T in original.energy)
        hi = max(float(np.asarray(original.energy[T])[-1]) for T in original.energy)
        ranges = [("all", lo, hi)]
    percents = _choose_percent(whole)

    couple = True
    if 2 in mts:
        couple = _yes("[?] Also scale the S(alpha,beta) cross sections of this nuclide below their "
                      "upper energy when MT=2 is perturbed?", default=True)

    # ------------------------------------------------------------ plan
    tasks = [(mt, g, lo, hi, pct) for mt in mts for (g, lo, hi) in ranges for pct in percents]
    PERT_DIR.mkdir(parents=True, exist_ok=True)
    size_nuc = orig_file.stat().st_size
    thermal = P.thermal_tables_for(lib, nuclide) if (couple and 2 in mts) else []
    size = 0
    for mt, g, lo, hi, pct in tasks:
        size += size_nuc
        if mt == 2:
            for tentry, emax in thermal:
                tp = Path(tentry["path"])
                tp = tp if tp.is_absolute() else xml.parent / tp
                if lo < emax and tp.exists():
                    size += tp.stat().st_size
    free = shutil.disk_usage(PERT_DIR).free
    existing = [t for t in tasks if (PERT_DIR / folder_name(nuclide, t[0], t[1], t[4])).exists()]

    print("\n" + "-" * 60)
    print(f"[*] {len(tasks)} libraries: {len(mts)} reaction(s) x {len(ranges)} "
          f"{'range' if whole else 'group(s)'} x {len(percents)} sign(s)")
    print(f"    Disk space: at most {_fmt_size(size)} (free: {_fmt_size(free)}); "
          "groups without data are not written.")
    print(f"    Folder: {PERT_DIR}")
    if size > free:
        print("    [!] Not enough free disk space for all the libraries.")
    skip_existing = False
    if existing:
        print(f"    [!] {len(existing)} of these folders already exist:")
        print("        1 = replace them   2 = keep them (skip)   3 = cancel")
        while True:
            c = _ask("    [?] Enter option [Default: 1]: ", "1")
            if c in ("1", "2", "3"):
                break
        if c == "3":
            raise _Cancel
        skip_existing = c == "2"
    if not _yes("[?] Start?", default=size <= free):
        raise _Cancel

    # ------------------------------------------------------------ run
    n_ok = n_fail = n_empty = n_skip = 0
    for k, (mt, g, lo, hi, pct) in enumerate(tasks, 1):
        name = folder_name(nuclide, mt, g, pct)
        out = PERT_DIR / name
        tag = f"[{k}/{len(tasks)}] MT={mt} {'whole range' if g == 'all' else f'G{g}'} {pct:+g}%"
        if out.exists():
            if skip_existing:
                n_skip += 1
                print(f"  [=] {tag}: kept existing {name}/")
                continue
            shutil.rmtree(out, ignore_errors=True)
        try:
            rep = P.write_perturbed_library(xml, out, nuclide, mt, lo, hi, pct / 100.0,
                                            couple_thermal=couple, verify=True, original=original,
                                            relative_paths=True, meta={"group": g, "folder": name})
        except Exception as e:
            print(f"  [-] {tag}: failed ({e})")
            shutil.rmtree(out, ignore_errors=True)
            n_fail += 1
            continue
        if not rep.get("changed", True):
            print(f"  [!] {tag} ({lo:.3e}-{hi:.3e} eV): no data in this range, nothing written")
            shutil.rmtree(out, ignore_errors=True)
            n_empty += 1
            continue
        ok = rep["verification"]["ok"] and all(t["verification"]["ok"] for t in rep["thermal"])
        n_ok += ok
        n_fail += not ok
        extra = f", S(a,b): {', '.join(t['name'] for t in rep['thermal'])}" if rep["thermal"] else ""
        print(f"  [{'+' if ok else '-'}] {tag} ({lo:.3e}-{hi:.3e} eV): "
              f"{'verified' if ok else 'VERIFICATION FAILED'}{extra} -> {name}/")
        for w in rep.get("warnings", []):
            print(f"      [!] {w}")

    n_listed = update_manifest(PERT_DIR)
    print("\n" + "=" * 60)
    print(f"[+] {n_ok} libraries written and verified, {n_empty} empty, {n_skip} kept, {n_fail} failures")
    print(f"    Folder: {PERT_DIR}")
    print(f"    manifest.csv lists the {n_listed} libraries of the folder (nuclide, MT, group, energies, %).")
    print("    Each sub-folder holds the perturbed HDF5 file(s), a cross_sections.xml (paths relative")
    print("    to the folder: move gennjoy/data as a whole) and perturbation_report.json.")
    print("    OpenMC:  materials.cross_sections = '<sub-folder>/cross_sections.xml'")
    print("=" * 60)


if __name__ == "__main__":
    create_perturbed_library()
