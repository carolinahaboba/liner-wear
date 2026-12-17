"""PyVista pop-up windows: reference surfaces, and a measured liner."""
from pathlib import Path

import numpy as np

from . import reference

KEYS = "keys:  z = height exaggeration x1 / x5 / x20   r = reset view   s = screenshot   q = quit"


def _ref_mesh(ref):
    import pyvista as pv
    X, Y, H = ref.surface()
    sg = pv.StructuredGrid(X, Y, np.nan_to_num(H, nan=0.0))
    sg.point_data["height_mm"] = np.nan_to_num(H, nan=0.0).ravel(order="F")
    sg.point_data["inside"] = (~np.isnan(H)).ravel(order="F").astype(np.uint8)
    return sg.threshold(0.5, scalars="inside").extract_surface(algorithm="dataset_surface")


def view_references(designs=None, screenshot=None):
    import pyvista as pv
    designs = designs or reference.available()
    refs = [reference.load(d) for d in designs]
    meshes = [_ref_mesh(r) for r in refs]
    off = screenshot is not None
    pl = pv.Plotter(shape=(1, len(refs)), window_size=(800 * len(refs), 900), off_screen=off)
    actors = []
    for i, (r, m) in enumerate(zip(refs, meshes)):
        pl.subplot(0, i)
        depth = -m["height_mm"].min()
        actors.append(pl.add_mesh(m, scalars="height_mm", cmap="viridis", clim=(-depth, 0), smooth_shading=True,
                                  scalar_bar_args=dict(title=f"{r.design}: mm below highest point", vertical=False,
                                                       position_x=0.2, position_y=0.04, width=0.6)))
        lines = m.contour(isosurfaces=np.arange(-3, 0, 0.1), scalars="height_mm")
        if lines.n_points:
            actors.append(pl.add_mesh(lines, color="white", line_width=1))
        v = r.d.get("validation", {})
        txt = (f"{r.design} reference ('never used')\n"
               f"polynomial order {r.order}, '{r.model}' size model\n"
               f"built from {r.d['cohort']['n_liners']} retrieved liners\n"
               f"depth {depth:.2f} mm (median-size liner), contours every 0.1 mm")
        if v:
            txt += f"\nvalidated reference error: {v.get('summary', '')}"
        pl.add_text(txt, font_size=10, position="upper_left")
        pl.add_axes()
    pl.link_views()
    pl.view_vector((0.35, -1.0, 0.8), viewup=(0, 0, 1))
    pl.add_text(KEYS, font_size=8, position="lower_left")
    state = {"z": 0}
    zs = (1, 5, 20)

    def cycle_z():
        state["z"] = (state["z"] + 1) % len(zs)
        pl.set_scale(zscale=zs[state["z"]], render=True)

    pl.add_key_event("z", cycle_z)
    pl.add_key_event("r", lambda: (pl.view_vector((0.35, -1.0, 0.8), viewup=(0, 0, 1)), pl.render()))
    pl.add_key_event("s", lambda: pl.screenshot("reference_surfaces.png"))
    pl.set_scale(zscale=5); state["z"] = 1
    if off:
        pl.screenshot(screenshot); pl.close()
    else:
        pl.show(title="Liner reference surfaces")


def view_result(result_dir, screenshot=None, lim_um=500):
    """Measured liner: scan coloured by depth below reference, reference as a translucent overlay."""
    import pyvista as pv
    import json
    od = Path(result_dir)
    s = json.loads((od / "summary.json").read_text())
    scan = pv.read(od / "wear.vtp")
    refm = pv.read(od / "reference.vtp")
    off = screenshot is not None
    pl = pv.Plotter(window_size=(1200, 950), off_screen=off)
    pl.add_mesh(scan, scalars="depth_um", cmap="RdBu_r", clim=(-lim_um, lim_um), nan_color="lightgrey",
                scalar_bar_args=dict(title="depth below reference (um)\nred = material missing"))
    ra = pl.add_mesh(refm, color="gold", opacity=0.35)
    ra.SetVisibility(False)
    pl.add_text(f"{s['name']}  ({s['design']} reference)\n"
                f"volume {s['volume_mm3']:.1f} mm3 · max depth {s['max_depth_um']:.0f} um\n"
                f"reference error {s['ref_error_um']:.0f} um · depth factor {s['depth_factor']:.2f}"
                + (f"\nFLAGS: {s['flags']}" if s["flags"] else ""), font_size=10)
    pl.add_text("keys:  t = show/hide reference (gold)   r = reset view   q = quit", font_size=8, position="lower_left")
    pl.add_key_event("t", lambda: (ra.SetVisibility(not ra.GetVisibility()), pl.render()))
    pl.add_key_event("r", lambda: (pl.reset_camera(), pl.render()))
    # look along the scanner direction
    n = np.array(scan.compute_normals(cell_normals=True, point_normals=False)["Normals"].sum(0))
    n /= np.linalg.norm(n)
    c = np.array(scan.center)
    pl.camera_position = [tuple(c + 80 * n), tuple(c), (0, 0, 1) if abs(n[2]) < 0.9 else (0, 1, 0)]
    if off:
        pl.screenshot(screenshot); pl.close()
    else:
        pl.show(title=f"Wear: {s['name']}")
