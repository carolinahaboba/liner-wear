"""What the app does: measure an uploaded scan, add liners to a reference
cohort, rebuild a reference (with leave-one-out check), import a cohort folder."""
import glob
import shutil
from pathlib import Path

import numpy as np

from . import core, measure, redx, reference, store

FLAG_FREE_ONLY = True  # liners with any flag are never added automatically


# ------------------------------------------------------------ measure
def detect_design(implant, path, g, side=None):
    designs = store.IMPLANTS[implant]["designs"]
    fits = {d: measure.outline_fit(g, store.reference_for(implant, d), side) for d in designs}
    name = Path(path).name.lower()
    by_name = [d for d in designs if d.lower() in name]
    best = min(fits, key=fits.get)
    note = ""
    if len(by_name) == 1:
        chosen = by_name[0]
        if best != chosen and fits[best] < 0.7 * fits[chosen]:
            note = (f"file name says {chosen} but the outline fits {best} better "
                    f"({fits[best]:.2f} vs {fits[chosen]:.2f} mm)")
    else:
        chosen = best
    return chosen, {d: round(v, 3) for d, v in fits.items()}, note


def apply_cuts(scan, cuts):
    """Mark scan points inside cut polygons as bad (excluded everywhere). Each cut is
    {c, ex, ey, poly: [[x, y], ...]}: the polygon in the frame it was drawn in; or
    {c, ex, ey, polys: [...], invert: true}: everything OUTSIDE those polygons is removed."""
    from matplotlib.path import Path as MPath
    if not cuts:
        return scan, 0
    P = scan["points"]
    bad = np.zeros(len(P), bool)
    for cut in cuts:
        c, ex, ey = (np.asarray(cut[k]) for k in ("c", "ex", "ey"))
        xy = (P - c) @ np.c_[ex, ey]
        if cut.get("invert"):
            inside = np.zeros(len(P), bool)
            for poly in cut["polys"]:
                inside |= MPath(np.asarray(poly)).contains_points(xy)
            bad |= ~inside
        else:
            bad |= MPath(np.asarray(cut["poly"])).contains_points(xy)
    props = dict(scan["props"])
    inten = props.get("Sensor Intensity")
    inten = np.full(len(P), 1000.0) if inten is None else inten.copy()
    inten[bad] = 0.0
    props["Sensor Intensity"] = inten
    return dict(scan, props=props), int(bad.sum())


def measure_upload(implant, path, design="auto", side=None, original_name=None, log=print, cuts=None):
    path = Path(path)
    log(f"reading {original_name or path.name}")
    scan = redx.read_redx(path)
    frame = None
    if cuts:
        # keep the frame of the full scan, so the liner does not turn and cuts stay aligned
        frame = core.grid_scan(path, scan)["frame"]
        scan, nbad = apply_cuts(scan, cuts)
        log(f"{len(cuts)} cut region(s): {nbad} scan points removed")
    g0 = core.grid_scan(path, scan, frame)
    side = (side or g0["side"] or "").upper() or None
    fits, note = {}, ""
    if design in (None, "", "auto"):
        log("detecting design from file name and outline")
        design, fits, note = detect_design(implant, path, g0, side)
    ref = store.reference_for(implant, design)
    log(f"measuring against {design} reference {ref.version}")
    # cut polygons in this frame (cuts are stored with the frame they were drawn in; normally the same)
    cut_polys = None
    if cuts:
        c0, ex0, ey0, _ = frame
        cut_polys = []
        for cut in cuts:
            for poly in (cut["polys"] if cut.get("invert") else [cut["poly"]]):
                P = np.asarray(poly, float)
                W = np.asarray(cut["c"]) + P[:, :1] * np.asarray(cut["ex"]) + P[:, 1:] * np.asarray(cut["ey"])
                cut_polys.append(np.c_[(W - c0) @ ex0, (W - c0) @ ey0])
    res = measure.measure(path, ref, side, scan=scan, frame=frame, cut_polys=cut_polys)
    if note:
        res["flags"].insert(0, note)
    sha = store.sha1(path)
    rid, od = store.new_result_dir(implant, design, res["name"])
    log("writing images and 3D files")
    extra = dict(id=rid, implant=implant, sha1=sha, file=original_name or path.name, date=store.now(),
                 ref_version=ref.version, design_fit_mm=fits, in_cohort=False, cohort_status="",
                 cuts=cuts or [], n_cuts=len(cuts or []))
    s = measure.write_outputs(res, od, extra)
    store.save_grid(implant, design, res["_gridscan"], od / "grid.npz")
    if store.settings()["copy_scans"]:
        shutil.copy2(path, od / "scan.redx")
    log(f"done: {s['volume_mm3']:.1f} mm3")
    return s


# ------------------------------------------------------------ cohort
def add_result_to_cohort(implant, design, rid, source="app"):
    od = store.result_dir(implant, design, rid)
    s = store.update_result(implant, design, rid)
    shutil.copy2(od / "grid.npz", store.design_dir(implant, design) / "grids" / f"{s['name']}.npz")
    if (od / "scan.redx").exists():
        shutil.copy2(od / "scan.redx", store.design_dir(implant, design) / "scans" / f"{s['name']}.redx")
    store.add_to_cohort(implant, design, s["name"], s["sha1"], source, result_id=rid)
    return store.update_result(implant, design, rid, in_cohort=True, cohort_status="included", added=store.now())


def should_auto_add(implant, design, s):
    st = store.settings()
    if not st["auto_add_clean"]:
        return False, "automatic adding is switched off"
    if s.get("flags"):
        return False, "the measurement has flags: check it and add it by hand if it is fine"
    c = store.cohort(implant, design)["liners"]
    if s["name"] in c:
        return False, "a liner with this name is already in the cohort"
    if any(v.get("sha1") == s["sha1"] for v in c.values()):
        return False, "this scan file is already in the cohort"
    return True, ""


def import_folder(implant, design, folder, exclude=None, log=print):
    """Register a folder of scans as reference cohort liners (grids only, scans stay where they are)."""
    exclude = exclude or {}
    files = sorted(glob.glob(str(Path(folder) / "*.redx")))
    c = store.cohort(implant, design)["liners"]
    n = 0
    for f in files:
        name = Path(f).stem
        if name in c:
            log(f"  already in cohort: {name}"); continue
        g = core.grid_scan(f)
        store.save_grid(implant, design, g)
        why = next((v for k, v in exclude.items() if name.startswith(k)), None)
        store.add_to_cohort(implant, design, name, store.sha1(f), f"import {Path(folder).name}",
                            status="excluded" if why else "included", reason=why or "")
        log(f"  {'excluded' if why else 'added'} {name}" + (f" ({why})" if why else "")); n += 1
    return n


# ------------------------------------------------------------ rebuild
def _shape_change_um(old, new):
    """RMS difference between two references over the common outline, after removing tilt/offset."""
    X, Y, Ho = old.surface(); _, _, Hn = new.surface()
    m = np.isfinite(Ho) & np.isfinite(Hn)
    if m.sum() < 100:
        return None
    A = np.c_[np.ones(m.sum()), X[m], Y[m]]
    d = Hn[m] - Ho[m]
    c, *_ = np.linalg.lstsq(A, d, rcond=None)
    return float(np.sqrt(np.mean((d - A @ c) ** 2)) * 1e3)


def rebuild(implant, design, mode="auto", log=print):
    """Rebuild the reference from the cohort's included liners, with the current
    model settings, and a leave-one-out result for every liner.

    mode: "auto"   adopt if the leave-one-out error is not worse than before (x tolerance)
          "always" adopt in any case;  "never" record only (baseline)"""
    with store.RebuildLock(implant, design):
        cur = store.reference_for(implant, design)
        cur.apply_settings()
        coh = store.cohort(implant, design)["liners"]
        names = sorted(k for k, v in coh.items() if v["status"] == "included")
        log(f"{design}: {len(names)} included liners, current reference {cur.version} "
            f"(order {cur.order}, '{cur.model}')")
        grids = [store.load_grid(implant, design, k) for k in names]
        poses, ol, costs, s_ref, _ = core.align_outlines(grids, log=log)
        auto_excl, elig = {}, []
        for g in grids:
            k = g["name"]
            if g["side"] is None:
                auto_excl[k] = "side unknown (not in file name)"
            elif costs[k] > measure.OUTLINE_MAX_MM:
                auto_excl[k] = f"outline fit {costs[k]:.2f} mm (cropped or damaged)"
            else:
                elig.append(k)
        for k, why in auto_excl.items():
            log(f"  auto-excluded {k}: {why}")
        if len(elig) < 5:
            raise ValueError(f"only {len(elig)} usable liners: a reference needs at least 5")
        data = core.clip_to_outline(core.prepare(grids, poses), ol)
        rim = {k: ol.dist_at(data[k]["q"]) < core.RIM_MM for k in data}
        F = core.Fitter(data, cur.order, cur.model, rim)
        T, info = F.fit(elig)
        liners = {}

        def one(k, coef, loo):
            d = data[k]
            gg, p, w, sig = F.place(coef, k)
            r = d["h"] - gg * (F.B[k] @ coef) - d["A"] @ p
            keep = d["edge_dist"] > core.EDGE_MM
            vol, area = core.grid_volume(r, 3 * sig, keep)
            return dict(ref_error_um=round(sig * 1e3, 1), depth_factor=round(float(gg), 3),
                        volume_mm3=round(vol, 2), worn_area_mm2=round(area, 1),
                        max_depth_um=round(float(-r[keep].min()) * 1e3), unworn_fraction=round(float(w.mean()), 3),
                        leave_one_out=loo)

        for i, k in enumerate(elig):
            Ti, _ = F.fit([j for j in elig if j != k])
            liners[k] = one(k, Ti.coef, True)
            log(f"  leave-one-out {i + 1}/{len(elig)} {k}: {liners[k]['ref_error_um']} um, {liners[k]['volume_mm3']} mm3")
        for k, why in auto_excl.items():
            liners[k] = dict(one(k, T.coef, False), excluded=why)
        sig = np.array([liners[k]["ref_error_um"] for k in elig])
        loo_med, loo_p90 = float(np.median(sig)), float(np.percentile(sig, 90))
        prev = next((b for b in store.builds(implant, design, 50) if b.get("decision") in ("adopted", "baseline")), None)
        old_med = prev["loo_median_um"] if prev else cur.d["cohort"].get("loo_median_um")
        gains = [info["gains"][k] for k in elig]
        version = next_v = store.next_version(cur.version)
        cohort_info = dict(n_liners=len(elig), depth_factor_range=[round(float(min(gains)), 3), round(float(max(gains)), 3)],
                           loo_median_um=round(loo_med, 1), loo_p90_um=round(loo_p90, 1))
        val = dict(cur.d.get("validation", {}))
        val["last_rebuild"] = dict(version=next_v, date=store.now(), loo_median_um=round(loo_med, 1), loo_p90_um=round(loo_p90, 1))
        new_d = reference.to_dict(design, T, ol, s_ref, cohort_info, val, cur.d.get("notes", ""), version)
        new_ref = reference.Reference(new_d)
        change = _shape_change_um(cur, new_ref)
        tol = store.settings()["adopt_tolerance"]
        if mode == "never":
            decision, why = "baseline", "baseline record of the current reference"
        elif mode == "always" or old_med is None:
            decision, why = "adopted", "adopted on request" if mode == "always" else "no earlier error to compare with"
        elif loo_med <= old_med * tol + 2.0:
            decision, why = "adopted", f"leave-one-out error {loo_med:.1f} um vs {old_med:.1f} um before"
        else:
            decision, why = "rejected", (f"leave-one-out error got worse: {loo_med:.1f} um vs {old_med:.1f} um "
                                         f"before (limit x{tol}); the current reference is kept")
        bid = store.now().replace(":", "").replace("-", "")
        rec = dict(id=bid, date=store.now(), design=design, version_before=cur.version,
                   version_after=version if decision == "adopted" else cur.version, candidate_version=version,
                   n_included=len(names), n_used=len(elig), loo_median_um=round(loo_med, 1), loo_p90_um=round(loo_p90, 1),
                   old_loo_median_um=old_med, shape_change_rms_um=None if change is None else round(change, 1),
                   decision=decision, reason=why, liners=liners, candidate=new_d)
        if decision == "adopted":
            store.adopt_reference(implant, design, new_d)
        if decision == "baseline":
            rec["version_after"] = cur.version
        for k, w in auto_excl.items():
            store.set_status(implant, design, k, "excluded", "auto: " + w)
        store.save_build(implant, design, rec)
        log(f"{decision.upper()}: {why}" + (f"; reference shape changed by {change:.1f} um RMS" if change is not None else ""))
        return {k: v for k, v in rec.items() if k not in ("liners", "candidate")}


def adopt_candidate(implant, design, bid):
    rec = store.build_record(implant, design, bid)
    if not rec or "candidate" not in rec:
        raise KeyError(bid)
    cur = store.reference_for(implant, design)
    if rec["version_before"] != cur.version:
        raise ValueError(f"this candidate was built from {rec['version_before']}, but {cur.version} is now in use: rebuild instead")
    store.adopt_reference(implant, design, rec["candidate"])
    rec.update(decision="adopted", reason=rec["reason"] + " (adopted by hand)", version_after=rec["candidate_version"])
    store.save_build(implant, design, rec)
    return rec


def remeasure(implant, design, rid, log=print, add_cuts=None, clear_cuts=False):
    """Measure a stored result again with the reference now in use (needs the stored scan copy),
    optionally with extra cut regions (or none, with clear_cuts)."""
    od = store.result_dir(implant, design, rid)
    old = store.update_result(implant, design, rid)
    if not (od / "scan.redx").exists():
        raise FileNotFoundError("no copy of the scan was kept for this result")
    tmp = od / old["file"]
    shutil.copy2(od / "scan.redx", tmp)
    try:
        cuts = [] if clear_cuts else list(old.get("cuts", []))
        cuts += add_cuts or []
        s = measure_upload(implant, tmp, design, None, old["file"], log, cuts=cuts)
    finally:
        tmp.unlink(missing_ok=True)
    s = store.update_result(implant, design, s["id"], in_cohort=old.get("in_cohort", False),
                            cohort_status=old.get("cohort_status", ""), replaces=rid)
    store.delete_result(implant, design, rid)
    return s
