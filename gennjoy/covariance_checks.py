"""
Checks of the multigroup covariance matrices written by ERRORR (MF31, MF33, MF35).

For every ERRORR tape of a nuclide, the checks are:
  symmetry          max |C - C^T| / max |C| of each diagonal block (MT = MT1)
  variances         number of negative diagonal elements
  definiteness      eigenvalues of the symmetric part of each diagonal block, and of the
                    joint matrix of all the reactions of the tape (cross-reaction blocks
                    included); a covariance matrix must be positive semi-definite
  correlations      number of correlation coefficients |rho| > 1 (Cauchy-Schwarz), in the
                    diagonal and cross-reaction blocks
  MF35 sum to zero  the prompt fission spectrum chi is normalised, so every row of the
                    absolute covariance chi_i chi_j C_ij sums to zero; the group spectrum
                    chi_g is read from MF5 of the same tape

The matrices are relative covariances (irelco = 1). The checks do not modify the data;
they report, so that the user decides how to treat a defective block.

    python -m gennjoy.covariance_checks <covariance directory>   # all tapes of a run
"""
import csv
import sys
from pathlib import Path

import numpy as np

try:
    from gennjoy import errorr_reader
except ImportError:  # run from the package directory
    import errorr_reader

RHO_TOL = 1e-6        # |rho| > 1 + RHO_TOL is reported
CHI_SMALL = 1e-4      # MF35: groups with chi_g <= CHI_SMALL are reported separately
PSD_TOL = 1e-5        # eigenvalues above -PSD_TOL x largest: round-off of the 7-digit ERRORR output

FIELDS = ["file", "mf", "mt", "mt1", "groups", "max_rel_std_dev", "asymmetry",
          "negative_variances", "min_eigenvalue", "max_eigenvalue", "min_over_max",
          "elements_abs_rho_gt_1", "elements_abs_rho_gt_1_chi_gt_small",
          "max_abs_row_sum_over_max_diag", "chi_in_small_groups", "status"]


def read_group_spectrum(path, mt=18):
    """Group-averaged spectrum (MF5/MT) written by ERRORR on an MF35 tape, or None."""
    lines = open(path, errors="ignore").read().splitlines()
    for i, line in enumerate(lines):
        if errorr_reader._ctrl(line) == (5, mt):
            f = errorr_reader._fields(line)
            nw = int(errorr_reader._f(f[4]))
            vals, j = [], i + 1
            while len(vals) < nw and j < len(lines):
                vals += [errorr_reader._f(x) for x in errorr_reader._fields(lines[j])]
                j += 1
            return np.array(vals[:nw])
    return None


def _rho_count(block, da, db, mask_a=None, mask_b=None, upper=False):
    sa, sb = np.sqrt(np.clip(da, 0, None)), np.sqrt(np.clip(db, 0, None))
    den = np.outer(sa, sb)
    ok = den > 0
    rho = np.zeros_like(block)
    rho[ok] = block[ok] / den[ok]
    bad = (np.abs(rho) > 1 + RHO_TOL) & ok
    if upper:
        bad = np.triu(bad, 1)
    n = int(bad.sum())
    if mask_a is not None:
        m = bad & np.outer(mask_a, mask_b)
        return n, int(m.sum())
    return n, None


def _eig(m):
    ev = np.linalg.eigvalsh(0.5 * (m + m.T))
    return float(ev.min()), float(ev.max())


def check_tape(path):
    """Return a list of dict rows (one per block, plus one 'joint' row per tape)."""
    path = Path(path)
    _, mats = errorr_reader.read_errorr(str(path))
    rows = []
    if not mats:
        return rows
    chi = read_group_spectrum(path) if any(k[0] == 35 for k in mats) else None
    diag = {k[1]: m for k, m in mats.items() if k[1] == k[2]}
    for (mf, mt, mt1), m in sorted(mats.items()):
        ng = m.shape[0]
        r = dict.fromkeys(FIELDS, "")
        r.update(file=path.name, mf=31 if mt in (452, 455, 456) else mf, mt=mt, mt1=mt1, groups=ng)
        scale = np.abs(m).max()
        if mt == mt1:
            d = np.diag(m)
            r["max_rel_std_dev"] = f"{np.sqrt(np.clip(d, 0, None)).max():.4g}"
            r["asymmetry"] = f"{(np.abs(m - m.T).max() / scale) if scale else 0.0:.2e}"
            r["negative_variances"] = int((d < 0).sum())
            if scale:
                lo, hi = _eig(m)
                r.update(min_eigenvalue=f"{lo:.4e}", max_eigenvalue=f"{hi:.4e}",
                         min_over_max=f"{lo / hi:.2e}" if hi > 0 else "")
            if mf == 35 and chi is not None and len(chi) == ng:
                big = chi > CHI_SMALL
                n, nbig = _rho_count(m, d, d, big, big, upper=True)
                a = m * np.outer(chi, chi)                      # absolute covariance
                r["elements_abs_rho_gt_1"] = n
                r["elements_abs_rho_gt_1_chi_gt_small"] = nbig
                r["max_abs_row_sum_over_max_diag"] = f"{np.abs(a.sum(axis=1)).max() / np.diag(a).max():.2e}"
                r["chi_in_small_groups"] = f"{chi[~big].sum():.2e}"
                lo, hi = _eig(a)                                # definiteness on the absolute scale
                r.update(min_eigenvalue=f"{lo:.4e}", max_eigenvalue=f"{hi:.4e}",
                         min_over_max=f"{lo / hi:.2e}" if hi > 0 else "")
            else:
                r["elements_abs_rho_gt_1"] = _rho_count(m, d, d, upper=True)[0]
        elif mt in diag and mt1 in diag:
            r["elements_abs_rho_gt_1"] = _rho_count(m, np.diag(diag[mt]), np.diag(diag[mt1]))[0]
        r["status"] = _status(r)
        rows.append(r)
    # joint matrix of the reactions of the tape (MF33 or MF31)
    mts = sorted(diag)
    if len(mts) > 1:
        ng = diag[mts[0]].shape[0]
        big = np.zeros((ng * len(mts), ng * len(mts)))
        for i, a in enumerate(mts):
            for j, b in enumerate(mts):
                blk = mats.get((mats_mf(mats, a), a, b))
                if blk is None:
                    t = mats.get((mats_mf(mats, b), b, a))
                    blk = t.T if t is not None else None
                if blk is not None:
                    big[i * ng:(i + 1) * ng, j * ng:(j + 1) * ng] = blk
        lo, hi = _eig(big)
        r = dict.fromkeys(FIELDS, "")
        r.update(file=path.name, mf=rows[0]["mf"], mt="joint", mt1="+".join(map(str, mts)),
                 groups=ng * len(mts), min_eigenvalue=f"{lo:.4e}", max_eigenvalue=f"{hi:.4e}",
                 min_over_max=f"{lo / hi:.2e}" if hi > 0 else "")
        r["status"] = _status(r)
        rows.append(r)
    return rows


def mats_mf(mats, mt):
    for (mf, a, _b) in mats:
        if a == mt:
            return mf
    return None


def _status(r):
    """'ok', or a short list of the failed checks (eigenvalue tolerance PSD_TOL of the largest)."""
    issues = []
    if r["asymmetry"] not in ("", None) and float(r["asymmetry"]) > 1e-6:
        issues.append("asymmetric")
    if r["negative_variances"] not in ("", None) and int(r["negative_variances"]) > 0:
        issues.append("negative variance")
    if r["min_over_max"] not in ("", None) and float(r["min_over_max"]) < -PSD_TOL:
        issues.append("not PSD")
    if r["elements_abs_rho_gt_1"] not in ("", None) and int(r["elements_abs_rho_gt_1"]) > 0:
        issues.append("|rho|>1")
    if r["max_abs_row_sum_over_max_diag"] not in ("", None) and float(r["max_abs_row_sum_over_max_diag"]) > 1e-3:
        issues.append("MF35 rows do not sum to zero")
    return "ok" if not issues else "; ".join(issues)


def write_rows(rows, out_csv):
    with open(out_csv, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)


def check_directory(cov_dir, out_csv=None):
    """Check every ERRORR tape (*.coverx, *_mf31.errorr, *_mf35.errorr) of a covariance run."""
    cov_dir = Path(cov_dir)
    tapes = sorted(list(cov_dir.glob("*.coverx")) + list(cov_dir.glob("*_mf31.errorr"))
                   + list(cov_dir.glob("*_mf35.errorr")))
    rows = []
    for t in tapes:
        rows += check_tape(t)
    out_csv = Path(out_csv) if out_csv else cov_dir / "covariance_checks.csv"
    write_rows(rows, out_csv)
    return rows, out_csv


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print(__doc__)
        return 1
    rows, out = check_directory(argv[0], argv[1] if len(argv) > 1 else None)
    bad = [r for r in rows if r["status"] != "ok"]
    print(f"{len(rows)} blocks checked, {len(bad)} with remarks -> {out}")
    for r in bad:
        print(f"  {r['file']:22s} MF{r['mf']} MT{r['mt']}/{r['mt1']}: {r['status']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
