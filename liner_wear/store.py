"""The lab database: implant families, designs, reference cohorts, results,
reference versions. Plain files in one data folder, so it can live on a
shared drive and be read by every computer running the app.

    <data>/implants/<implant>/<design>/
        cohort.json                 liners in the reference cohort (status, reason, dates)
        grids/<liner>.npz           gridded scans: all a reference rebuild needs
        results/<id>/               one measurement: summary.json, images.npz, wear.vtp, reference.vtp
        references/current.json     reference in use (falls back to the packaged seed)
        references/archive/<v>.json earlier versions
        builds/<id>.json            rebuild records: leave-one-out results and the adopt decision

Scans themselves are not copied unless asked: patient data stays where the lab keeps it.
"""
import datetime
import hashlib
import json
import os
import shutil
import threading
import time
from pathlib import Path

import numpy as np

from . import reference

REPO = Path(__file__).resolve().parent.parent
LOCAL_CONFIG = REPO / "local_config.json"   # per computer, not in git

IMPLANTS = {
    "poly-uka": dict(name="Poly UKA", description="Unicompartmental knee tibial liners (articular surface)",
                     designs=["ZUK", "Sigma"]),
}

DEFAULT_SETTINGS = dict(data_dir=str(REPO / "data"), auto_add_clean=True, auto_rebuild=True,
                        adopt_tolerance=1.10, copy_scans=True)
_lock = threading.RLock()


# ------------------------------------------------------------ settings
def settings():
    s = dict(DEFAULT_SETTINGS)
    if LOCAL_CONFIG.exists():
        s.update(json.loads(LOCAL_CONFIG.read_text()))
    if os.environ.get("LINER_WEAR_DATA"):
        s["data_dir"] = os.environ["LINER_WEAR_DATA"]
    return s


def save_settings(new):
    s = settings()
    s.update({k: v for k, v in new.items() if k in DEFAULT_SETTINGS})
    LOCAL_CONFIG.write_text(json.dumps({k: s[k] for k in DEFAULT_SETTINGS}, indent=1))
    return s


def data_dir():
    return Path(settings()["data_dir"]).expanduser()


def design_dir(implant, design):
    if implant not in IMPLANTS or design not in IMPLANTS[implant]["designs"]:
        raise KeyError(f"unknown implant/design {implant}/{design}")
    d = data_dir() / "implants" / implant / design
    for sub in ("grids", "results", "references/archive", "builds", "scans"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    return d


def now():
    return datetime.datetime.now().isoformat(timespec="seconds")


def sha1(path):
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _read(p, default):
    p = Path(p)
    return json.loads(p.read_text()) if p.exists() else default


def _write(p, obj):
    p = Path(p)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, default=float))
    os.replace(tmp, p)


# ------------------------------------------------------------ references
def reference_for(implant, design):
    cur = design_dir(implant, design) / "references" / "current.json"
    return reference.load(cur if cur.exists() else design)


def adopt_reference(implant, design, ref_dict):
    """Archive the current reference and make ref_dict the one in use."""
    with _lock:
        dd = design_dir(implant, design)
        old = reference_for(implant, design)
        _write(dd / "references" / "archive" / f"{old.d.get('version', 'v1')}.json", old.d)
        _write(dd / "references" / "current.json", ref_dict)


def next_version(v):
    try:
        return f"v{int(str(v).lstrip('v')) + 1}"
    except ValueError:
        return f"{v}+1"


# ------------------------------------------------------------ cohort
def cohort(implant, design):
    return _read(design_dir(implant, design) / "cohort.json", {"liners": {}})


def save_cohort(implant, design, c):
    with _lock:
        _write(design_dir(implant, design) / "cohort.json", c)


def save_grid(implant, design, g, path=None):
    c, ex, ey, n = g["frame"]
    np.savez_compressed(path or design_dir(implant, design) / "grids" / f"{g['name']}.npz",
                        name=g["name"], path=g.get("path", ""), side=g["side"] or "", c=c, ex=ex, ey=ey, n=n,
                        gx=g["gx"], gy=g["gy"], h=g["h"], occ=g["occ"], mask=g["mask"])


def load_grid(implant, design, name):
    z = np.load(design_dir(implant, design) / "grids" / f"{name}.npz")
    return dict(name=str(z["name"]), path=str(z["path"]), side=str(z["side"]) or None,
                frame=(z["c"], z["ex"], z["ey"], z["n"]), gx=z["gx"], gy=z["gy"], h=z["h"], occ=z["occ"], mask=z["mask"])


def add_to_cohort(implant, design, name, sha, source, status="included", reason="", result_id=None):
    with _lock:
        c = cohort(implant, design)
        if name in c["liners"]:
            raise ValueError(f"{name} is already in the {design} cohort")
        dup = [k for k, v in c["liners"].items() if v.get("sha1") == sha]
        if dup:
            raise ValueError(f"the same scan file is already in the cohort as {dup[0]}")
        c["liners"][name] = dict(status=status, reason=reason, added=now(), source=source, sha1=sha,
                                 result_id=result_id)
        save_cohort(implant, design, c)


def set_status(implant, design, name, status, reason=""):
    with _lock:
        c = cohort(implant, design)
        c["liners"][name].update(status=status, reason=reason, changed=now())
        save_cohort(implant, design, c)


# ------------------------------------------------------------ results
def new_result_dir(implant, design, name):
    rid = f"{name}__{time.strftime('%Y%m%d-%H%M%S')}"
    d = design_dir(implant, design) / "results" / rid
    d.mkdir(parents=True)
    return rid, d


def result_dir(implant, design, rid):
    d = design_dir(implant, design) / "results" / rid
    if not d.is_dir() or "/" in rid or ".." in rid:
        raise KeyError(rid)
    return d


def results(implant, design):
    out = []
    for d in sorted((design_dir(implant, design) / "results").iterdir(), reverse=True):
        s = _read(d / "summary.json", None)
        if s:
            out.append(s)
    return out


def find_result_by_sha(sha):
    for imp, info in IMPLANTS.items():
        for des in info["designs"]:
            for s in results(imp, des):
                if s.get("sha1") == sha:
                    return s
    return None


def update_result(implant, design, rid, **kw):
    with _lock:
        p = result_dir(implant, design, rid) / "summary.json"
        s = _read(p, {})
        s.update(kw)
        _write(p, s)
        return s


def delete_result(implant, design, rid):
    shutil.rmtree(result_dir(implant, design, rid))


# ------------------------------------------------------------ builds
def save_build(implant, design, rec):
    _write(design_dir(implant, design) / "builds" / f"{rec['id']}.json", rec)


def builds(implant, design, n=20):
    ps = sorted((design_dir(implant, design) / "builds").glob("*.json"), reverse=True)[:n]
    return [_read(p, {}) for p in ps]


def build_record(implant, design, bid):
    return _read(design_dir(implant, design) / "builds" / f"{bid}.json", None)


def latest_loo(implant, design):
    """Per-liner leave-one-out results from the newest build that was adopted (or baseline)."""
    for b in builds(implant, design, 50):
        if b.get("decision") in ("adopted", "baseline"):
            return b.get("liners", {})
    return {}


class RebuildLock:
    """Cross-computer lock (a file in the shared data folder); stale after 3 h."""

    def __init__(self, implant, design):
        self.p = design_dir(implant, design) / "rebuild.lock"

    def __enter__(self):
        if self.p.exists() and time.time() - self.p.stat().st_mtime < 3 * 3600:
            raise RuntimeError(f"a rebuild is already running ({self.p.read_text().strip()})")
        self.p.write_text(f"{os.uname().nodename if hasattr(os, 'uname') else 'pc'} {now()}")
        return self

    def __exit__(self, *a):
        self.p.unlink(missing_ok=True)
