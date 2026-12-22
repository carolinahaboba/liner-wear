"""Third-body pit detection on a synthetic depth map: broad wear scar + known round pits + a scratch."""
import numpy as np
import pytest

from liner_wear import pits


def synthetic(seed=0):
    rng = np.random.default_rng(seed)
    px = 0.08
    H, W = 400, 300                       # 32 x 24 mm
    yy, xx = (np.mgrid[0:H, 0:W] + 0.5) * px
    # broad two-body scar: 300 um deep bowl, 8 mm radius
    r2 = (xx - 12) ** 2 + (yy - 16) ** 2
    depth = 300 * np.clip(1 - r2 / 64, 0, None) ** 1.5
    true = []
    for cx, cy, rad, dep in [(9, 13, 0.6, 80), (15, 19, 0.8, 120), (6, 25, 0.5, 60), (18, 8, 0.7, 100)]:
        rr2 = (xx - cx) ** 2 + (yy - cy) ** 2
        pit = dep * np.clip(1 - rr2 / rad ** 2, 0, None)   # paraboloid pit
        depth += pit
        true.append(pit.sum() * px * px * 1e-3)
    # a long shallow scratch (should not count)
    depth += 60 * ((np.abs(yy - 0.4 * xx - 20) < 0.08) & (xx > 3) & (xx < 20))
    depth += rng.normal(0, 3, depth.shape)
    return dict(depth_um=depth.astype(np.float32), px=px, x0=0.0, y0=0.0), true


def test_detects_round_pits_and_their_volume():
    im, true = synthetic()
    total = float(np.sum(im["depth_um"][im["depth_um"] > 10]) * im["px"] ** 2 * 1e-3)
    r = pits.detect(im, total_volume_mm3=total)
    s = r["summary"]
    assert s["n_pits"] == 4
    assert s["third_body_mm3"] == pytest.approx(sum(true), rel=0.15)
    assert s["two_body_mm3"] == pytest.approx(total - s["third_body_mm3"], abs=0.01)
    assert all(p["aspect"] < 2.5 for p in r["pits"])


def test_manual_remove_and_add():
    im, _ = synthetic()
    r = pits.detect(im)
    p = r["pits"][0]
    r2 = pits.detect(im, removed=[[p["x_mm"], p["y_mm"]]])
    assert r2["summary"]["n_pits"] == r["summary"]["n_pits"] - 1
    poly = [[p["x_mm"] - 1.2, p["y_mm"] - 1.2], [p["x_mm"] + 1.2, p["y_mm"] - 1.2], [p["x_mm"] + 1.2, p["y_mm"] + 1.2], [p["x_mm"] - 1.2, p["y_mm"] + 1.2]]
    r3 = pits.detect(im, removed=[[p["x_mm"], p["y_mm"]]], added=[poly])
    m = [q for q in r3["pits"] if q["source"] == "manual"]
    assert len(m) == 1 and m[0]["volume_mm3"] == pytest.approx(p["volume_mm3"], rel=0.5)


def test_pits_inside_and_outside_the_wear_scar():
    im, _ = synthetic()
    r = pits.detect(im, total_volume_mm3=1.0, scar_threshold_um=20)
    s = r["summary"]
    inside = sorted((p["x_mm"] > 7 and p["x_mm"] < 17 and p["y_mm"] > 11 and p["y_mm"] < 21) for p in r["pits"])
    assert [p["in_scar"] for p in sorted(r["pits"], key=lambda p: (p["x_mm"] > 7 and p["x_mm"] < 17 and p["y_mm"] > 11 and p["y_mm"] < 21))] == inside
    assert s["n_in_scar"] == 2 and s["n_out_scar"] == 2
    assert s["in_scar_mm3"] + s["out_scar_mm3"] == pytest.approx(s["third_body_mm3"], abs=0.002)
    assert 0 < s["scar_area_mm2"] < np.pi * 8 ** 2
