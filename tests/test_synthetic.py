"""Synthetic liners built from a reference surface, with a known scar.

No patient data: these run anywhere (and in GitHub Actions)."""
import numpy as np
import pytest

from liner_wear import core, measure, reference, redx

SCAR = dict(depth=0.20, a=4.0, b=6.0)          # elliptic paraboloid, mm
SCAR_VOL = np.pi / 2 * SCAR["a"] * SCAR["b"] * SCAR["depth"]


def synthetic_scan(path, ref, scar=True, side="R", noise=0.003, tilt=(0.02, -0.01), seed=0):
    """Grid of points over the design outline at median size, heights from the reference."""
    rng = np.random.default_rng(seed)
    step = 0.1
    ax = np.arange(-25, 25 + 1e-9, step)
    X, Y = np.meshgrid(ax, ax)
    q = np.c_[X.ravel(), Y.ravel()]
    f = (q + ref.outline.ax[-1]) / ref.outline.cell
    from scipy import ndimage
    inside = ndimage.map_coordinates(ref.outline.mask.astype(float), [f[:, 1], f[:, 0]], order=0) > 0.5
    h = ref.template.height(q, 1.0) + tilt[0] * q[:, 0] + tilt[1] * q[:, 1] + rng.normal(0, noise, len(q))
    if scar:
        u = (q[:, 0] / SCAR["a"]) ** 2 + ((q[:, 1] - 2) / SCAR["b"]) ** 2
        h = h - SCAR["depth"] * np.clip(1 - u, 0, None)
    x = q[:, 0] * (-1 if side == "L" else 1)
    P = np.c_[x, q[:, 1], h]
    n = len(ax)
    i, j = np.meshgrid(np.arange(n - 1), np.arange(n - 1), indexing="ij")
    a = (i * n + j).ravel(); b = a + 1; c = a + n; d = c + 1
    F = np.r_[np.c_[a, b, c], np.c_[b, d, c]]
    if side == "L":
        F = F[:, ::-1]                       # keep normals towards the scanner after mirroring
    F = F[inside[F].all(1)]
    inten = np.where(inside, 1000.0, 0.0)
    redx.write_redx(path, P, F, {"Sensor Intensity": inten})
    return path


@pytest.fixture(scope="module", params=reference.available())
def ref(request):
    return reference.load(request.param)


def test_reader_roundtrip(tmp_path):
    P = np.random.default_rng(1).normal(size=(10, 3)); F = np.array([[0, 1, 2], [2, 3, 4]])
    p = tmp_path / "t.redx"
    redx.write_redx(p, P, F, {"Sensor Intensity": np.arange(10.0)})
    s = redx.read_redx(p)
    assert np.allclose(s["points"], P) and (s["faces"] == F).all()
    assert np.allclose(s["props"]["Sensor Intensity"], np.arange(10.0))


def test_unworn_liner_has_no_wear(tmp_path, ref):
    p = synthetic_scan(tmp_path / f"SYN-001-R-{ref.design}-unworn.redx", ref, scar=False)
    res = measure.measure(p, ref)
    assert res["volume_mm3"] < 0.5
    assert res["ref_error_um"] < 10
    assert abs(res["depth_factor"] - 1) < 0.05
    assert not res["flags"]


@pytest.mark.parametrize("side", ["R", "L"])
def test_known_scar_is_recovered(tmp_path, ref, side):
    p = synthetic_scan(tmp_path / f"SYN-002-{side}-{ref.design}-scar.redx", ref, side=side)
    res = measure.measure(p, ref)
    assert res["side"] == side
    assert res["volume_mm3"] == pytest.approx(SCAR_VOL, rel=0.05)
    assert res["max_depth_um"] == pytest.approx(SCAR["depth"] * 1e3, abs=20)
    out = measure.save(res, tmp_path / "results")
    assert (out / "summary.json").exists() and (out / "wear.vtp").exists()
    assert (tmp_path / "results" / "wear_results.csv").exists()
