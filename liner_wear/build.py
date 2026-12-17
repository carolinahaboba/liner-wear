"""Build a design's reference surface from a folder of retrieved-liner scans.

Exclusion rules (applied automatically, printed):
  - side not in the file name (needed to mirror left liners)
  - outline fit worse than 0.9 mm (cropped / damaged scan)
  - any file name prefix given with --exclude

For a full validation with model selection and a locked test set, see
scripts/validate_cohort.py.
"""
import glob
from pathlib import Path

import numpy as np

from . import core, reference
from .measure import OUTLINE_MAX_MM


def build(folder, design, order=None, model=None, exclude=(), out=None, loo=True, log=print):
    if order is None or model is None:
        try:
            old = reference.load(design)
            order, model = order or old.order, model or old.model
            log(f"using the current {design} reference settings: order {order}, '{model}'")
        except FileNotFoundError:
            order, model = order or 3, model or "fixed"
    files = sorted(glob.glob(str(Path(folder) / "*.redx")))
    files = [f for f in files if not Path(f).name.startswith(tuple(exclude))]
    log(f"{len(files)} scans in {folder}")
    grids = []
    for f in files:
        grids.append(core.grid_scan(f)); log(f"  gridded {grids[-1]['name']}")
    poses, ref, costs, s_ref, _ = core.align_outlines(grids, log=log)
    elig = []
    for g in grids:
        k = g["name"]
        if g["side"] is None:
            log(f"  EXCLUDED {k}: side not in file name")
        elif costs[k] > OUTLINE_MAX_MM:
            log(f"  EXCLUDED {k}: outline fit {costs[k]:.2f} mm")
        else:
            elig.append(k)
    data = core.clip_to_outline(core.prepare(grids, poses), ref)
    rim = {k: ref.dist_at(data[k]["q"]) < core.RIM_MM for k in data}
    F = core.Fitter(data, order, model, rim)
    T, info = F.fit(elig)
    gains = [info["gains"][k] for k in elig]
    log(f"template from {len(elig)} liners; depth factors {min(gains):.2f}-{max(gains):.2f}")
    val = {}
    if loo:
        sig = []
        for k in elig:
            Ti, _ = F.fit([j for j in elig if j != k])
            sig.append(F.place(Ti.coef, k)[3] * 1e3)
            log(f"  LOO {k}: reference error {sig[-1]:.1f} um")
        val = dict(method="leave-one-out over the build liners", loo_median_um=round(float(np.median(sig)), 1),
                   loo_p90_um=round(float(np.percentile(sig, 90)), 1),
                   summary=f"median {np.median(sig):.0f} um (LOO), 90th pct {np.percentile(sig, 90):.0f} um")
        log("LOO reference error: " + val["summary"])
    out = out or reference.REF_DIR / f"{design}.json"
    cohort = dict(n_liners=len(elig), depth_factor_range=[round(float(min(gains)), 3), round(float(max(gains)), 3)])
    reference.save(out, design, T, ref, s_ref, cohort, val)
    log(f"saved {out}")
    return out
