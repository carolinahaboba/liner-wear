"""Third-body wear: small, round, localized pits below the broad two-body wear scar.

Method (on the 0.08 mm depth image of a result):
1. Background = the broad wear surface. A grey-scale opening of the depth map with a
   paraboloid "rolling ball" (radius R, curvature c) follows the smooth scar, which
   curves gently, but cannot enter pits that are narrower and sharper than the ball.
2. Residual = depth - background (>= 0): how far each point sits below the broad surface.
3. Pits = connected regions where the residual exceeds max(min_depth, k * noise), that are
   compact (not long scratches), not touching the scan edge, and within the size range.
4. Each pit's contribution = residual summed over its pixels (mm3). Two-body = total - pits.
Manual edits: auto pits can be switched off (a point inside them), and regions can be
added by polygon; added regions count the residual inside them.
"""
import numpy as np
from scipy import ndimage

DEFAULTS = dict(min_depth_um=30.0, k_noise=4.0, max_diam_mm=3.0, min_area_mm2=0.05,
                max_aspect=2.5, min_solidity=0.6, ball_radius_mm=1.6, ball_curv_um_per_mm2=40.0, edge_mm=1.0,
                rim_mm=0.25)


def _fill(d, valid):
    from .images import inpaint
    return inpaint(d, np.ones_like(valid, bool))


def background(depth, px, ball_radius_mm, ball_curv_um_per_mm2):
    valid = np.isfinite(depth)
    d = _fill(depth, valid)
    d = np.where(np.isfinite(d), d, np.nanmin(depth))
    # downsample x2 for speed; the ball is large compared with the pixel
    f = 2
    ds = d[: d.shape[0] // f * f, : d.shape[1] // f * f].reshape(d.shape[0] // f, f, d.shape[1] // f, f).mean((1, 3))
    p = px * f
    r = int(round(ball_radius_mm / p))
    yy, xx = np.mgrid[-r:r + 1, -r:r + 1] * p
    rr2 = xx ** 2 + yy ** 2
    foot = rr2 <= ball_radius_mm ** 2
    struct = np.where(foot, -ball_curv_um_per_mm2 * rr2, 0.0)
    bg = ndimage.grey_opening(ds, footprint=foot, structure=struct)
    bg = ndimage.gaussian_filter(bg, 1.0)
    bg = ndimage.zoom(bg, (d.shape[0] / bg.shape[0], d.shape[1] / bg.shape[1]), order=1)
    bg = np.minimum(bg, d)          # never above the surface itself
    return np.where(valid, bg, np.nan)


def _solidity(xx, yy):
    """Pixel area / convex hull area (1 = convex blob; ragged fragments are low)."""
    from scipy.spatial import ConvexHull, QhullError
    if len(xx) < 5:
        return 1.0
    pts = np.c_[np.r_[xx - .5, xx + .5, xx - .5, xx + .5], np.r_[yy - .5, yy - .5, yy + .5, yy + .5]]
    try:
        return float(len(xx) / ConvexHull(pts).volume)
    except QhullError:
        return 1.0


def _poly_mask(shape, x0, y0, px, poly):
    from matplotlib.path import Path as MPath
    H, W = shape
    yy, xx = np.mgrid[0:H, 0:W]
    pts = np.c_[(xx.ravel() + 0.5) * px, (yy.ravel() + 0.5) * px]
    return MPath(np.asarray(poly, float)).contains_points(pts).reshape(H, W)


def main_scar(depth_um, threshold_um, px, close_mm=0.5):
    """The main wear scar: points deeper than the liner's wear threshold, small gaps closed,
    the largest connected region kept and its holes filled."""
    worn = np.nan_to_num(depth_um) > threshold_um
    worn = ndimage.binary_closing(worn, iterations=max(1, int(round(close_mm / px))))
    lab, n = ndimage.label(worn)
    if not n:
        return np.zeros(worn.shape, bool)
    sizes = ndimage.sum(worn, lab, range(1, n + 1))
    return ndimage.binary_fill_holes(lab == 1 + int(np.argmax(sizes)))


def detect(im, settings=None, removed=(), added=(), total_volume_mm3=None, scar_threshold_um=None):
    """Returns dict(labels (int array, 0 = none), pits (list of dicts), summary).
    With scar_threshold_um (the liner's wear threshold), each pit is marked inside or outside the
    main wear scar: inside when at least half of its area lies in it."""
    s = dict(DEFAULTS, **(settings or {}))
    depth = im["depth_um"].astype(float)
    px = float(im["px"])
    valid = np.isfinite(depth)
    bg = background(depth, px, s["ball_radius_mm"], s["ball_curv_um_per_mm2"])
    res = np.where(valid, depth - bg, np.nan)
    # light smoothing (0.1 mm) so single-pixel speckle and fine machining texture do not form pits
    sm = ndimage.gaussian_filter(np.nan_to_num(res), 1.2) / np.maximum(ndimage.gaussian_filter(valid.astype(float), 1.2), 1e-6)
    res = np.where(valid, sm, np.nan)
    rv = res[valid]
    noise = float(1.4826 * np.median(np.abs(rv - np.median(rv)))) if rv.size else 0.0
    thr = max(s["min_depth_um"], s["k_noise"] * noise)
    inner = ndimage.binary_erosion(valid, iterations=max(1, int(round(s["edge_mm"] / px))))
    cand = inner & (np.nan_to_num(res) > thr)
    # grow each candidate to where the residual falls to half the threshold, so the pit's whole bowl is counted
    grow = inner & (np.nan_to_num(res) > thr * 0.6)
    lab, n = ndimage.label(grow)
    keep_ids = np.unique(lab[cand]); keep_ids = keep_ids[keep_ids > 0]
    labels = np.zeros(depth.shape, np.int32)
    pits = []
    max_area = np.pi * (s["max_diam_mm"] / 2) ** 2
    objs = ndimage.find_objects(lab)
    for i in keep_ids:
        sl = objs[i - 1]
        m = lab[sl] == i
        area = m.sum() * px * px
        if area < s["min_area_mm2"] or area > max_area:
            continue
        yy, xx = np.nonzero(m)
        if len(xx) >= 3:
            ev = np.linalg.eigvalsh(np.cov(np.c_[xx, yy].T) + 1e-6 * np.eye(2))
            aspect = float(np.sqrt(ev[1] / ev[0]))
        else:
            aspect = 1.0
        if aspect > s["max_aspect"]:
            continue
        solidity = _solidity(xx, yy)
        if solidity < s["min_solidity"]:
            continue
        r = res[sl][m]
        cx = float((xx.mean() + sl[1].start + 0.5) * px)
        cy = float((yy.mean() + sl[0].start + 0.5) * px)
        if any(np.hypot(cx - a, cy - b) < 0.6 or (lab[min(int(b / px), lab.shape[0] - 1), min(int(a / px), lab.shape[1] - 1)] == i)
               for a, b in removed):
            continue
        k = len(pits) + 1
        labels[sl][m] = k
        area = float(area)
        pits.append(dict(id=k, source="auto", x_mm=round(cx, 2), y_mm=round(cy, 2), area_mm2=round(area, 3),
                         diam_mm=round(float(2 * np.sqrt(area / np.pi)), 2), depth_um=round(float(r.max()), 0),
                         volume_mm3=round(float(r.sum()) * px * px * 1e-3, 4), aspect=round(aspect, 2)))
    # manual regions: replace any auto pit whose centre falls inside them
    for poly in added:
        pm = _poly_mask(depth.shape, 0, 0, px, poly) & valid
        if not pm.any():
            continue
        inside = {p["id"] for p in pits if _poly_mask((1, 1), 0, 0, 1, [[q[0] - p["x_mm"] + 0.5, q[1] - p["y_mm"] + 0.5] for q in poly])[0, 0]}
        if inside:
            labels[np.isin(labels, list(inside))] = 0
            pits = [p for p in pits if p["id"] not in inside]
        r = np.where(pm, np.clip(np.nan_to_num(res), 0, None), 0)
        sel = pm & (r > 0)
        k = max([p["id"] for p in pits], default=0) + 1
        labels[sel] = k
        yy, xx = np.nonzero(pm)
        area = float(sel.sum() * px * px)
        pits.append(dict(id=k, source="manual", x_mm=round(float((xx.mean() + 0.5) * px), 2), y_mm=round(float((yy.mean() + 0.5) * px), 2),
                         area_mm2=round(area, 3), diam_mm=round(float(2 * np.sqrt(area / np.pi)), 2),
                         depth_um=round(float(r.max()), 0), volume_mm3=round(float(r.sum()) * px * px * 1e-3, 4), aspect=None,
                         poly=[[round(a, 3), round(b, 3)] for a, b in poly]))
    # Measure every pit against the surface interpolated from the scar around it: the rolling ball dips
    # a little into pits and the threshold misses their shallow rims, which underestimates the volume.
    if pits:
        from .images import inpaint
        rim = max(1, int(round(s["rim_mm"] / px)))
        manual_ids = [p["id"] for p in pits if p["source"] == "manual"]
        auto = np.where(np.isin(labels, manual_ids), 0, labels)
        grown = ndimage.grey_dilation(auto, size=(2 * rim + 1, 2 * rim + 1))
        grown = np.where(labels > 0, labels, grown)
        grown[~valid] = 0
        surface = inpaint(np.where(grown > 0, np.nan, depth), valid)
        diff = np.nan_to_num(depth - surface)          # signed, so scan noise averages out
        below = np.clip(diff, 0, None)
        for p in pits:
            m = grown == p["id"]
            area = float(m.sum() * px * px)
            p.update(area_mm2=round(area, 3), diam_mm=round(float(2 * np.sqrt(area / np.pi)), 2),
                     depth_um=round(float(below[m].max()), 0) if m.any() else 0.0,
                     volume_mm3=round(max(float(diff[m].sum()), 0.0) * px * px * 1e-3, 4))
        labels = grown
    # renumber 1..n in order of volume
    pits.sort(key=lambda p: -p["volume_mm3"])
    new = np.zeros_like(labels)
    for j, p in enumerate(pits, 1):
        new[labels == p["id"]] = j
        p["id"] = j
    third = float(sum(p["volume_mm3"] for p in pits))
    summ = dict(n_pits=len(pits), px=px, third_body_mm3=round(third, 3), noise_um=round(noise, 1), threshold_um=round(thr, 1),
                settings=s)
    if scar_threshold_um is not None:
        scar = main_scar(depth, scar_threshold_um, px)
        for p in pits:
            m = new == p["id"]
            p["in_scar"] = bool(m.any() and scar[m].mean() >= 0.5)
        ins = [p for p in pits if p["in_scar"]]; out = [p for p in pits if not p["in_scar"]]
        summ.update(scar_threshold_um=round(float(scar_threshold_um), 1), n_in_scar=len(ins), n_out_scar=len(out), scar_area_mm2=round(float(scar.sum()) * px * px, 1),
                    in_scar_mm3=round(sum(p["volume_mm3"] for p in ins), 3), out_scar_mm3=round(sum(p["volume_mm3"] for p in out), 3))
    if total_volume_mm3 is not None:
        summ.update(total_mm3=round(total_volume_mm3, 2), two_body_mm3=round(total_volume_mm3 - third, 2),
                    third_body_pct=round(100 * third / total_volume_mm3, 2) if total_volume_mm3 > 0 else None)
    return dict(labels=new, pits=pits, summary=summ, residual=res)


_CACHE = {}


def for_result(rdir, summary):
    """Pits of a stored result with its saved settings and manual edits (cached)."""
    import json
    from . import images
    ed = summary.get("pits_edits") or {}
    key = (str(rdir), summary.get("date"), json.dumps(ed, sort_keys=True))
    if key not in _CACHE:
        im = images.load(rdir / "images.npz")
        r = detect(im, ed.get("settings"), ed.get("removed", []), ed.get("added", []), summary.get("volume_mm3"),
                   summary.get("threshold_um"))
        r.pop("residual")
        if len(_CACHE) > 20:
            _CACHE.clear()
        _CACHE[key] = r
    return _CACHE[key]
