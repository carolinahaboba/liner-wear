#!/usr/bin/env python3
"""Population reference ("never used") surface for UKA liners of one design,
built from many retrieved liners, and wear measured against it.

Pipeline
  1. grid      each scan -> scanner-facing frame, 0.25 mm grid of mean heights
  2. outline   gaps closed, outline aligned to the design's mean outline by
               rotation + translation + scale (left liners mirrored to right;
               end-for-end orientation chosen by best overlap). Wear cannot
               bias this step: it uses the outline only.
  3. template  one smooth surface T fitted to all liners at once, each liner
               with its own tilt + offset; worn/deformed areas are rejected
               iteratively (robust, per-liner 3 x MAD)
  4. validate  leave-one-out: template rebuilt without liner i predicts liner
               i's unworn surface -> reference uncertainty in um and mm^3
  5. wear      depth and volume of every liner against the template

Sign convention: heights h are along the scan's outward normal (towards the
scanner, i.e. out of the articular surface); depth = model - scan, positive
where material is missing (wear and creep both count).
"""
import re
from pathlib import Path

import numpy as np
from scipy import ndimage, optimize

from . import redx as rv

CELL = 0.25  # mm


# ------------------------------------------------------------ 1. grid
def side_from_name(name):
    m = re.search(r"(?<=[-\d])(L|R)(?=-)", name)
    return m.group(1) if m else None


def scan_frame(P, faces, good):
    gf = faces[good[faces].all(1)]
    n = rv.outward_normal_sum(P, gf); n /= np.linalg.norm(n)
    c = P[good].mean(0)
    Q = P[good] - c
    Q = Q - np.outer(Q @ n, n)
    _, V = np.linalg.eigh(np.cov(Q[:: max(1, len(Q) // 100000)].T))
    ey = V[:, 2]                       # long axis (antero-posterior)
    ex = np.cross(ey, n)               # x, y, n right-handed, viewed from the scanner
    return c, ex, ey, n


def grid_scan(path, scan=None, frame=None):
    s = rv.read_redx(path) if scan is None else scan
    P, F = s["points"], s["faces"]
    good = rv.good_vertex_mask(s)
    c, ex, ey, n = scan_frame(P, F, good) if frame is None else frame
    X = (P - c) @ np.c_[ex, ey, n]
    x, y, h = X[good].T
    x0, y0 = x.min(), y.min()
    ix = ((x - x0) / CELL).astype(int); iy = ((y - y0) / CELL).astype(int)
    W, H = ix.max() + 1, iy.max() + 1
    k = iy * W + ix
    cnt = np.bincount(k, minlength=W * H)
    hs = np.bincount(k, h, W * H)
    hh = np.full(W * H, np.nan); hh[cnt > 0] = hs[cnt > 0] / cnt[cnt > 0]
    occ = (cnt > 0).reshape(H, W)
    # shape mask: close scan gaps (stripes up to ~1.5 mm) and fill holes
    mask = ndimage.binary_closing(np.pad(occ, 8), np.ones((7, 7)), iterations=1)[8:-8, 8:-8]
    mask = ndimage.binary_fill_holes(mask)
    lab, nl = ndimage.label(mask)
    if nl > 1:
        mask = lab == (np.argmax(np.bincount(lab.ravel())[1:]) + 1)
    gx = x0 + (np.arange(W) + 0.5) * CELL
    gy = y0 + (np.arange(H) + 0.5) * CELL
    name = Path(path).stem
    return dict(name=name, path=str(path), side=side_from_name(name),
                frame=(c, ex, ey, n), gx=gx, gy=gy, h=hh.reshape(H, W), occ=occ, mask=mask)


# ------------------------------------------------------------ 2. outline
def boundary_points(mask, gx, gy):
    er = ndimage.binary_erosion(mask)
    iy, ix = np.nonzero(mask & ~er)
    return np.c_[gx[ix], gy[iy]]


def to_template(xy, pose):
    """scan-frame xy -> template xy. pose = (mirror, theta, tx, ty, s)."""
    mir, th, tx, ty, s = pose
    p = xy * np.array([mir, 1.0])
    R = np.array([[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]])
    return s * (p @ R.T) + np.array([tx, ty])


class Outline:
    """Mean outline as a mask on a fixed template grid, with a distance map."""

    def __init__(self, half=30.0, cell=0.2):
        self.half, self.cell = half, cell
        self.ax = np.arange(-half, half + 1e-9, cell)
        self.acc = np.zeros((len(self.ax), len(self.ax)))
        self.n = 0

    def add(self, mask_pts):
        ij = np.round((mask_pts + self.ax[-1]) / self.cell).astype(int)
        ok = (ij >= 0).all(1) & (ij < len(self.ax)).all(1)
        img = np.zeros_like(self.acc)
        img[ij[ok, 1], ij[ok, 0]] = 1
        img = ndimage.binary_closing(img, np.ones((3, 3)))
        img = ndimage.binary_fill_holes(img)
        self.acc += img; self.n += 1

    def finish(self):
        self.mask = self.acc / max(self.n, 1) >= 0.5
        edge = self.mask & ~ndimage.binary_erosion(self.mask)
        self.dist = ndimage.distance_transform_edt(~edge) * self.cell
        return self

    @classmethod
    def from_mask(cls, mask, half, cell):
        o = cls(half, cell)
        o.mask = np.asarray(mask, bool)
        edge = o.mask & ~ndimage.binary_erosion(o.mask)
        o.dist = ndimage.distance_transform_edt(~edge) * cell
        return o

    def dist_at(self, pts):
        f = (pts + self.ax[-1]) / self.cell
        return ndimage.map_coordinates(self.dist, [f[:, 1], f[:, 0]], order=1, mode="nearest")


def mask_points(g):
    iy, ix = np.nonzero(g["mask"])
    return np.c_[g["gx"][ix], g["gy"][iy]]


def centroid_scale(g):
    p = mask_points(g)
    return p.mean(0), np.sqrt(len(p) * CELL * CELL)


def near_polygons(pts, polys, tol=1.0):
    """Points within tol (mm) of any polygon edge."""
    near = np.zeros(len(pts), bool)
    for P in polys:
        P = np.asarray(P, float)
        A, B = P, np.roll(P, -1, axis=0)
        d = B - A
        L2 = np.maximum((d ** 2).sum(1), 1e-12)
        t = np.clip(((pts[:, None, :] - A[None]) * d[None]).sum(2) / L2[None], 0, 1)
        proj = A[None] + t[..., None] * d[None]
        near |= (np.sqrt(((pts[:, None, :] - proj) ** 2).sum(2)) < tol).any(1)
    return near


def register_outline(g, ref, s0, mir, ignore_polys=None):
    """Fit pose of scan outline to ref outline; try both end-for-end options.
    Boundary points on cut lines (ignore_polys, scan frame) are not used."""
    b = boundary_points(g["mask"], g["gx"], g["gy"])
    if ignore_polys:
        keep = ~near_polygons(b, ignore_polys)
        if keep.sum() > 50:
            b = b[keep]
    c, sq = centroid_scale(g)
    best = None
    for th0 in (0.0, np.pi):
        def res(p):
            th, tx, ty, ls = p
            return ref.dist_at(to_template(b - c, (mir, th, tx, ty, s0 * np.exp(ls))))
        r = optimize.least_squares(res, [th0, 0, 0, 0], loss="soft_l1", f_scale=0.5)
        cost = float(np.sqrt(np.mean(res(r.x) ** 2)))
        if best is None or cost < best[0]:
            th, tx, ty, ls = r.x
            # fold the centroid shift into the translation
            off = to_template(-c[None], (mir, th, 0, 0, s0 * np.exp(ls)))[0]
            best = (cost, (mir, th, tx + off[0], ty + off[1], s0 * np.exp(ls)))
    return best


def align_outlines(grids, iters=4, log=print):
    """Return poses (scan xy -> template xy) and the mean outline."""
    sizes = np.array([centroid_scale(g)[1] for g in grids])
    s_ref = np.median(sizes)
    # pass 0 reference: one right-side liner of median size, centred and as scanned
    known = [i for i, g in enumerate(grids) if g["side"] == "R"] or list(range(len(grids)))
    i0 = known[np.argmin(np.abs(sizes[known] - s_ref))]
    g0 = grids[i0]
    c0, sq0 = centroid_scale(g0)
    s = s_ref / sq0
    ref = Outline()
    ref.add(to_template(mask_points(g0), (1.0, 0.0, *(-s * c0), s)))
    ref.finish()
    poses, costs, mirror_test = {}, {}, {}
    for it in range(iters):
        for g in grids:
            s0 = s_ref / centroid_scale(g)[1]
            # mirror: left -> right. Also fit the other option, as a check
            opts = {m: register_outline(g, ref, s0, m) for m in (1.0, -1.0)}
            mir = {"R": 1.0, "L": -1.0}.get(g["side"])
            if mir is None:
                mir = min(opts, key=lambda m: opts[m][0])
            costs[g["name"]], poses[g["name"]] = opts[mir]
            mirror_test[g["name"]] = (opts[1.0][0], opts[-1.0][0])
        ref = Outline()
        for g in grids:
            ref.add(to_template(mask_points(g), poses[g["name"]]))
        ref.finish()
        log(f"  outline pass {it + 1}: median boundary distance {np.median(list(costs.values())):.3f} mm")
    return poses, ref, costs, s_ref, mirror_test


# ------------------------------------------------------------ 3. template
# Size models: how a liner of outline scale s relates to the template.
#   "similar"  whole liner is a scaled copy: coordinates and heights scale
#   "outline"  outline scales, dish depth does not
#   "fixed"    nothing scales: same dish in mm, only positioned by the outline
SIZE_MODELS = ("similar", "outline", "fixed")
QSCALE = 20.0  # template coordinates are divided by this inside the basis


def poly_terms(order, min_degree=2):
    """Degree >= 2 only: constant and linear terms belong to each liner's tilt/offset."""
    return [(i, k - i) for k in range(min_degree, order + 1) for i in range(k, -1, -1)]


def basis(q, terms):
    x, y = q[:, 0] / QSCALE, q[:, 1] / QSCALE
    return np.stack([x ** i * y ** j for i, j in terms], 1)


def _gain(model, s):
    return {"similar": 1.0 / s, "outline": 1.0, "fixed": 1.0}[model]


def _q(model, q, s):
    return q / s if model == "fixed" else q


def design_matrix(model, order, q, s):
    return basis(_q(model, q, s), poly_terms(order)) * _gain(model, s)


class Template:
    """Smooth reference surface for one design: height(q, s) in mm along the
    liner normal, q = template xy (outline-aligned, size-normalised)."""

    def __init__(self, order=4, model="similar", coef=None):
        self.order, self.model = order, model
        self.coef = np.zeros(len(poly_terms(order))) if coef is None else np.asarray(coef)

    def height(self, q, s):
        return design_matrix(self.model, self.order, q, s) @ self.coef


def prepare(grids, poses):
    """Per liner: occupied grid cells in scan frame and template frame."""
    data = {}
    for g in grids:
        pose = poses[g["name"]]
        iy, ix = np.nonzero(g["occ"])
        xy = np.c_[g["gx"][ix], g["gy"][iy]]
        # distance (mm) of each cell from the liner's own outline: scan edges are
        # often ragged or damaged, so a thin band is left out of wear volumes
        dt = ndimage.distance_transform_edt(np.pad(g["mask"], 1))[1:-1, 1:-1] * CELL
        data[g["name"]] = dict(xy=xy, h=g["h"][iy, ix], q=to_template(xy, pose), s=pose[4],
                               A=np.c_[np.ones(len(ix)), xy], edge_dist=dt[iy, ix])
    return data


def clip_to_outline(data, ref, margin=1.0):
    """Drop cells lying more than margin (mm) outside the design's mean outline:
    side walls / fixture caught by the scanner, not articular surface."""
    for d in data.values():
        f = (d["q"] + ref.ax[-1]) / ref.cell
        inside = ndimage.map_coordinates(ref.mask.astype(float), [f[:, 1], f[:, 0]], order=0, mode="constant") > 0.5
        keep = inside | (ref.dist_at(d["q"]) <= margin)
        for key in ("xy", "h", "q", "A", "edge_dist"):
            d[key] = d[key][keep]
    return data


RIM_MM = 5.0  # outer band (mm from the mean outline) used to start fits and to set depth factors


def robust_lsq(M, y, w, iters=80):
    """Least squares with asymmetric (upper-envelope) rejection; returns params, weights, noise."""
    w = w.copy()
    sig = np.nan
    for _ in range(iters):
        p, *_ = np.linalg.lstsq(M[w], y[w], rcond=None)
        nw, sig = robust_weights(y - M @ p, w)
        if np.array_equal(nw, w):
            break
        w = nw
    return p, w, sig


class Fitter:
    """Alternating robust fit of one template T and, per liner, a depth factor
    g (estimated on the outer band only, where wear is rare, so it cannot
    absorb a scar) plus tilt/offset:  h = g * T(q) + a + b x + c y."""

    def __init__(self, data, order, model, rim):
        self.data, self.order, self.model, self.rim = data, order, model, rim
        self.B = {k: design_matrix(model, order, d["q"], d["s"]) for k, d in data.items()}

    def place(self, coef, k, w0=None):
        d, rim = self.data[k], self.rim[k]
        t = self.B[k] @ coef
        pg, _, _ = robust_lsq(np.c_[t, d["A"]][rim], d["h"][rim], np.ones(rim.sum(), bool))
        g = pg[0]
        p, w, sig = robust_lsq(d["A"], d["h"] - g * t, rim if w0 is None else w0)
        return g, p, w, sig

    def fit(self, keys=None, iters=40, use_gain=True):
        keys = list(self.data) if keys is None else list(keys)
        w = {k: self.rim[k].copy() for k in keys}
        planes = {k: np.zeros(3) for k in keys}
        gains = {k: 1.0 for k in keys}
        nb = self.B[keys[0]].shape[1]
        sig = {}
        for _ in range(iters):
            G = np.zeros((nb, nb)); b = np.zeros(nb)
            for k in keys:
                Bw = gains[k] * self.B[k][w[k]]
                G += Bw.T @ Bw
                b += Bw.T @ (self.data[k]["h"][w[k]] - self.data[k]["A"][w[k]] @ planes[k])
            coef = np.linalg.solve(G, b)
            changed = 0
            for k in keys:
                if use_gain:
                    g, p, nw, sig[k] = self.place(coef, k, w[k])
                else:
                    g = 1.0
                    p, nw, sig[k] = robust_lsq(self.data[k]["A"], self.data[k]["h"] - self.B[k] @ coef, w[k])
                changed += int((nw != w[k]).sum())
                gains[k], planes[k], w[k] = g, p, nw
            # gauge: median depth factor 1 (otherwise T and g trade scale freely)
            m = np.median(list(gains.values()))
            coef = coef * m
            gains = {k: v / m for k, v in gains.items()}
            if changed == 0:
                break
        return Template(self.order, self.model, coef), dict(gains=gains, planes=planes, w=w, sig=sig)


K_BELOW, K_ABOVE = 2.5, 4.0
# Upper limit on the reference noise (mm). A never-used surface matches the
# design to tens of um; without a cap, a liner whose rim misfits by hundreds of
# um inflates its own noise estimate until nothing is rejected, and then drags
# the shared template with it. Liners that do not match show up instead as a
# small unworn fraction.
SIG_MAX = 0.075


def robust_weights(r, prev, k_below=None, k_above=None):
    """Asymmetric rejection. Wear and creep only remove height, so the unworn
    surface is the upper envelope: noise is estimated from points above the
    model (half-normal: median = 0.6745 sigma); points far below are worn."""
    kb = K_BELOW if k_below is None else k_below
    ka = K_ABOVE if k_above is None else k_above
    up = r[prev & (r > 0)]
    sig = np.median(up) / 0.6745 if len(up) > 50 else 1.4826 * np.median(np.abs(r[prev]))
    sig = min(max(sig, 1e-6), SIG_MAX)
    return (r >= -kb * sig) & (r <= ka * sig), sig


def residual(T, d, plane):
    """scan - model (mm); negative where material is missing."""
    return d["h"] - T.height(d["q"], d["s"]) - d["A"] @ plane


def place(T, d, iters=80, init=None):
    """Fit one liner's tilt + offset to a fixed template, robustly."""
    t = T.height(d["q"], d["s"])
    w = np.ones(len(d["h"]), bool) if init is None else init.copy()
    for _ in range(iters):
        p, *_ = np.linalg.lstsq(d["A"][w], (d["h"] - t)[w], rcond=None)
        nw, sig = robust_weights(d["h"] - t - d["A"] @ p, w)
        if np.array_equal(nw, w):
            break
        w = nw
    return p, w, sig


EDGE_MM = 1.0  # band along each liner's own outline left out of volumes


def grid_volume(r, thr, keep=None):
    """Missing-material volume on the grid: depth summed over cells deeper than thr
    (optionally only over cells in keep, e.g. away from the scan edge)."""
    dep = -r
    m = dep > thr
    if keep is not None:
        m &= keep
    return float(dep[m].sum() * CELL * CELL), float(m.sum() * CELL * CELL)
