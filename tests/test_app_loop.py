"""The app's learning loop on synthetic liners: import a cohort, measure an
upload through the web API, add it automatically, rebuild, adopt."""
import importlib
import time

import numpy as np
import pytest

from test_synthetic import synthetic_scan


@pytest.fixture()
def app_env(tmp_path, monkeypatch):
    monkeypatch.setenv("LINER_WEAR_DATA", str(tmp_path / "data"))
    from liner_wear import store
    monkeypatch.setattr(store, "LOCAL_CONFIG", tmp_path / "local_config.json")
    from liner_wear import reference
    ref = reference.load("Sigma")
    cohort = tmp_path / "cohort"; cohort.mkdir()
    for i in range(6):
        synthetic_scan(cohort / f"SYN-{i:03d}-{'LR'[i % 2]}-Sigma-front.redx", ref, scar=True,
                       side="LR"[i % 2], seed=i, tilt=(0.01 * i, -0.005 * i))
    return tmp_path, cohort, ref


def test_learning_loop(app_env):
    tmp_path, cohort, ref = app_env
    from liner_wear import jobs, service, store
    from liner_wear.web import app as webapp
    importlib.reload(webapp)

    assert service.import_folder("poly-uka", "Sigma", cohort) == 6
    base = service.rebuild("poly-uka", "Sigma", mode="never")
    assert base["decision"] == "baseline" and base["n_used"] == 6

    new = tmp_path / "SYN-100-R-Sigma-new.redx"
    synthetic_scan(new, ref, side="R", seed=99)
    c = webapp.app.test_client()
    with open(new, "rb") as fh:
        r = c.post("/api/implants/poly-uka/measure", data={"file": (fh, new.name), "design": "auto"})
    jid = r.get_json()["job"]["id"]
    for _ in range(200):
        j = c.get(f"/api/jobs/{jid}").get_json()
        if j["status"] != "running":
            break
        time.sleep(0.2)
    assert j["status"] == "done", j
    s = j["result"]
    assert s["design"] == "Sigma" and not s["flags"]
    assert s["volume_mm3"] == pytest.approx(np.pi / 2 * 4 * 6 * 0.2, rel=0.05)
    assert s["in_cohort"]

    for _ in range(600):  # wait for the automatic rebuild
        if not jobs.running("rebuild"):
            break
        time.sleep(0.2)
    b = store.builds("poly-uka", "Sigma")[0]
    assert b["n_used"] == 7 and b["decision"] == "adopted"
    assert store.reference_for("poly-uka", "Sigma").version == "v2"

    # the same file again: measured, not added twice
    with open(new, "rb") as fh:
        r = c.post("/api/implants/poly-uka/measure", data={"file": (fh, new.name)})
    jid = r.get_json()["job"]["id"]
    for _ in range(200):
        j = c.get(f"/api/jobs/{jid}").get_json()
        if j["status"] != "running":
            break
        time.sleep(0.2)
    assert not j["result"]["in_cohort"]
    assert c.get(f"/api/results/poly-uka/Sigma/{j['result']['id']}/images").status_code == 200
    assert c.get("/api/implants/poly-uka/Sigma").get_json()["reference"]["version"] == "v2"


def test_cut_and_outline(app_env):
    tmp_path, cohort, ref = app_env
    from liner_wear import service
    from liner_wear.web import app as webapp
    assert service.import_folder("poly-uka", "Sigma", cohort) == 6
    from liner_wear import store
    store.save_settings(dict(auto_add_clean=False))
    new = tmp_path / "SYN-200-R-Sigma-new.redx"
    synthetic_scan(new, ref, side="R", seed=5)
    res = service.measure_upload("poly-uka", new, "Sigma")
    c = webapp.app.test_client()
    base = f"/api/results/poly-uka/Sigma/{res['id']}"
    d = c.get(base).get_json()
    assert d["outline"]["volume_mm3"] == pytest.approx(res["volume_mm3"], rel=0.05)
    assert c.get(base + "/images?clean=1").status_code == 200
    assert c.get(base + "/images.png?clean=1&rot=1&fh=1").status_code == 200
    # cut a corner far from the scar: volume unchanged, one cut stored, outline fit still good
    im = c.get(base + "/images").get_json()
    H, W = len(im["intensity"]), len(im["intensity"][0])
    poly = [[0, 0], [W * im["px"] * 0.25, 0], [0, H * im["px"] * 0.15]]
    j = c.post(base + "/cut", json={"polygons": [poly]}).get_json()["job"]["id"]
    for _ in range(300):
        jj = c.get(f"/api/jobs/{j}").get_json()
        if jj["status"] != "running":
            break
        time.sleep(0.2)
    r = jj["result"]
    assert jj["status"] == "done" and r["n_cuts"] == 1
    assert r["volume_mm3"] == pytest.approx(res["volume_mm3"], rel=0.05)
    assert r["outline_fit_mm"] < 0.3


def test_group_comparison(app_env):
    tmp_path, cohort, ref = app_env
    from liner_wear import service, store
    from liner_wear.web import app as webapp
    store.save_settings(dict(auto_add_clean=False))
    for i in (300, 301):
        p = tmp_path / f"SYN-{i}-R-Sigma-new.redx"
        synthetic_scan(p, ref, side="R", seed=i)
        service.measure_upload("poly-uka", p, "Sigma")
    time.sleep(1.1)   # result folders are named to the second
    service.measure_upload("poly-uka", p, "Sigma")   # measured twice: only the newest counts
    c = webapp.app.test_client()
    g = c.get("/api/implants/poly-uka/groups").get_json()
    assert [x["design"] for x in g["groups"]] == ["ZUK", "Sigma"]
    zuk, sig = g["groups"]
    assert zuk["liners"] == [] and len(sig["liners"]) == 2
    for l in sig["liners"]:
        assert l["volume_mm3"] > 0 and l["n_pits"] is not None
        assert l["two_body_mm3"] == pytest.approx(l["volume_mm3"] - l["third_body_mm3"], abs=0.01)
    for l in sig["liners"]:   # gallery tiles: every liner of a design in the same frame
        r = c.get(f"/api/results/poly-uka/Sigma/{l['id']}/tile.png?wlim=100&clean=1")
        assert r.status_code == 200 and r.data[:8] == b"\x89PNG\r\n\x1a\n"
    from PIL import Image
    import io
    sizes = {Image.open(io.BytesIO(c.get(f"/api/results/poly-uka/Sigma/{l['id']}/tile.png").data)).size for l in sig["liners"]}
    assert len(sizes) == 1
    # display orientation: turning a liner twice brings it back; design-wide turn is saved
    from liner_wear import gallery
    assert gallery.compose("rot180", "rot180") == "" and gallery.compose("fliplr", "flipud") == "rot180"
    rid = sig["liners"][0]["id"]
    assert c.post(f"/api/results/poly-uka/Sigma/{rid}/orient", json={"turn": "rot180"}).get_json()["display_orient"] == "rot180"
    assert c.post(f"/api/results/poly-uka/Sigma/{rid}/orient", json={"turn": "rot180"}).get_json()["display_orient"] == ""
    before = gallery.design_orient("poly-uka", "Sigma")
    c.post("/api/implants/poly-uka/Sigma/orient", json={"turn": "rot180"})
    assert gallery.design_orient("poly-uka", "Sigma") == gallery.compose(before, "rot180")
    assert c.get(f"/api/results/poly-uka/Sigma/{rid}/tile.png?anat=0").status_code == 200
