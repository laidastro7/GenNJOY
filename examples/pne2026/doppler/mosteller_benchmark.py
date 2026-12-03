#!/usr/bin/env python3
"""
Doppler-defect benchmark of Mosteller, UO2 3.1 wt% pin cell, with the exact benchmark
specification (atom densities and dimensions of the mit-crpg/benchmarks model
doppler-defect/make_inputs.py, commit ba41bee):

    HZP: fuel, cladding and borated water (1400 ppm) at 600 K
    HFP: fuel at 900 K, cladding and water at 600 K

    Doppler coefficient  DC = (k_HFP - k_HZP) / (k_HFP * k_HZP) / 300 K

Reference values (MCNP5, Mosteller, LA-UR-07-0922, 2007), 3.1 wt%:
    ENDF/B-VII.0: k_HZP = 1.17741(29), k_HFP = 1.16794(28), DC = -2.30(10) pcm/K

Usage (from examples/pne2026/doppler):
    python3 mosteller_benchmark.py              # start, or resume after an interruption
    python3 mosteller_benchmark.py --status     # progress, elapsed time and estimated remaining time
    python3 mosteller_benchmark.py --threads 10 # number of OpenMP threads (default: all cores)
    python3 mosteller_benchmark.py --xs PATH    # cross_sections.xml (default: library_benchmark/)

Stopping and resuming: press Ctrl+C (or close the terminal, or shut down the computer).
OpenMC writes a statepoint (with its fission source) every 25 batches; running the script
again resumes each case from its last complete statepoint, with the same random-number
stream, so the final result is identical to that of an uninterrupted run. At most the
batches since the last statepoint are lost. A case that is finished is never run again.

Outputs (folder benchmark_runs/):
    <case>/            OpenMC inputs, the last statepoints, run.log
    <case>/sessions.json   start, end, batches and threads of every session (run time)
    benchmark_results.csv  k_eff of each case and the Doppler coefficient, with their uncertainties
    benchmark_results.json the same with the run metadata (versions, library, hardware, run time)
"""
import argparse
import csv
import datetime as dt
import glob
import json
import os
import platform
import re
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

# statepoints are read while OpenMC writes new ones: no HDF5 file locks in this process
os.environ.setdefault("HDF5_USE_FILE_LOCKING", "FALSE")

HERE = Path(__file__).resolve().parent
OUT = HERE / "benchmark_runs"

# ------------------------------------------------------------------ run parameters
PARTICLES = 100_000
INACTIVE = 50
BATCHES = 2050                     # 2000 active batches
STATEPOINT_EVERY = 25
KEEP_STATEPOINTS = 2               # the last complete ones are kept
DT_FUEL = 300.0

# ------------------------------------------------------------------ benchmark specification
# mit-crpg/benchmarks, doppler-defect/make_inputs.py (UO2, 3.1 wt%)
FUEL_OR = {600: 0.39398, 900: 0.39433}
CLAD_IR = 0.40226
CLAD_OR = 0.45972
PITCH = 1.26678
ZR_DENSITY = 0.0421838            # atom/b-cm, natural zirconium
WATER = [("H1", 4.42326e-2), ("B10", 1.02133e-5), ("B11", 4.11098e-5), ("O16", 2.21163e-2)]
FUEL = {600: [("O16", 4.61297e-2), ("U234", 5.81576e-6), ("U235", 7.23867e-4), ("U238", 2.23352e-2)],
        900: [("O16", 4.60093e-2), ("U234", 5.80057e-6), ("U235", 7.21977e-4), ("U238", 2.22768e-2)]}
CASES = {"HZP_600K": dict(t_fuel=600, seed=1),
         "HFP_900K": dict(t_fuel=900, seed=2)}   # independent random-number streams

REFERENCE = {  # Mosteller (2007), MCNP5, 3.1 wt% UO2
    "ENDF/B-V":     dict(k_hzp=(1.17563, 0.00028), k_hfp=(1.16636, 0.00027), dc=(-2.25, 0.09)),
    "ENDF/B-VI":    dict(k_hzp=(1.17485, 0.00029), k_hfp=(1.16542, 0.00027), dc=(-2.30, 0.10)),
    "ENDF/B-VII.0": dict(k_hzp=(1.17741, 0.00029), k_hfp=(1.16794, 0.00028), dc=(-2.30, 0.10)),
}


def now():
    return dt.datetime.now().astimezone()


def fmt_h(seconds):
    seconds = int(round(seconds))
    return f"{seconds // 3600:d} h {seconds % 3600 // 60:02d} min"


# ------------------------------------------------------------------ model
def build_model(t_fuel, seed, xs):
    import openmc
    water = openmc.Material(name="borated water", temperature=600.0)
    for nuc, n in WATER:
        water.add_nuclide(nuc, n)
    water.set_density("sum")
    water.add_s_alpha_beta("c_H_in_H2O")

    zirc = openmc.Material(name="zirconium", temperature=600.0)
    zirc.add_element("Zr", 1.0)
    zirc.set_density("atom/b-cm", ZR_DENSITY)

    fuel = openmc.Material(name=f"UO2 3.1 wt% at {t_fuel} K", temperature=float(t_fuel))
    for nuc, n in FUEL[t_fuel]:
        fuel.add_nuclide(nuc, n)
    fuel.set_density("sum")

    mats = openmc.Materials([fuel, zirc, water])
    mats.cross_sections = str(xs)

    r_fuel = openmc.ZCylinder(r=FUEL_OR[t_fuel])
    r_ci = openmc.ZCylinder(r=CLAD_IR)
    r_co = openmc.ZCylinder(r=CLAD_OR)
    h = PITCH / 2
    box = (+openmc.XPlane(-h, boundary_type="reflective") & -openmc.XPlane(h, boundary_type="reflective") &
           +openmc.YPlane(-h, boundary_type="reflective") & -openmc.YPlane(h, boundary_type="reflective") &
           +openmc.ZPlane(-10.0, boundary_type="reflective") & -openmc.ZPlane(10.0, boundary_type="reflective"))
    cells = [openmc.Cell(name="fuel", fill=fuel, region=-r_fuel & box),
             openmc.Cell(name="gap", region=+r_fuel & -r_ci & box),
             openmc.Cell(name="cladding", fill=zirc, region=+r_ci & -r_co & box),
             openmc.Cell(name="water", fill=water, region=+r_co & box)]
    geom = openmc.Geometry(cells)

    s = openmc.Settings()
    s.particles, s.inactive, s.batches = PARTICLES, INACTIVE, BATCHES
    s.seed = seed
    s.temperature = {"method": "nearest", "tolerance": 1.0}   # data at exactly 600/900 K
    space = openmc.stats.Box([-h, -h, -10.0], [h, h, 10.0])
    try:
        s.source = openmc.IndependentSource(space=space, constraints={"fissionable": True})
    except TypeError:                                           # older OpenMC
        s.source = openmc.IndependentSource(space=openmc.stats.Box([-h, -h, -10.0], [h, h, 10.0],
                                                                    only_fissionable=True))
    s.statepoint = {"batches": list(range(STATEPOINT_EVERY, BATCHES + 1, STATEPOINT_EVERY))
                    + ([BATCHES] if BATCHES % STATEPOINT_EVERY else [])}
    s.sourcepoint = {"separate": False, "write": True}
    return openmc.Model(geometry=geom, materials=mats, settings=s)


def check_library(xs):
    """All nuclides present, fuel nuclides at 600 and 900 K, others at 600 K."""
    import h5py
    import openmc.data
    lib = openmc.data.DataLibrary.from_xml(xs)
    need = {"U234": (600, 900), "U235": (600, 900), "U238": (600, 900), "O16": (600, 900),
            "H1": (600,), "B10": (600,), "B11": (600,),
            "Zr90": (600,), "Zr91": (600,), "Zr92": (600,), "Zr94": (600,), "Zr96": (600,),
            "c_H_in_H2O": (600,)}
    problems = []
    for name, temps in need.items():
        entry = lib.get_by_material(name, data_type="thermal" if name.startswith("c_") else "neutron")
        if entry is None:
            problems.append(f"{name}: missing in {xs}")
            continue
        with h5py.File(entry["path"], "r") as f:
            g = f[name]
            have = set()
            for key in (list(g["kTs"].keys()) if "kTs" in g else []):
                have.add(int(round(float(key.rstrip("K")))))
        for t in temps:
            if not any(abs(t - x) <= 1 for x in have):
                problems.append(f"{name}: no data at {t} K (has {sorted(have)})")
    return problems


# ------------------------------------------------------------------ statepoints
def statepoints(d):
    out = []
    for p in glob.glob(str(d / "statepoint.*.h5")):
        m = re.search(r"statepoint\.(\d+)\.h5$", p)
        if m:
            out.append((int(m.group(1)), Path(p)))
    return sorted(out)


def complete(path):
    """True if the statepoint can be read and holds the fission source (needed to restart)."""
    try:
        import h5py
        with h5py.File(path, "r") as f:
            return "source_bank" in f and int(f["current_batch"][()]) > 0
    except Exception:
        return False


def last_complete(d):
    for b, p in reversed(statepoints(d)):
        if complete(p):
            return b, p
    return 0, None


def prune(d):
    """Keep the last KEEP_STATEPOINTS complete statepoints (and the final one)."""
    sps = statepoints(d)
    good = [(b, p) for b, p in sps if complete(p)]
    keep = {p for _, p in good[-KEEP_STATEPOINTS:]}
    for b, p in sps:
        if p not in keep and b != BATCHES and b < (good[-1][0] if good else 0):
            try:
                p.unlink()
            except OSError:
                pass


# ------------------------------------------------------------------ sessions (run time)
def load_sessions(d):
    f = d / "sessions.json"
    return json.loads(f.read_text()) if f.exists() else []


def save_sessions(d, sessions):
    tmp = d / "sessions.json.tmp"
    tmp.write_text(json.dumps(sessions, indent=1))
    tmp.replace(d / "sessions.json")


def summary_time(sessions):
    wall = sum(s.get("seconds", 0.0) for s in sessions)
    core = sum(s.get("seconds", 0.0) * s.get("threads", 1) for s in sessions)
    done = sum(max(0, s.get("batch_end", 0) - s.get("batch_start", 0)) for s in sessions)
    return wall, core / 3600.0, done


# ------------------------------------------------------------------ one case
def run_case(name, spec, xs, threads):
    d = OUT / name
    d.mkdir(parents=True, exist_ok=True)
    res = d / "result.json"
    if res.exists():
        print(f"[{name}] already finished: {json.loads(res.read_text())['k']:.5f}")
        return

    model = build_model(spec["t_fuel"], spec["seed"], xs)
    model.export_to_xml(directory=str(d))
    b0, sp = last_complete(d)
    if b0 >= BATCHES:
        finish_case(name, d)
        return
    cmd = ["openmc", "-s", str(threads)]
    if sp is not None:
        cmd += ["-r", sp.name]
        print(f"[{name}] resuming from batch {b0} ({sp.name})")
    else:
        print(f"[{name}] starting ({BATCHES} batches of {PARTICLES} neutrons, {INACTIVE} inactive)")

    sessions = load_sessions(d)
    sess = dict(start=now().isoformat(timespec="seconds"), batch_start=b0, threads=threads,
                seconds=0.0, batch_end=b0, status="running")
    sessions.append(sess)
    save_sessions(d, sessions)
    wall_before, _, done_before = summary_time(sessions[:-1])

    t0 = time.time()
    stop = threading.Event()

    def housekeeping():          # prune old statepoints and save the session time every 30 s
        while not stop.wait(30):
            prune(d)
            sess["seconds"] = time.time() - t0
            sess["batch_end"] = last_complete(d)[0]
            save_sessions(d, sessions)

    th = threading.Thread(target=housekeeping, daemon=True)
    th.start()
    env = dict(os.environ, OPENMC_CROSS_SECTIONS=str(xs))
    log = open(d / "run.log", "a")
    log.write(f"\n===== session {len(sessions)} {sess['start']} {' '.join(cmd)}\n")
    batch_re = re.compile(r"^\s*(\d+)/\d+\s")
    proc = subprocess.Popen(cmd, cwd=d, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, bufsize=1)
    stop_req = []
    interrupted = False

    def on_signal(signum, frame):          # Ctrl+C, closing the terminal, shutdown
        if not stop_req:
            print(f"\n[{name}] stopping OpenMC (the last statepoint is kept) ...", flush=True)
        stop_req.append(signum)
        try:
            proc.send_signal(signal.SIGINT)
        except Exception:
            pass

    old_handlers = {sig: signal.signal(sig, on_signal)
                    for sig in (signal.SIGINT, signal.SIGTERM, getattr(signal, "SIGHUP", signal.SIGTERM))}
    try:
        for line in proc.stdout:
            log.write(line)
            m = batch_re.match(line)
            if m:
                b = int(m.group(1))
                if b % 50 == 0 or b == BATCHES:
                    el = time.time() - t0
                    rate = (b - b0) / el if el > 0 else 0
                    eta = (BATCHES - b) / rate if rate > 0 else float("nan")
                    kb = line.split()[1] if len(line.split()) > 1 else ""
                    print(f"[{name}] batch {b}/{BATCHES}  k(batch) {kb}  this session {fmt_h(el)}"
                          f"  remaining for this case ~{fmt_h(eta)}", flush=True)
            elif "ERROR" in line or "Error" in line:
                print(line.rstrip(), flush=True)
        try:
            proc.wait(timeout=120)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        interrupted = bool(stop_req)
    finally:
        for sig, h in old_handlers.items():
            signal.signal(sig, h)
        stop.set()
        log.close()
        sess["seconds"] = time.time() - t0
        sess["batch_end"] = last_complete(d)[0]
        sess["end"] = now().isoformat(timespec="seconds")
        sess["status"] = "interrupted" if interrupted else ("finished" if proc.returncode == 0 else
                                                            f"exit code {proc.returncode}")
        save_sessions(d, sessions)
        prune(d)
        wall, core, done = summary_time(sessions)
        print(f"[{name}] session {sess['status']}: batches {sess['batch_start']} -> {sess['batch_end']}, "
              f"{fmt_h(sess['seconds'])}; total for this case {fmt_h(wall)} ({core:.1f} core-hours)")
    if interrupted:
        print("Run the same command again to resume.")
        sys.exit(130)
    if proc.returncode != 0:
        print(f"[{name}] OpenMC failed (see {d / 'run.log'})")
        sys.exit(1)
    finish_case(name, d)


def finish_case(name, d):
    import openmc
    b, sp = last_complete(d)
    with openmc.StatePoint(str(sp)) as s:
        k = getattr(s, "keff", None) or s.k_combined
        n_active = s.current_batch - s.n_inactive
        n_part = s.n_particles
    wall, core, _ = summary_time(load_sessions(d))
    r = dict(case=name, t_fuel=CASES[name]["t_fuel"], seed=CASES[name]["seed"], k=float(k.nominal_value),
             sigma=float(k.std_dev), particles=int(n_part), active_batches=int(n_active),
             wall_seconds=wall, core_hours=core, statepoint=sp.name)
    (d / "result.json").write_text(json.dumps(r, indent=1))
    print(f"[{name}] k = {r['k']:.5f} +/- {r['sigma']:.5f}  ({fmt_h(wall)}, {core:.1f} core-hours)")


# ------------------------------------------------------------------ results
def write_results(xs, threads):
    import openmc
    r = {n: json.loads((OUT / n / "result.json").read_text()) for n in CASES}
    kz, sz = r["HZP_600K"]["k"], r["HZP_600K"]["sigma"]
    kf, sf = r["HFP_900K"]["k"], r["HFP_900K"]["sigma"]
    defect = (kf - kz) / (kf * kz)
    sd = ((sf / kf ** 2) ** 2 + (sz / kz ** 2) ** 2) ** 0.5
    dc, sdc = defect / DT_FUEL * 1e5, sd / DT_FUEL * 1e5
    with open(OUT / "benchmark_results.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["quantity", "value", "sigma", "unit"])
        w.writerow(["k_HZP (fuel 600 K)", f"{kz:.6f}", f"{sz:.6f}", ""])
        w.writerow(["k_HFP (fuel 900 K)", f"{kf:.6f}", f"{sf:.6f}", ""])
        w.writerow(["Doppler defect", f"{defect * 1e5:.2f}", f"{sd * 1e5:.2f}", "pcm"])
        w.writerow(["Doppler coefficient", f"{dc:.4f}", f"{sdc:.4f}", "pcm/K"])
        for lib, v in REFERENCE.items():
            z = (dc - v["dc"][0]) / (sdc ** 2 + v["dc"][1] ** 2) ** 0.5
            w.writerow([f"difference to MCNP5 {lib} ({v['dc'][0]} +/- {v['dc'][1]})",
                        f"{dc - v['dc'][0]:.4f}", f"{(sdc ** 2 + v['dc'][1] ** 2) ** 0.5:.4f}",
                        f"pcm/K (z = {z:.2f})"])
    cpu = ""
    try:
        cpu = next(l.split(":", 1)[1].strip() for l in open("/proc/cpuinfo") if l.startswith("model name"))
    except Exception:
        pass
    wall = sum(r[n]["wall_seconds"] for n in CASES)
    core = sum(r[n]["core_hours"] for n in CASES)
    meta = dict(cases=r, doppler_defect_pcm=[defect * 1e5, sd * 1e5], doppler_coefficient_pcm_per_K=[dc, sdc],
                reference_mcnp5_mosteller_2007=REFERENCE, openmc_version=openmc.__version__,
                cross_sections=str(xs), python=platform.python_version(), cpu=cpu, threads_last=threads,
                total_wall_time=fmt_h(wall), total_core_hours=round(core, 2),
                written=now().isoformat(timespec="seconds"))
    (OUT / "benchmark_results.json").write_text(json.dumps(meta, indent=1))
    print("\n================ Doppler-defect benchmark, UO2 3.1 wt% ================")
    print(f"  k_HZP = {kz:.5f} +/- {sz:.5f}")
    print(f"  k_HFP = {kf:.5f} +/- {sf:.5f}")
    print(f"  Doppler coefficient = {dc:.3f} +/- {sdc:.3f} pcm/K")
    for lib, v in REFERENCE.items():
        print(f"     MCNP5 {lib:13s}: {v['dc'][0]:.2f} +/- {v['dc'][1]:.2f} pcm/K")
    print(f"  total run time {fmt_h(wall)} ({core:.1f} core-hours)")
    print(f"  results: {OUT / 'benchmark_results.csv'}")


def status():
    print(f"Doppler-defect benchmark, {BATCHES} batches per case ({BATCHES - INACTIVE} active)")
    tot_wall = tot_rem = 0.0
    for name in CASES:
        d = OUT / name
        if (d / "result.json").exists():
            r = json.loads((d / "result.json").read_text())
            print(f"  {name}: finished, k = {r['k']:.5f} +/- {r['sigma']:.5f}, {fmt_h(r['wall_seconds'])}")
            tot_wall += r["wall_seconds"]
            continue
        b, _ = last_complete(d) if d.exists() else (0, None)
        wall, core, done = summary_time(load_sessions(d)) if d.exists() else (0, 0, 0)
        rate = done / wall if wall > 0 and done > 0 else None
        rem = (BATCHES - b) / rate if rate else None
        tot_wall += wall
        tot_rem += rem or 0
        print(f"  {name}: {b}/{BATCHES} batches saved, run time so far {fmt_h(wall)}"
              + (f", remaining ~{fmt_h(rem)}" if rem else ", remaining: unknown until it has run a while"))
    print(f"  total run time so far {fmt_h(tot_wall)}" + (f", remaining ~{fmt_h(tot_rem)}" if tot_rem else ""))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--xs", default=os.environ.get("BENCHMARK_XS", str(HERE / "library_benchmark" / "cross_sections.xml")))
    ap.add_argument("--threads", type=int, default=os.cpu_count())
    ap.add_argument("--status", action="store_true")
    a = ap.parse_args()
    if a.status:
        status()
        return
    xs = Path(a.xs).resolve()
    if not xs.exists():
        sys.exit(f"cross_sections.xml not found: {xs}\nRun 'bash prepare_benchmark.sh' first, or give --xs.")
    probs = check_library(xs)
    if probs:
        sys.exit("Library check failed:\n  " + "\n  ".join(probs))
    print(f"library: {xs} (checked)\nthreads: {a.threads}\n")
    for name, spec in CASES.items():
        run_case(name, spec, xs, a.threads)
    write_results(xs, a.threads)


if __name__ == "__main__":
    main()
