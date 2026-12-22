"""Local web app: `liner-wear app` then open http://127.0.0.1:8050

Runs only on this computer (bound to 127.0.0.1): the data are patient scans."""
import csv
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from flask import Flask, abort, jsonify, request, send_file, send_from_directory

from .. import images, jobs, service, store

HERE = Path(__file__).resolve().parent
app = Flask(__name__, static_folder=str(HERE / "static"), static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = 500 * 1024 * 1024


def _ok(**kw):
    return jsonify(dict(ok=True, **kw))


@app.errorhandler(Exception)
def _err(e):
    code = getattr(e, "code", 400)
    return jsonify(ok=False, error=f"{type(e).__name__}: {e}"), code if isinstance(code, int) else 400


def _check(implant, design=None):
    if implant not in store.IMPLANTS or (design and design not in store.IMPLANTS[implant]["designs"]):
        abort(404)


def _ref_info(implant, design):
    r = store.reference_for(implant, design)
    v = r.d.get("validation", {})
    X, Y, H = r.surface()
    i = np.nanargmin(H); x0, y0 = X.ravel()[i], Y.ravel()[i]
    f = lambda x, y: r.template.height(np.array([[x, y]]), 1.0)[0]
    e = 0.5
    hxx = (f(x0 + e, y0) - 2 * f(x0, y0) + f(x0 - e, y0)) / e ** 2
    hyy = (f(x0, y0 + e) - 2 * f(x0, y0) + f(x0, y0 - e)) / e ** 2
    rad = lambda c: round(1 / c) if c > 1 / 2000 else None   # radius in mm; None = flat (> 2 m)
    m = np.isfinite(H)
    return dict(version=r.version, order=r.order, model=r.model, n_liners=r.d["cohort"]["n_liners"],
                radius_ap_mm=rad(hyy), radius_ml_mm=rad(hxx),
                size_mm=[round(float(np.ptp(X[m])), 1), round(float(np.ptp(Y[m])), 1)],
                loo_median_um=r.d["cohort"].get("loo_median_um"), loo_p90_um=r.d["cohort"].get("loo_p90_um"),
                depth_factor_range=r.d["cohort"].get("depth_factor_range"), created=r.d.get("created"),
                validation=v.get("summary", ""), test_um=v.get("test_um"), depth_mm=round(-np.nanmin(r.surface()[2]), 3))


# ------------------------------------------------------------ pages
@app.get("/")
def index():
    return send_from_directory(HERE / "static", "index.html")


@app.get("/vendor/plotly.min.js")
def plotly_js():
    import plotly
    return send_file(Path(plotly.__file__).parent / "package_data" / "plotly.min.js", mimetype="application/javascript")


# ------------------------------------------------------------ overview
@app.get("/api/implants")
def implants():
    out = []
    for iid, info in store.IMPLANTS.items():
        ds = []
        for d in info["designs"]:
            coh = store.cohort(iid, d)["liners"]
            ds.append(dict(name=d, reference=_ref_info(iid, d), n_results=len(store.results(iid, d)),
                           n_cohort=sum(v["status"] == "included" for v in coh.values())))
        out.append(dict(id=iid, name=info["name"], description=info["description"], designs=ds))
    return jsonify(implants=out, settings=store.settings(), data_dir=str(store.data_dir()))


@app.get("/api/implants/<implant>/<design>")
def design_page(implant, design):
    _check(implant, design)
    coh = store.cohort(implant, design)["liners"]
    loo = store.latest_loo(implant, design)
    cohort = [dict(name=k, **v, loo=loo.get(k)) for k, v in sorted(coh.items())]
    bl = [{k: v for k, v in b.items() if k not in ("liners", "candidate")} for b in store.builds(implant, design, 15)]
    rb = jobs.running("rebuild", f"{implant}/{design}")
    return jsonify(reference=_ref_info(implant, design), cohort=cohort, results=store.results(implant, design),
                   builds=bl, rebuild_job=rb[0].as_dict() if rb else None)


def _newest(implant, design):
    """The newest measurement of each liner, by liner name."""
    newest = {}
    for s in store.results(implant, design):
        if s["name"] not in newest or (s.get("date") or "") > (newest[s["name"]].get("date") or ""):
            newest[s["name"]] = s
    return newest


@app.get("/api/implants/<implant>/groups")
def groups(implant):
    """Per-design list of measured liners (newest measurement of each liner) with total and pit wear."""
    _check(implant)
    from .. import pits
    out = []
    for d in store.IMPLANTS[implant]["designs"]:
        newest = _newest(implant, d)
        rows = []
        for name, s in sorted(newest.items()):
            row = dict(id=s["id"], name=name, side=s.get("side"), flags=s.get("flags") or "",
                       in_cohort=bool(s.get("in_cohort")), ref_version=s.get("ref_version"),
                       volume_mm3=s.get("volume_mm3"), worn_area_mm2=s.get("worn_area_mm2"),
                       max_depth_um=s.get("max_depth_um"), unworn_fraction=s.get("unworn_fraction"),
                       n_pits=None, third_body_mm3=None, two_body_mm3=None, third_body_pct=None,
                       display_orient=s.get("display_orient", ""))
            try:
                p = pits.for_result(store.result_dir(implant, d, s["id"]), s)["summary"]
                row.update(n_pits=p["n_pits"], third_body_mm3=p["third_body_mm3"],
                           two_body_mm3=p.get("two_body_mm3"), third_body_pct=p.get("third_body_pct"))
            except (OSError, KeyError, ValueError) as e:
                row["pit_error"] = str(e)
            rows.append(row)
        out.append(dict(design=d, liners=rows))
    return jsonify(implant=implant, name=store.IMPLANTS[implant]["name"], groups=out)


@app.get("/api/implants/<implant>/<design>/reference_surface")
def reference_surface(implant, design):
    _check(implant, design)
    r = store.reference_for(implant, design)
    X, Y, H = r.surface()
    k = 2  # 0.4 mm
    H = H[::k, ::k]; ax = r.outline.ax[::k]
    rows, cols = np.nonzero(np.isfinite(H))
    r0, r1, c0, c1 = rows.min(), rows.max() + 1, cols.min(), cols.max() + 1
    H = H[r0:r1, c0:c1]
    return jsonify(x=ax[c0:c1].round(2).tolist(), y=ax[r0:r1].round(2).tolist(),
                   z=[[None if not np.isfinite(v) else round(float(v), 4) for v in row] for row in H])


# ------------------------------------------------------------ measuring
@app.post("/api/implants/<implant>/measure")
def measure_upload(implant):
    _check(implant)
    f = request.files.get("file")
    if not f or not f.filename.lower().endswith(".redx"):
        raise ValueError("please drop a .redx file")
    design = request.form.get("design", "auto")
    side = request.form.get("side") or None
    if side in ("auto", ""):
        side = None
    tmpdir = Path(tempfile.mkdtemp(prefix="linerwear_"))
    name = Path(f.filename).name
    path = tmpdir / name
    f.save(path)

    def work(log):
        try:
            s = service.measure_upload(implant, path, design, side, name, log=log)
            dup = store.find_result_by_sha(s["sha1"])
            if dup and dup["id"] != s["id"]:
                log(f"note: this file was measured before ({dup['id']})")
            add, why = service.should_auto_add(implant, s["design"], s)
            if add:
                log("no flags: adding the liner to the reference cohort")
                s = service.add_result_to_cohort(implant, s["design"], s["id"], source="app upload (automatic)")
                if store.settings()["auto_rebuild"]:
                    jobs.request_rebuild(implant, s["design"], service.rebuild)
                    log("reference rebuild started in the background")
            else:
                log(f"not added to the cohort: {why}")
            return store.update_result(implant, s["design"], s["id"], auto_add=dict(added=add, reason=why))
        finally:
            for p in tmpdir.iterdir():
                p.unlink()
            tmpdir.rmdir()

    job = jobs.submit("measure", name, lambda log: work(log))
    return _ok(job=job.as_dict())


@app.get("/api/jobs/<jid>")
def job(jid):
    j = jobs.JOBS.get(jid)
    if not j:
        abort(404)
    return jsonify(j.as_dict())


@app.get("/api/jobs")
def job_list():
    return jsonify(jobs=[j.as_dict() for j in jobs.JOBS.values() if j.status == "running"])


# ------------------------------------------------------------ results
@app.get("/api/results/<implant>/<design>/<rid>")
def result(implant, design, rid):
    _check(implant, design)
    s = store.update_result(implant, design, rid)
    cur = store.reference_for(implant, design).version
    coh = store.cohort(implant, design)["liners"]
    ov = None
    try:
        im = images.load(store.result_dir(implant, design, rid) / "images.npz")
        v, filled = images.outline_volume(im, s["threshold_um"])
        ov = dict(volume_mm3=round(v, 2), filled_area_mm2=round(filled, 1))
    except (ValueError, KeyError):
        pass
    return jsonify(summary=s, current_ref_version=cur, name_in_cohort=s["name"] in coh, outline=ov,
                   has_scan=(store.result_dir(implant, design, rid) / "scan.redx").exists())


def _load_images(implant, design, rid):
    im = images.load(store.result_dir(implant, design, rid) / "images.npz")
    if request.args.get("clean") == "1":
        im = images.cleaned(im)
    return im


@app.get("/api/results/<implant>/<design>/<rid>/images")
def result_images(implant, design, rid):
    _check(implant, design)
    im = _load_images(implant, design, rid)

    def enc(a, nd):
        return [[None if not np.isfinite(v) else round(float(v), nd) for v in row] for row in a]

    mask = im.get("design_mask")
    inten = im["intensity"]
    good = inten[np.isfinite(inten)]
    return jsonify(x0=im["x0"], y0=im["y0"], px=im["px"], intensity=enc(inten, 0), depth_um=enc(im["depth_um"], 0),
                   mask=None if mask is None else mask.astype(int).tolist(), cleaned=request.args.get("clean") == "1",
                   intensity_range=[float(good.min()), float(good.max())] if good.size else [0, 1],
                   intensity_auto=[float(np.percentile(good, 1)), float(np.percentile(good, 99))] if good.size else [0, 1])


@app.get("/api/results/<implant>/<design>/<rid>/images.png")
def result_images_png(implant, design, rid):
    _check(implant, design)
    im = _load_images(implant, design, rid)
    a = request.args
    s = store.update_result(implant, design, rid)
    buf = io.BytesIO()
    images.figure_png(im, buf, mode=a.get("mode", "side"), rot=int(a.get("rot", 0)), fh=a.get("fh") == "1",
                      fv=a.get("fv") == "1", irange=a.get("irange", "auto"), wlim=float(a.get("wlim", 0)) or None,
                      op=float(a.get("op", 0.55)), outline=a.get("clean") == "1",
                      pit_labels=_pit_labels(implant, design, rid) if a.get("pits") == "1" else None,
                      title=f"{s['name']}  ·  {s['volume_mm3']:.1f} mm³, max depth {s['max_depth_um']:.0f} µm  ·  {design} reference {s['ref_version']}")
    buf.seek(0)
    return send_file(buf, mimetype="image/png", as_attachment=True, download_name=f"{s['name']}_{a.get('mode', 'side')}.png")


_TILES = {}


@app.get("/api/results/<implant>/<design>/<rid>/tile.png")
def result_tile(implant, design, rid):
    """Gallery tile: the liner in its design's frame (right side, median size), wear over intensity."""
    _check(implant, design)
    from .. import gallery
    rdir = store.result_dir(implant, design, rid)
    s = json.loads((rdir / "summary.json").read_text())
    a = request.args
    wlim, op = float(a.get("wlim", 200)), float(a.get("op", 0.55))
    pits_on, clean, anat = a.get("pits", "1") == "1", a.get("clean") == "1", a.get("anat", "1") == "1"
    ref = store.reference_for(implant, design)
    orient = gallery.compose(gallery.design_orient(implant, design), s.get("display_orient", ""))
    key = (str(rdir), s.get("date"), json.dumps(s.get("pits_edits") or {}, sort_keys=True), ref.version, wlim, op,
           pits_on, clean, orient, anat)
    if key not in _TILES:
        im = images.load(rdir / "images.npz")
        png = gallery.tile_png(im, ref.outline, s.get("side"), s.get("scale") or 1.0, wlim=wlim, op=op, clean=clean,
                               pit_labels=_pit_labels(implant, design, rid) if pits_on else None,
                               orient=orient, anatomical=anat)
        if len(_TILES) > 400:
            _TILES.clear()
        _TILES[key] = png
    r = send_file(io.BytesIO(_TILES[key]), mimetype="image/png")
    r.headers["Cache-Control"] = "no-store"
    return r


@app.post("/api/results/<implant>/<design>/<rid>/orient")
def result_orient(implant, design, rid):
    """Turn one liner in the gallery: {"turn": "rot180" | "flipud" | "fliplr"} or {"reset": true}."""
    _check(implant, design)
    from .. import gallery
    b = request.get_json(force=True) or {}
    s = json.loads((store.result_dir(implant, design, rid) / "summary.json").read_text())
    new = "" if b.get("reset") else gallery.compose(s.get("display_orient", ""), b.get("turn", ""))
    store.update_result(implant, design, rid, display_orient=new)
    return _ok(display_orient=new)


@app.post("/api/implants/<implant>/<design>/orient")
def design_orient_set(implant, design):
    """Turn every liner of a design in the gallery: {"turn": "rot180" | ...}."""
    _check(implant, design)
    from .. import gallery
    b = request.get_json(force=True) or {}
    new = gallery.compose(gallery.design_orient(implant, design), b.get("turn", ""))
    gallery.set_design_orient(implant, design, new)
    return _ok(orient=new)


def _pit_labels(implant, design, rid):
    from .. import pits
    rdir = store.result_dir(implant, design, rid)
    return pits.for_result(rdir, json.loads((rdir / "summary.json").read_text()))["labels"]


@app.get("/api/results/<implant>/<design>/<rid>/images3d")
def result_images3d(implant, design, rid):
    _check(implant, design)
    im = _load_images(implant, design, rid)
    if "height_mm" not in im:
        raise ValueError("this result was measured before 3D views existed: use 'Measure again' to add them")
    k = 2  # 0.16 mm for WebGL

    def enc(a, nd):
        a = a[::k, ::k]
        return [[None if not np.isfinite(v) else round(float(v), nd) for v in row] for row in a]

    h = im["height_mm"]
    base = np.nanpercentile(h, 99)
    return jsonify(px=im["px"] * k, stride=k, height=enc(h - base, 4), ref=enc(im["ref_height_mm"] - base, 4),
                   intensity=enc(im["intensity"], 0), depth_um=enc(im["depth_um"], 0))


@app.get("/api/results/<implant>/<design>/<rid>/file/<fname>")
def result_file(implant, design, rid, fname):
    _check(implant, design)
    if fname not in ("wear_map.png", "wear.vtp", "reference.vtp", "summary.json"):
        abort(404)
    return send_file(store.result_dir(implant, design, rid) / fname, as_attachment=fname != "wear_map.png")


@app.post("/api/results/<implant>/<design>/<rid>/add")
def result_add(implant, design, rid):
    _check(implant, design)
    s = service.add_result_to_cohort(implant, design, rid, source="app upload (added by hand)")
    j = jobs.request_rebuild(implant, design, service.rebuild) if store.settings()["auto_rebuild"] else None
    return _ok(summary=s, rebuild_job=j.as_dict() if j else None)


@app.post("/api/results/<implant>/<design>/<rid>/delete")
def result_delete(implant, design, rid):
    _check(implant, design)
    s = store.update_result(implant, design, rid)
    if s.get("in_cohort"):
        raise ValueError("this liner is in the reference cohort: exclude it there first")
    store.delete_result(implant, design, rid)
    return _ok()


@app.post("/api/results/<implant>/<design>/<rid>/remeasure")
def result_remeasure(implant, design, rid):
    _check(implant, design)
    j = jobs.submit("measure", rid, service.remeasure, implant, design, rid)
    return _ok(job=j.as_dict())


@app.get("/api/results/<implant>/<design>/<rid>/pits")
def result_pits(implant, design, rid):
    _check(implant, design)
    return jsonify(_pits_payload(implant, design, rid))


def _pits_payload(implant, design, rid):
    from .. import pits
    rdir = store.result_dir(implant, design, rid)
    s = json.loads((rdir / "summary.json").read_text())
    r = pits.for_result(rdir, s)
    ed = s.get("pits_edits") or {}
    return dict(summary=r["summary"], pits=r["pits"], labels=r["labels"].tolist(),
                removed=ed.get("removed", []), defaults=pits.DEFAULTS)


@app.post("/api/results/<implant>/<design>/<rid>/pits")
def result_pits_edit(implant, design, rid):
    """body: {settings?: {...}, remove?: [x, y], restore_all?: true, add?: polygon, delete_manual?: id, reset?: true}"""
    _check(implant, design)
    from .. import pits
    body = request.get_json(force=True) or {}
    rdir = store.result_dir(implant, design, rid)
    s = json.loads((rdir / "summary.json").read_text())
    ed = dict(s.get("pits_edits") or {})
    if body.get("reset"):
        ed = {}
    if "settings" in body:
        allowed = {k: float(v) for k, v in body["settings"].items() if k in pits.DEFAULTS}
        ed["settings"] = dict(ed.get("settings", {}), **allowed)
    if body.get("remove") or body.get("remove_id"):
        cur = pits.for_result(rdir, s)
        if body.get("remove_id"):
            i = int(body["remove_id"])
        else:
            x, y = body["remove"]
            lab, px = cur["labels"], cur["summary"]["px"]
            r0, c0 = int(y / px), int(x / px)
            win = lab[max(r0 - 3, 0): r0 + 4, max(c0 - 3, 0): c0 + 4]   # forgiving: within ~0.25 mm of a pit
            ids = win[win > 0]
            i = int(np.bincount(ids).argmax()) if ids.size else 0
        target = next((p for p in cur["pits"] if p["id"] == i), None)
        if target and target["source"] == "manual":
            ed["added"] = [a for a in ed.get("added", []) if a != target["poly"]]
        elif target:
            # remember a point that is surely inside the pit (its deepest pixel), not the centroid
            lab, px = cur["labels"], cur["summary"]["px"]
            rr, cc = np.nonzero(lab == i)
            j = len(rr) // 2
            ed["removed"] = ed.get("removed", []) + [[round((cc[j] + 0.5) * px, 3), round((rr[j] + 0.5) * px, 3)]]
        else:
            raise ValueError("no pit at that point")
    if body.get("restore_all"):
        ed["removed"] = []
    if body.get("add"):
        poly = [[float(a), float(b)] for a, b in body["add"]]
        if len(poly) < 3:
            raise ValueError("a pit region needs at least 3 points")
        ed["added"] = ed.get("added", []) + [poly]
    s["pits_edits"] = ed
    (rdir / "summary.json").write_text(json.dumps(s, indent=1))
    return jsonify(_pits_payload(implant, design, rid))


@app.post("/api/results/<implant>/<design>/<rid>/cut")
def result_cut(implant, design, rid):
    """Polygons drawn on the (un-rotated) images, in mm from the image origin."""
    _check(implant, design)
    body = request.get_json(force=True) or {}
    polys = [p for p in (body.get("polygons") or []) if len(p) >= 3]
    invert = body.get("mode") == "outside"
    if not polys:
        raise ValueError("draw at least one closed region to cut")
    im = images.load(store.result_dir(implant, design, rid) / "images.npz")
    if "frame_c" not in im:
        raise ValueError("this result was measured before cutting existed: use 'Measure again' first")
    frame = dict(c=im["frame_c"].tolist(), ex=im["frame_ex"].tolist(), ey=im["frame_ey"].tolist(), date=store.now())
    shift = lambda p: [[float(x) + im["x0"], float(y) + im["y0"]] for x, y in p]
    if invert:   # keep only what is inside the shapes
        cuts = [dict(frame, polys=[shift(p) for p in polys], invert=True)]
    else:
        cuts = [dict(frame, poly=shift(p)) for p in polys]
    j = jobs.submit("measure", rid, service.remeasure, implant, design, rid, add_cuts=cuts)
    return _ok(job=j.as_dict())


@app.post("/api/results/<implant>/<design>/<rid>/uncut")
def result_uncut(implant, design, rid):
    _check(implant, design)
    j = jobs.submit("measure", rid, service.remeasure, implant, design, rid, clear_cuts=True)
    return _ok(job=j.as_dict())


@app.post("/api/results/<implant>/<design>/<rid>/open3d")
def result_open3d(implant, design, rid):
    _check(implant, design)
    od = store.result_dir(implant, design, rid)
    subprocess.Popen([sys.executable, "-m", "liner_wear.cli", "show", str(od)], cwd=str(store.REPO))
    return _ok()


@app.get("/api/implants/<implant>/<design>/results.csv")
def results_csv(implant, design):
    _check(implant, design)
    rows = store.results(implant, design)
    cols = ["name", "file", "date", "design", "side", "ref_version", "volume_mm3", "worn_area_mm2", "max_depth_um",
            "threshold_um", "ref_error_um", "depth_factor", "unworn_fraction", "outline_fit_mm", "in_cohort", "flags"]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader(); w.writerows(rows)
    return send_file(io.BytesIO(buf.getvalue().encode()), mimetype="text/csv", as_attachment=True,
                     download_name=f"{implant}_{design}_wear_results.csv")


# ------------------------------------------------------------ cohort / reference
@app.post("/api/implants/<implant>/<design>/cohort/<name>")
def cohort_status(implant, design, name):
    _check(implant, design)
    b = request.get_json(force=True)
    st = b.get("status")
    if st not in ("included", "excluded"):
        raise ValueError("status must be included or excluded")
    store.set_status(implant, design, name, st, b.get("reason", "set by hand"))
    return _ok()


@app.post("/api/implants/<implant>/<design>/rebuild")
def rebuild(implant, design):
    _check(implant, design)
    mode = (request.get_json(silent=True) or {}).get("mode", "auto")
    j = jobs.request_rebuild(implant, design, service.rebuild, mode)
    return _ok(job=j.as_dict())


@app.post("/api/implants/<implant>/<design>/adopt/<bid>")
def adopt(implant, design, bid):
    _check(implant, design)
    rec = service.adopt_candidate(implant, design, bid)
    return _ok(version=rec["version_after"])


# ------------------------------------------------------------ settings
@app.get("/api/settings")
def get_settings():
    return jsonify(store.settings())


@app.post("/api/settings")
def set_settings():
    b = request.get_json(force=True)
    if "data_dir" in b:
        p = Path(b["data_dir"]).expanduser()
        p.mkdir(parents=True, exist_ok=True)
        b["data_dir"] = str(p)
    return _ok(settings=store.save_settings(b))


def run(port=8050, open_browser=True):
    url = f"http://127.0.0.1:{port}"
    print(f"liner-wear app on {url}   (data folder: {store.data_dir()})   Ctrl+C to stop")
    if open_browser:
        import threading, webbrowser
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    import logging
    logging.getLogger("werkzeug").setLevel(logging.WARNING)
    app.run(host="127.0.0.1", port=port, threaded=True, debug=False)
