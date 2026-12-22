"""Gallery tiles: every liner of a design in the same frame (the design's mean
outline, right side, median size), sensor intensity with the wear map over it."""
import io

import numpy as np
from scipy import ndimage

from . import core, images

CELL = 0.1   # mm per tile pixel (template frame)
MARGIN = 1.5  # mm around the outline


def pose_of(im, outline, side, scale):
    """The measurement pose (mirror, theta, tx, ty, s) scan -> template.

    New results store it in images.npz; for older ones it is recovered from the
    stored design mask (which was drawn with that pose) by matching moments."""
    if "pose" in im:
        return tuple(float(v) for v in np.ravel(im["pose"]))
    # the design mask was drawn with that pose; results older than it fall back to the scan's footprint
    m = im["design_mask"].astype(bool) if "design_mask" in im else ndimage.binary_fill_holes(np.isfinite(im["depth_um"]))
    px = im["px"]
    ys, xs = np.nonzero(m)
    xy = np.c_[im["x0"] + (xs + 0.5) * px, im["y0"] + (ys + 0.5) * px]
    mir = -1.0 if side == "L" else 1.0
    p = xy * np.array([mir, 1.0])
    oy, ox = np.nonzero(outline.mask)
    Q = np.c_[outline.ax[ox], outline.ax[oy]]

    def angle(a):
        c = np.cov((a - a.mean(0)).T)
        w, v = np.linalg.eigh(c)
        return np.arctan2(v[1, -1], v[0, -1])

    best = None
    for k in (0, 1):
        th = angle(Q) - angle(p) + k * np.pi
        R = np.array([[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]])
        t = Q.mean(0) - scale * (p.mean(0) @ R.T)
        pose = (mir, th, t[0], t[1], scale)
        q = core.to_template(xy[::7], pose)
        f = (q + outline.ax[-1]) / outline.cell
        hit = ndimage.map_coordinates(outline.mask.astype(float), [f[:, 1], f[:, 0]], order=0, mode="constant").mean()
        if best is None or hit > best[0]:
            best = (hit, pose)
    return best[1]


def frame(im, outline, side, scale):
    """Resampler from the liner's scan image to the design frame (template mm, CELL grid).

    Returns (sample, outline_mask): sample(img) gives img on the frame grid (NaN where
    no data); arrays are indexed [row = y, col = x] with y increasing with row."""
    pose = pose_of(im, outline, side, scale)
    oy, ox = np.nonzero(outline.mask)
    lo = np.array([outline.ax[ox].min(), outline.ax[oy].min()]) - MARGIN
    hi = np.array([outline.ax[ox].max(), outline.ax[oy].max()]) + MARGIN
    gx = np.arange(lo[0], hi[0], CELL) + CELL / 2
    gy = np.arange(lo[1], hi[1], CELL) + CELL / 2
    QX, QY = np.meshgrid(gx, gy)
    q = np.c_[QX.ravel(), QY.ravel()]
    # template -> scan: invert q = s R (p * [mir, 1]) + t
    mir, th, tx, ty, s = pose
    R = np.array([[np.cos(th), -np.sin(th)], [np.sin(th), np.cos(th)]])
    p = ((q - [tx, ty]) / s) @ R
    xy = p * np.array([mir, 1.0])
    fx = (xy[:, 0] - im["x0"]) / im["px"] - 0.5
    fy = (xy[:, 1] - im["y0"]) / im["px"] - 0.5

    def sample(a, order=0):
        a = np.asarray(a, float)
        ok = np.isfinite(a)
        v = ndimage.map_coordinates(np.where(ok, a, 0), [fy, fx], order=order, mode="constant", cval=0)
        k = ndimage.map_coordinates(ok.astype(float), [fy, fx], order=0, mode="constant", cval=0)
        return np.where(k > 0.5, v, np.nan).reshape(QX.shape)

    om = ndimage.map_coordinates(outline.mask.astype(float), [(QY.ravel() + outline.ax[-1]) / outline.cell,
                                                              (QX.ravel() + outline.ax[-1]) / outline.cell],
                                 order=0).reshape(QX.shape) > 0.5
    return sample, om


# display orientation fixes, applied to the picture as seen (y up): the outline alone
# cannot tell anterior from posterior on a nearly symmetric liner
ORIENTS = {"": lambda a: a, "flipud": lambda a: a[::-1], "fliplr": lambda a: a[:, ::-1], "rot180": lambda a: a[::-1, ::-1]}


def intensity_view(im, outline, side, scale, orient=""):
    """Sensor intensity in the design frame as seen (y up), 0..1, NaN where no data."""
    sample, om = frame(im, outline, side, scale)
    I = sample(im["intensity"])
    good = I[np.isfinite(I)]
    lo, hi = np.percentile(good, [1, 99]) if good.size else (0, 1)
    return ORIENTS[orient](np.clip((I - lo) / max(hi - lo, 1e-9), 0, 1)[::-1]), ORIENTS[orient](om[::-1])


def tile_png(im, outline, side, scale, wlim=200.0, op=0.55, pit_labels=None, clean=False, orient="", anatomical=False):
    """PNG bytes of one tile; same pixel frame for every liner of a design.

    orient: display fix from ORIENTS; anatomical: show left liners as left (unmirrored)."""
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import image as mimage
    if clean and "design_mask" in im:
        im = images.cleaned(im)
    sample, om = frame(im, outline, side, scale)
    I = sample(im["intensity"])
    D = sample(im["depth_um"])
    good = I[np.isfinite(I)]
    ilo, ihi = np.percentile(good, [1, 99]) if good.size else (0, 1)
    g = np.clip((I - ilo) / max(ihi - ilo, 1e-9), 0, 1)
    rgb = np.repeat(np.nan_to_num(g, nan=0)[..., None], 3, axis=2)
    wear = matplotlib.colormaps["RdBu_r"](np.clip((np.nan_to_num(D) + wlim) / (2 * wlim), 0, 1))[..., :3]
    has = np.isfinite(D)
    rgb[has] = (1 - op) * rgb[has] + op * wear[has]
    empty = ~np.isfinite(I) & ~has
    rgb[empty & om] = (0.88, 0.89, 0.91)   # inside the outline but not scanned
    rgb[empty & ~om] = 1.0
    if pit_labels is not None and (pit_labels > 0).any():
        P = sample((pit_labels > 0).astype(float)) > 0.5
        rgb[P] = 0.15 * rgb[P] + 0.85 * np.array([0x8a, 0x00, 0xe6]) / 255
        ring = P & ~ndimage.binary_erosion(P)
        rgb[ring] = np.array([0x5b, 0x00, 0x99]) / 255
    edge = om & ~ndimage.binary_erosion(om, iterations=2)
    rgb[edge] = 0.1
    out = ORIENTS[orient or ""](rgb[::-1])   # y up, then the display fix
    if anatomical and side == "L":
        out = out[:, ::-1]
    buf = io.BytesIO()
    mimage.imsave(buf, np.ascontiguousarray(out), format="png")
    return buf.getvalue()


# ------------------------------------------------------------ display orientation
# Checked against photos of the liners (anterior up, as photographed): in the packaged
# reference frames, ZUK liners appear turned 180 degrees and Sigma liners as photographed.
# Relative to the packaged reference outline; a rebuilt reference whose frame came out
# turned or flipped is detected by comparing outlines.
DEFAULT_ORIENT = {"ZUK": "rot180", "Sigma": ""}
_BITS = {"": (0, 0), "fliplr": (1, 0), "flipud": (0, 1), "rot180": (1, 1)}
_NAME = {v: k for k, v in _BITS.items()}


def compose(a, b):
    """Both orientation fixes applied (they commute)."""
    x, y = _BITS[a or ""], _BITS[b or ""]
    return _NAME[(x[0] ^ y[0], x[1] ^ y[1])]


def frame_change(anchor_mask, mask):
    """Which of the ORIENTS takes the anchor outline onto this outline (same template grid)."""
    if anchor_mask.shape != mask.shape:
        return ""
    def iou(a, b):
        return (a & b).sum() / max((a | b).sum(), 1)
    return max(ORIENTS, key=lambda o: iou(ORIENTS[o](anchor_mask), mask))


_ORIENT_CACHE = {}


def design_orient(implant, design):
    """Display fix for every liner of this design with its current reference."""
    import json
    from . import reference, store
    ref = store.reference_for(implant, design)
    f = store.design_dir(implant, design) / "display.json"
    saved = json.loads(f.read_text()) if f.exists() else None
    key = (implant, design, ref.version, ref.d.get("created"), json.dumps(saved, sort_keys=True))
    if key not in _ORIENT_CACHE:
        if saved:    # set by hand in the app, against the outline of the reference used then
            base, anchor = saved["orient"], np.load(f.with_name("display_anchor.npy"))
        else:
            base = DEFAULT_ORIENT.get(design, "")
            try:
                anchor = reference.load(design).outline.mask
            except (OSError, ValueError):
                anchor = ref.outline.mask
        _ORIENT_CACHE[key] = compose(base, frame_change(np.asarray(anchor, bool), ref.outline.mask))
    return _ORIENT_CACHE[key]


def set_design_orient(implant, design, orient):
    """Save a design-wide display fix, anchored to the current reference outline."""
    import json
    from . import store
    d = store.design_dir(implant, design)
    np.save(d / "display_anchor.npy", store.reference_for(implant, design).outline.mask)
    (d / "display.json").write_text(json.dumps(dict(orient=orient, set=store.now())))
