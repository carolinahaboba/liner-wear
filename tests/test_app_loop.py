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
