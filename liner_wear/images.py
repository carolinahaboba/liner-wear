"""Sensor-intensity and wear-depth images on one pixel grid (scanner view)."""
import numpy as np

from . import redx


def rasterize(scan, frame, depth_mm, px=0.08, extra=None):
    """Mean of each vertex value per pixel, in the scan frame seen from the scanner.

    Returns dict(x0, y0, px, intensity[H, W], depth_um[H, W], + one image per
    extra per-vertex array, e.g. height_mm / ref_height_mm); NaN where there is no data.
    """
    c, ex, ey, n = frame
    X = (scan["points"] - c) @ np.c_[ex, ey]
    good = redx.good_vertex_mask(scan)
    X = X[good]
    x0, y0 = X.min(0)
    ix = ((X[:, 0] - x0) / px).astype(int)
    iy = ((X[:, 1] - y0) / px).astype(int)
    W, H = ix.max() + 1, iy.max() + 1
    k = iy * W + ix
    cnt = np.bincount(k, minlength=W * H).astype(float)
    out = dict(x0=float(x0), y0=float(y0), px=px)
    inten = scan["props"].get("Sensor Intensity")
    layers = [("intensity", None if inten is None else inten[good]), ("depth_um", depth_mm[good] * 1e3)]
    layers += [(k, np.asarray(v)[good]) for k, v in (extra or {}).items()]
    for key, v in layers:
        if v is None:
            out[key] = np.full((H, W), np.nan, np.float32); continue
        ok = np.isfinite(v)
        s = np.bincount(k[ok], v[ok], W * H)
        m = np.bincount(k[ok], minlength=W * H)
        img = np.full(W * H, np.nan)
        img[m > 0] = s[m > 0] / m[m > 0]
        out[key] = _fill_pinholes(img.reshape(H, W)).astype(np.float32)
    return out


def _fill_pinholes(img):
    """Fill empty pixels that have at least 5 of 8 neighbours with data (no extrapolation at edges)."""
    from scipy import ndimage
    ok = np.isfinite(img)
    v = np.where(ok, img, 0.0)
    k = np.ones((3, 3)); k[1, 1] = 0
    n = ndimage.convolve(ok.astype(float), k, mode="constant")
    s = ndimage.convolve(v, k, mode="constant")
    fill = ~ok & (n >= 5)
    img = img.copy()
    img[fill] = s[fill] / n[fill]
    return img


def design_mask(im, pose, outline):
    """Pixels inside the design's mean outline, placed on this liner (pose from the measurement)."""
    from scipy import ndimage
    from . import core
    H, W = im["depth_um"].shape
    px = im["px"]
    yy, xx = np.mgrid[0:H, 0:W]
    xy = np.c_[im["x0"] + (xx.ravel() + 0.5) * px, im["y0"] + (yy.ravel() + 0.5) * px]
    q = core.to_template(xy, pose)
    f = (q + outline.ax[-1]) / outline.cell
    m = ndimage.map_coordinates(outline.mask.astype(float), [f[:, 1], f[:, 0]], order=1, mode="constant") > 0.5
    return m.reshape(H, W)


def inpaint(img, region):
    """Fill NaN pixels inside region from their surroundings (normalised Gaussian
    convolution, growing until everything is filled); NaN outside region."""
    from scipy import ndimage
    out = np.where(region, img, np.nan)
    known = np.isfinite(out)
    if not known.any():
        return out
    v = np.where(known, out, 0.0)
    for sigma in (1, 2, 4, 8, 16, 32, 64):
        todo = region & ~np.isfinite(out)
        if not todo.any():
            break
        num = ndimage.gaussian_filter(v, sigma, mode="constant")
        den = ndimage.gaussian_filter(known.astype(float), sigma, mode="constant")
        ok = todo & (den > 1e-4)
        out[ok] = num[ok] / den[ok]
    return out


LAYERS = ("intensity", "depth_um", "height_mm", "ref_height_mm")


def cleaned(im):
    """Images cut to the design outline, with missing pixels inside it interpolated."""
    if "design_mask" not in im:
        raise ValueError("this result was measured before the outline tools existed: use 'Measure again'")
    m = im["design_mask"].astype(bool)
    out = dict(im)
    for k in LAYERS:
        if k in im:
            out[k] = inpaint(im[k], m).astype(np.float32)
    out["filled"] = (m & ~np.isfinite(im["depth_um"])).astype(np.uint8)
    return out


def outline_volume(im, threshold_um):
    """Volume (mm3) over the design outline with gaps filled: depth summed over pixels deeper than the threshold."""
    c = cleaned(im)
    d = c["depth_um"]
    sel = np.isfinite(d) & (d > threshold_um)
    return float(d[sel].sum() * 1e-3 * im["px"] ** 2), float(c["filled"].sum() * im["px"] ** 2)


def save(path, im):
    np.savez_compressed(path, **im)


def load(path):
    z = np.load(path)
    return {k: (z[k].item() if z[k].ndim == 0 else z[k]) for k in z.files}


def oriented(img, rot=0, fh=False, fv=False):
    """Same rotation / flips as the web page: rot = number of 90-degree turns."""
    for _ in range(rot % 4):
        img = img.T[::-1]
    if fh:
        img = img[:, ::-1]
    if fv:
        img = img[::-1]
    return img


def figure_png(im, path_or_buf, mode="side", rot=0, fh=False, fv=False, irange="auto", wlim=None, op=0.55, title="",
               outline=False, pit_labels=None):
    """The result images as shown on the page, with colour bars and a 5 mm scale bar."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    I = oriented(im["intensity"], rot, fh, fv)
    D = oriented(im["depth_um"], rot, fh, fv)
    good = I[np.isfinite(I)]
    lo, hi = (np.percentile(good, [1, 99]) if irange == "auto" else (good.min(), good.max())) if good.size else (0, 1)
    if not wlim:
        dd = np.abs(D[np.isfinite(D)])
        wlim = max(200, np.ceil(np.percentile(dd, 99.5) / 50) * 50) if dd.size else 200
    px = im["px"]
    ext = [0, I.shape[1] * px, 0, I.shape[0] * px]
    gray = plt.get_cmap("gray").copy(); gray.set_bad("white")
    rdbu = plt.get_cmap("RdBu_r").copy(); rdbu.set_bad((1, 1, 1, 0))
    n = 2 if mode == "side" else 1
    fig, axs = plt.subplots(1, n, figsize=(6.2 * n, 7.4), squeeze=False)
    axs = axs[0]

    def scalebar(ax):
        x0, y0 = ext[1] * 0.06, ext[3] * 0.04
        ax.plot([x0, x0 + 5], [y0, y0], color="k", lw=3, solid_capstyle="butt")
        ax.text(x0 + 2.5, y0 + ext[3] * 0.015, "5 mm", ha="center", va="bottom", fontsize=9)

    a = axs[0]
    m = a.imshow(I, origin="lower", extent=ext, cmap=gray, vmin=lo, vmax=hi, interpolation="nearest")
    fig.colorbar(m, ax=a, shrink=0.75, label="Sensor intensity")
    if mode == "side":
        a.set_title("Sensor intensity")
        b = axs[1]
        w = b.imshow(D, origin="lower", extent=ext, cmap=rdbu, vmin=-wlim, vmax=wlim, interpolation="nearest")
        fig.colorbar(w, ax=b, shrink=0.75, label="depth below reference (µm): red = material missing")
        b.set_title("Wear: depth below reference")
        scalebar(b)
    elif mode == "overlay":
        w = a.imshow(D, origin="lower", extent=ext, cmap=rdbu, vmin=-wlim, vmax=wlim, alpha=op, interpolation="nearest")
        fig.colorbar(w, ax=a, shrink=0.75, label="depth below reference (µm)")
        a.set_title("Sensor intensity with wear overlay")
    else:
        yy, xx = np.mgrid[0:D.shape[0], 0:D.shape[1]]
        Dm = np.ma.masked_invalid(D)
        cs = a.contour((xx + 0.5) * px, (yy + 0.5) * px, Dm, levels=np.arange(100, 5001, 100), colors="#d62728", linewidths=0.9)
        a.clabel(cs, fmt="%d", fontsize=7)
        a.set_title("Sensor intensity with depth contours (µm, every 100)")
    scalebar(a)
    if outline and "design_mask" in im:
        M = oriented(im["design_mask"].astype(float), rot, fh, fv)
        yy, xx = np.mgrid[0:M.shape[0], 0:M.shape[1]]
        for ax in axs:
            ax.contour((xx + 0.5) * px, (yy + 0.5) * px, M, levels=[0.5], colors="k", linewidths=0.8)
    if pit_labels is not None and (pit_labels > 0).any():
        P = oriented((pit_labels > 0).astype(float), rot, fh, fv)
        yy, xx = np.mgrid[0:P.shape[0], 0:P.shape[1]]
        wear_ax = axs[1] if mode == "side" else axs[0]
        if mode != "contours":
            wear_ax.imshow(np.ma.masked_where(P < 0.5, P), origin="lower", extent=ext, interpolation="nearest",
                           cmap=matplotlib.colors.ListedColormap(["#8a00e6"]), alpha=0.9)
        for ax in axs:
            ax.contour((xx + 0.5) * px, (yy + 0.5) * px, P, levels=[0.5], colors="#8a00e6", linewidths=1.0)
        axs[0].plot([], [], color="#8a00e6", lw=4, label=f"third-body pits ({int(pit_labels.max())})")
        axs[0].legend(loc="upper right", fontsize=8, frameon=False)
    for ax in axs:
        ax.set_aspect("equal"); ax.axis("off")
    if title:
        fig.suptitle(title, fontsize=12)
    fig.tight_layout()
    fig.savefig(path_or_buf, dpi=200, format="png")
    plt.close(fig)
