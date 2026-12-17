"""A design's reference ("never used") surface, stored as a small JSON file.

The file holds only population-level numbers (polynomial coefficients, the
mean outline as a bit mask, fit settings and validation statistics): no scan
data and no liner identifiers.
"""
import base64
import datetime
import json
from pathlib import Path

import numpy as np

from . import core

FORMAT = 1
REF_DIR = Path(__file__).resolve().parent.parent / "references"


class Reference:
    def __init__(self, d):
        self.d = d
        self.design = d["design"]
        self.version = d.get("version", "v1")
        self.order, self.model = d["order"], d["model"]
        self.template = core.Template(self.order, self.model, np.array(d["coef"]))
        o = d["outline"]
        bits = np.unpackbits(np.frombuffer(base64.b64decode(o["mask"]), np.uint8))
        mask = bits[: o["shape"][0] * o["shape"][1]].reshape(o["shape"]).astype(bool)
        self.outline = core.Outline.from_mask(mask, o["half"], o["cell"])
        self.s_ref = d["s_ref"]
        self.settings = d["settings"]
        self.gain_range = tuple(d["cohort"]["depth_factor_range"])

    def apply_settings(self):
        """Use the fit settings the reference was built and validated with."""
        s = self.settings
        core.CELL, core.QSCALE = s["cell_mm"], s["qscale"]
        core.RIM_MM, core.EDGE_MM, core.SIG_MAX = s["rim_mm"], s["edge_mm"], s["sig_max_mm"]
        core.K_BELOW, core.K_ABOVE = s["k_below"], s["k_above"]

    def surface(self, s=1.0):
        """Reference heights (mm, 0 = highest point) on the outline grid, NaN outside."""
        ax = self.outline.ax
        X, Y = np.meshgrid(ax, ax)
        H = self.template.height(np.c_[X.ravel(), Y.ravel()], s).reshape(X.shape)
        H[~self.outline.mask] = np.nan
        return X, Y, H - np.nanmax(H)


def to_dict(design, template, outline, s_ref, cohort, validation=None, notes="", version="v1"):
    mask = np.asarray(outline.mask, bool)
    return dict(
        format=FORMAT, design=design, version=version, created=datetime.date.today().isoformat(), notes=notes,
        order=template.order, model=template.model, coef=[float(c) for c in template.coef],
        outline=dict(half=float(outline.half), cell=float(outline.cell), shape=list(mask.shape),
                     mask=base64.b64encode(np.packbits(mask.ravel())).decode()),
        s_ref=float(s_ref),
        settings=dict(cell_mm=core.CELL, qscale=core.QSCALE, rim_mm=core.RIM_MM, edge_mm=core.EDGE_MM,
                      sig_max_mm=core.SIG_MAX, k_below=core.K_BELOW, k_above=core.K_ABOVE),
        cohort=cohort, validation=validation or {},
    )


def save(path, design, template, outline, s_ref, cohort, validation=None, notes="", version="v1"):
    d = to_dict(design, template, outline, s_ref, cohort, validation, notes, version)
    Path(path).write_text(json.dumps(d, indent=1))
    return Reference(d)


def load(design_or_path):
    p = Path(design_or_path)
    if not p.suffix:
        p = REF_DIR / f"{design_or_path}.json"
    d = json.loads(p.read_text())
    if d.get("format") != FORMAT:
        raise ValueError(f"{p}: reference format {d.get('format')} not supported")
    return Reference(d)


def available():
    return sorted(p.stem for p in REF_DIR.glob("*.json"))
