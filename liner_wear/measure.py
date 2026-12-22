"""Measure wear of one liner against its design's reference surface.

Steps (the same as in the cohort validation, with the template frozen):
  1. grid the scan in a scanner-facing frame (0.25 mm cells)
  2. align the scan outline to the design's mean outline (rotation, shift,
     scale; left liners mirrored)
  3. place the reference on the liner: depth factor from the outer 5 mm band,
     then tilt + offset by an upper-envelope robust fit (worn areas rejected)
  4. depth = reference - scan; volume = depth summed over cells deeper than
     3 x reference error, leaving out a 1 mm band at the scan edge
"""
import csv
import json
from pathlib import Path

import numpy as np

from . import core, redx

OUTLINE_MAX_MM = 0.9  # outline fit worse than this: cropped / damaged / wrong design


def outline_fit(g, ref, side=None):
    """Best outline fit (mm) of a gridded scan to a reference's outline, for design detection."""
    ref.apply_settings()
    s0 = ref.s_ref / core.centroid_scale(g)[1]
    mirs = (1.0, -1.0) if side is None else ((1.0,) if side.upper() == "R" else (-1.0,))
    return min(core.register_outline(g, ref.outline, s0, m)[0] for m in mirs)


def measure(path, ref, side=None, scan=None, name=None, frame=None, cut_polys=None):
    ref.apply_settings()
    scan = redx.read_redx(path) if scan is None else scan
    g = core.grid_scan(path, scan, frame)
    if name:
        g["name"] = name
    name = g["name"]
    side = (side or g["side"] or "").upper() or None
    flags = []

    # 2. outline
    s0 = ref.s_ref / core.centroid_scale(g)[1]
    opts = {m: core.register_outline(g, ref.outline, s0, m, cut_polys) for m in (1.0, -1.0)}
    if side is None:
        mir = min(opts, key=lambda m: opts[m][0])
        flags.append(f"side unknown: outline fits better as {'R' if mir > 0 else 'L'} "
                     f"({opts[mir][0]:.2f} vs {opts[-mir][0]:.2f} mm); give --side if known")
    else:
        mir = 1.0 if side == "R" else -1.0
        if opts[-mir][0] < 0.6 * opts[mir][0]:
            flags.append(f"side label {side} disagrees with the outline "
                         f"({opts[mir][0]:.2f} mm as labelled vs {opts[-mir][0]:.2f} mm mirrored)")
    cost, pose = opts[mir]
    if cost > OUTLINE_MAX_MM:
        flags.append(f"outline fit {cost:.2f} mm (> {OUTLINE_MAX_MM}): cropped, damaged or not this design")

    # 3. place the frozen reference
    data = core.clip_to_outline(core.prepare([g], {name: pose}), ref.outline)
    d = data[name]
    rim = {name: ref.outline.dist_at(d["q"]) < core.RIM_MM}
    F = core.Fitter(data, ref.order, ref.model, rim)
    coef = ref.template.coef
    gain, plane, w, sig = F.place(coef, name)
    href = gain * (F.B[name] @ coef) + d["A"] @ plane
    r = d["h"] - href

    # 4. wear
    keep = d["edge_dist"] > core.EDGE_MM
    thr = 3 * sig
    vol, area = core.grid_volume(r, thr, keep)
    maxd = float(-r[keep].min())
    if sig >= 0.99 * core.SIG_MAX:
        flags.append(f"reference error at its cap ({core.SIG_MAX*1e3:.0f} um): the reference does not fit this liner well")
    lo, hi = ref.gain_range
    if not (lo - 0.1 <= gain <= hi + 0.1):
        flags.append(f"depth factor {gain:.2f} outside the cohort range {lo:.2f}-{hi:.2f}")
    if w.mean() < 0.2:
        flags.append(f"only {w.mean()*100:.0f}% of the surface found unworn")

    # per-vertex depth on the original mesh (for 3D viewing)
    c, ex, ey, n = g["frame"]
    X = (scan["points"] - c) @ np.c_[ex, ey, n]
    q = core.to_template(X[:, :2], pose)
    h_ref_v = gain * (core.design_matrix(ref.model, ref.order, q, pose[4]) @ coef) + np.c_[np.ones(len(X)), X[:, :2]] @ plane
    depth_v = h_ref_v - X[:, 2]
    depth_v[~redx.good_vertex_mask(scan)] = np.nan

    # reference surface over the liner's own outline, in scanner coordinates
    gy, gx = np.meshgrid(g["gy"], g["gx"], indexing="ij")
    xy = np.c_[gx.ravel(), gy.ravel()]
    qg = core.to_template(xy, pose)
    hg = gain * (core.design_matrix(ref.model, ref.order, qg, pose[4]) @ coef) + np.c_[np.ones(len(xy)), xy] @ plane
    ref_pts = c + xy[:, :1] * ex + xy[:, 1:] * ey + hg[:, None] * n

    return dict(
        name=name, design=ref.design, side="R" if mir > 0 else "L", flags=flags,
        volume_mm3=vol, worn_area_mm2=area, max_depth_um=maxd * 1e3, threshold_um=thr * 1e3,
        ref_error_um=sig * 1e3, depth_factor=float(gain), unworn_fraction=float(w.mean()),
        outline_fit_mm=float(cost), scale=float(pose[4]),
        # arrays for figures / 3D
        _grid=dict(q=d["q"], depth=-r, edge=~keep, unworn=w), _outline=ref.outline,
        _mesh=dict(points=scan["points"], faces=scan["faces"], depth=depth_v),
        _refsurf=dict(points=ref_pts, shape=gx.shape, inside=g["mask"].ravel()),
        _scan=scan, _gridscan=g, _frame=g["frame"], _heights=dict(height_mm=X[:, 2], ref_height_mm=h_ref_v),
        _pose=pose,
    )


SUMMARY_KEYS = ("name", "design", "side", "volume_mm3", "worn_area_mm2", "max_depth_um", "threshold_um",
                "ref_error_um", "depth_factor", "unworn_fraction", "outline_fit_mm", "scale")


def summary(res):
    out = {k: (round(res[k], 4) if isinstance(res[k], float) else res[k]) for k in SUMMARY_KEYS}
    out["flags"] = " | ".join(res["flags"])
    return out


def save(res, out_dir):
    """Write <out>/<name>/{summary.json, wear_map.png, wear.vtp, reference.vtp}; append <out>/wear_results.csv."""
    out_dir = Path(out_dir)
    od = out_dir / res["name"]
    s = write_outputs(res, od)
    csvp = out_dir / "wear_results.csv"
    new = not csvp.exists()
    with open(csvp, "a", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(s))
        if new:
            w.writeheader()
        w.writerow(s)
    return od


def write_outputs(res, od, extra=None):
    """summary.json, wear_map.png, wear.vtp, reference.vtp, images.npz in folder od."""
    from . import images
    od = Path(od)
    od.mkdir(parents=True, exist_ok=True)
    s = summary(res)
    s.update(extra or {})
    (od / "summary.json").write_text(json.dumps(s, indent=1))
    _figure(res, od / "wear_map.png")
    _vtk(res, od)
    im = images.rasterize(res["_scan"], res["_frame"], res["_mesh"]["depth"], extra=res.get("_heights"))
    im["design_mask"] = images.design_mask(im, res["_pose"], res["_outline"])
    c, ex, ey, n = res["_frame"]
    im.update(frame_c=c, frame_ex=ex, frame_ey=ey, frame_n=n)
    im["pose"] = np.array(res["_pose"], float)   # scan -> design frame (gallery)
    images.save(od / "images.npz", im)
    return s


def _figure(res, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    gr, ol = res["_grid"], res["_outline"]
    q, dep, edge = gr["q"], gr["depth"] * 1e3, gr["edge"]
    lim = max(200, np.percentile(np.abs(dep[~edge]), 99.5))
    fig, axs = plt.subplots(1, 2, figsize=(12, 6.5), gridspec_kw=dict(width_ratios=[1.2, 1]))
    ax = axs[0]
    sc = ax.scatter(q[~edge, 0], q[~edge, 1], c=dep[~edge], s=2, cmap="RdBu_r", vmin=-lim, vmax=lim, rasterized=True)
    ax.scatter(q[edge, 0], q[edge, 1], c="0.75", s=1, rasterized=True)
    ax.contour(ol.ax, ol.ax, ol.mask, levels=[0.5], colors="k", linewidths=0.8)
    ax.set_aspect("equal"); ax.set_xticks([]); ax.set_yticks([])
    fig.colorbar(sc, ax=ax, shrink=0.8, label="depth below reference (µm): red = material missing")
    ax.set_title(f"{res['name']}\n{res['design']} reference · grey = 1 mm scan edge (not counted)", fontsize=10)
    ax = axs[1]; ax.axis("off")
    s = summary(res)
    txt = "\n".join(f"{k:16s} {v}" for k, v in s.items() if k not in ("name", "flags"))
    txt += "\n\nFLAGS:\n" + ("\n".join("• " + f for f in res["flags"]) if res["flags"] else "none")
    ax.text(0, 1, txt, va="top", family="monospace", fontsize=9, wrap=True)
    fig.tight_layout(); fig.savefig(path, dpi=110); plt.close(fig)


def _vtk(res, od):
    import pyvista as pv
    m = res["_mesh"]
    faces = np.c_[np.full(len(m["faces"]), 3), m["faces"]].ravel()
    mesh = pv.PolyData(np.asarray(m["points"]), faces)
    mesh.point_data["depth_um"] = m["depth"] * 1e3
    mesh.save(od / "wear.vtp")
    rs = res["_refsurf"]
    P = rs["points"].reshape(*rs["shape"], 3)
    sg = pv.StructuredGrid(P[..., 0], P[..., 1], P[..., 2])
    inside = rs["inside"].reshape(rs["shape"]).ravel(order="F")
    sg.point_data["inside"] = inside.astype(np.uint8)
    sg.threshold(0.5, scalars="inside").extract_surface(algorithm="dataset_surface").save(od / "reference.vtp")
