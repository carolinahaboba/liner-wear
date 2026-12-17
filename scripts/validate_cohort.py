#!/usr/bin/env python3
"""Full validation of a design's reference surface on a cohort folder, and
rebuild of references/<design>.json from it.

  python scripts/validate_cohort.py FOLDER --design ZUK [--exclude CASE-017 ...] [--out validation_ZUK]

  0. exclusions fixed BEFORE any wear result: side unknown, outline cropped
     (outline fit > 0.9 mm), names given with --exclude
  1. split    20% of the liners locked away as a test set (fixed random seed)
  2. develop  leave-one-out on the other 80% for every template variant
              (size model x polynomial order 2-5); pick the simplest variant
              within 5% of the best median error
  3. test     template from all development liners applied once to the test set
              (+ a known 150 um scar added to check volume recovery)
  4. final    wear of every liner against a template built WITHOUT it; range
              over variants within 25% of the chosen one's error
Writes <out>/{<design>_validation.png, <design>_wear_maps.png,
<design>_template.png, wear_volumes.csv} and references/<design>.json.
Takes ~30-60 min for 25 liners.
"""
import argparse, csv, glob, sys
from pathlib import Path
import numpy as np
import matplotlib
matplotlib.use("Agg"); import matplotlib.pyplot as plt
from liner_wear import core as lt, reference
from liner_wear.measure import OUTLINE_MAX_MM

MODELS = ("similar", "outline", "fixed")
ORDERS = (2, 3, 4, 5)
SEED = 20261217
TEST_FRAC = 0.2
SCAR = dict(depth=0.15, a=5.0, b=7.0)
def scar_depth(q, centre):
    u = ((q[:, 0] - centre[0]) / SCAR["a"]) ** 2 + ((q[:, 1] - centre[1]) / SCAR["b"]) ** 2
    return SCAR["depth"] * np.clip(1 - u, 0, None)


def measure(F, coef, k, inject=None):
    d = F.data[k]
    h0 = d["h"]
    if inject is not None:
        d["h"] = h0 - inject
    try:
        g, p, w, sig = F.place(coef, k)
        ref = g * (F.B[k] @ coef) + d["A"] @ p
        r = d["h"] - ref
    finally:
        d["h"] = h0
    keep = d["edge_dist"] > lt.EDGE_MM
    vol, area = lt.grid_volume(r, 3 * sig, keep)
    return dict(sig=sig, g=g, w=w, r=r, ref=ref, vol=vol, area=area,
                maxd=float(-r[keep].min()), thr=3 * sig, unworn=float(w.mean()))


def injection(F, coef, k, centre, base):
    inj = scar_depth(F.data[k]["q"], centre)
    true = float(inj[F.data[k]["edge_dist"] > lt.EDGE_MM].sum() * lt.CELL ** 2)
    m = measure(F, coef, k, inj)
    shift = (m["ref"] - base["ref"]) * 1e3
    return dict(true=true, recovered=m["vol"] - base["vol"], ref_shift_um=float(np.sqrt(np.mean(shift ** 2))))



def run(grids, poses, ref, EXCLUDE):
    if True:
        data = lt.clip_to_outline(lt.prepare(grids, poses), ref)
        names = list(data)
        excl = [k for k in names if k in EXCLUDE]
        elig = [k for k in names if k not in excl]
        rng = np.random.default_rng(SEED)
        n_test = int(round(TEST_FRAC * len(elig)))
        test = sorted(rng.choice(elig, n_test, replace=False).tolist())
        dev = [k for k in elig if k not in test]
        print(f"\n=== {len(elig)} eligible -> {len(dev)} development, {len(test)} locked test: {[t[:8] for t in test]}", flush=True)
        rim = {k: ref.dist_at(data[k]["q"]) < lt.RIM_MM for k in names}
        ys, xs = np.nonzero(ref.mask); centre = np.array([ref.ax[xs].mean(), ref.ax[ys].mean()])

        # ---- 2. development: LOO per variant
        fitters, devres = {}, {}
        for m in MODELS:
            for o in ORDERS:
                F = lt.Fitter(data, o, m, rim); fitters[(m, o)] = F
                sigs = []
                for k in dev:
                    Ti, _ = F.fit([j for j in dev if j != k])
                    sigs.append(F.place(Ti.coef, k)[3])
                sigs = np.array(sigs) * 1e3
                devres[(m, o)] = sigs
                print(f"  dev LOO {m:8s} order {o}: median {np.median(sigs):5.1f} um  p90 {np.percentile(sigs, 90):5.1f} um", flush=True)
        best = min(np.median(v) for v in devres.values())
        ok = [c for c in devres if np.median(devres[c]) <= 1.05 * best]
        choice = min(ok, key=lambda c: (c[1], np.percentile(devres[c], 90)))
        cmed = np.median(devres[choice])
        variants = [c for c in devres if np.median(devres[c]) <= 1.25 * cmed]
        print(f"  CHOSEN {choice}  (dev median {cmed:.1f} um); sensitivity variants {variants}", flush=True)

        # ---- 3. locked test
        F = fitters[choice]
        Tdev, _ = F.fit(dev)
        testres = {}
        for k in test:
            base = measure(F, Tdev.coef, k)
            inj = injection(F, Tdev.coef, k, centre, base)
            testres[k] = dict(sig_um=base["sig"] * 1e3, g=base["g"], unworn=base["unworn"], **inj)
            print(f"  TEST {k[:9]} ref error {base['sig']*1e3:5.1f} um  depth factor {base['g']:.2f}  "
                  f"scar {inj['true']:.2f} mm3 -> recovered {inj['recovered']:.2f} mm3 (ref moved {inj['ref_shift_um']:.1f} um)", flush=True)

        # ---- 4. final: LOO over all eligible, excluded vs full template
        final = {}
        Tfull = {}
        for c in variants:
            Fc = fitters[c]
            Tf, info = Fc.fit(elig); Tfull[c] = (Tf, info)
            for k in names:
                coef = Tf.coef if k in excl else Fc.fit([j for j in elig if j != k])[0].coef
                res = measure(Fc, coef, k)
                if c == choice:
                    res["inj"] = injection(Fc, coef, k, centre, res)
                final[(c, k)] = res
            print(f"  final {c} done", flush=True)
        return dict(names=names, excl=excl, elig=elig, dev=dev, test=test, devres=devres, choice=choice,
                      variants=variants, testres=testres, final=final, Tfull=Tfull, Tdev=Tdev, centre=centre)


def report(dn, grids, poses, ref, R0, EXCLUDE, OUT):
    short = lambda k: k.split('-' + dn)[0]
    rows = []
    summary = {}
    if True:
        data = lt.clip_to_outline(lt.prepare(grids, poses), ref)
        R = R0; c = R["choice"]; names = R["names"]
        xs = ref.ax; X, Y = np.meshgrid(xs, xs); Q = np.c_[X.ravel(), Y.ravel()]

        # ---- template
        Tf = R["Tfull"][c][0]
        H = Tf.height(Q, 1.0).reshape(X.shape); H[~ref.mask] = np.nan; H -= np.nanmax(H)
        fig, ax = plt.subplots(figsize=(7, 8))
        im = ax.imshow(H, origin="lower", extent=[xs[0], xs[-1], xs[0], xs[-1]], cmap="viridis")
        cs = ax.contour(X, Y, H, levels=np.arange(-3, 0.01, 0.25), colors="w", linewidths=0.6); ax.clabel(cs, fmt="%.2f", fontsize=7)
        ax.contour(X, Y, ref.mask, levels=[0.5], colors="k", linewidths=1.5)
        ax.set_xlim(-18, 18); ax.set_ylim(-23, 23); ax.set_aspect("equal")
        fig.colorbar(im, ax=ax, shrink=0.7, label="height below the highest point (mm)")
        ax.set_title(f"{dn} reference surface ('never used')\norder {c[1]}, '{c[0]}' size model, built from {len(R['elig'])} liners")
        fig.savefig(OUT / f"{dn}_template.png", dpi=110); plt.close(fig)

        # ---- wear maps (final, LOO)
        n = len(names); ncol = 6; nrow = int(np.ceil(n / ncol))
        fig, axs = plt.subplots(nrow, ncol, figsize=(5.2 * ncol, 5.0 * nrow)); axs = axs.ravel()
        for ax, k in zip(axs, names):
            F = R["final"][(c, k)]; q = data[k]["q"]
            dep = -F["r"] * 1e3
            edge = data[k]["edge_dist"] <= lt.EDGE_MM
            sc = ax.scatter(q[~edge, 0], q[~edge, 1], c=dep[~edge], s=1.0, cmap="RdBu_r", vmin=-500, vmax=500, rasterized=True)
            ax.scatter(q[edge, 0], q[edge, 1], c="0.75", s=0.6, rasterized=True)
            ax.contour(xs, xs, ref.mask, levels=[0.5], colors="k", linewidths=0.8)
            vols = [R["final"][(v, k)]["vol"] for v in R["variants"]]
            role = "EXCLUDED: " + EXCLUDE[k] if k in R["excl"] \
                else ("TEST" if k in R["test"] else "dev")
            ax.set_title(f"{short(k)}  [{role}]\n{F['vol']:.1f} mm³ (range {min(vols):.1f}–{max(vols):.1f}) · max {F['maxd']*1e3:.0f} µm\n"
                         f"ref. error {F['sig']*1e3:.0f} µm · depth factor {F['g']:.2f}", fontsize=8.5,
                         color="tab:red" if k in R["excl"] else ("tab:purple" if k in R["test"] else "k"))
            ax.set_xlim(-20, 20); ax.set_ylim(-23, 23); ax.set_aspect("equal"); ax.set_xticks([]); ax.set_yticks([])
            rows.append(dict(design=dn, liner=k, role="excluded" if k in R["excl"] else ("test" if k in R["test"] else "development"),
                             model=c[0], order=c[1], ref_error_um=round(F["sig"] * 1e3, 1), depth_factor=round(F["g"], 3),
                             unworn_fraction=round(F["unworn"], 3), threshold_um=round(F["thr"] * 1e3, 1),
                             volume_mm3=round(F["vol"], 2), worn_area_mm2=round(F["area"], 1), max_depth_um=round(F["maxd"] * 1e3),
                             volume_min_mm3=round(min(vols), 2), volume_max_mm3=round(max(vols), 2),
                             scar_true_mm3=round(F["inj"]["true"], 2), scar_recovered_mm3=round(F["inj"]["recovered"], 2)))
        for ax in axs[n:]: ax.axis("off")
        fig.colorbar(sc, ax=axs.tolist(), shrink=0.4, label="depth below reference (µm): red = material missing")
        fig.suptitle(f"{dn}: each liner vs a reference built WITHOUT it (order {c[1]}, '{c[0]}'). Grey = 1 mm scan edge, not counted. "
                     f"Purple = locked test liner", fontsize=12)
        fig.savefig(OUT / f"{dn}_wear_maps.png", dpi=75); plt.close(fig)

        # ---- validation figure
        fig, axs = plt.subplots(1, 3, figsize=(19, 5.6), gridspec_kw=dict(width_ratios=[1.6, 1, 1]))
        ax = axs[0]
        keys = sorted(R["devres"], key=lambda v: (lt.SIZE_MODELS.index(v[0]), v[1]))
        ax.boxplot([R["devres"][v] for v in keys], showfliers=True)
        ax.set_xticks(range(1, len(keys) + 1), [f"{m}\n{o}" for m, o in keys], fontsize=8)
        ax.set_ylabel("leave-one-out reference error (µm)")
        ax.axvline(keys.index(c) + 1, color="tab:green", lw=8, alpha=0.2)
        ax.set_title(f"1. Model choice on {len(R['dev'])} development liners (green = chosen)")
        ax.set_ylim(0, np.percentile(np.concatenate(list(R["devres"].values())), 98) * 1.1)
        ax = axs[1]
        t = R["testres"]; dv = R["devres"][c]
        ax.scatter(np.zeros(len(dv)) + np.random.default_rng(0).uniform(-.1, .1, len(dv)), dv, c="0.5", label="development (LOO)")
        ax.scatter(np.ones(len(t)), [v["sig_um"] for v in t.values()], c="tab:purple", s=50, label="locked test")
        for k, v in t.items(): ax.annotate(short(k), (1.05, v["sig_um"]), fontsize=8)
        ax.set_xticks([0, 1], ["development\n(leave-one-out)", "locked test\n(seen once)"]); ax.set_xlim(-.5, 1.8)
        ax.set_ylabel("reference error (µm)"); ax.set_title("2. Chosen model on unseen liners"); ax.legend(fontsize=8)
        ax = axs[2]
        inj = [(rr["scar_true_mm3"], rr["scar_recovered_mm3"], rr["role"]) for rr in rows if rr["design"] == dn]
        for role, col in (("development", "0.5"), ("test", "tab:purple"), ("excluded", "tab:red")):
            v = np.array([(a, b) for a, b, r in inj if r == role])
            if len(v): ax.scatter(v[:, 0], v[:, 1], c=col, label=role)
        lim = max(max(a for a, *_ in inj), max(b for _, b, _ in inj)) * 1.15
        ax.plot([0, lim], [0, lim], "k--", lw=0.8); ax.set_xlim(0, lim); ax.set_ylim(0, lim)
        ax.set_xlabel("injected scar volume (mm³)"); ax.set_ylabel("measured extra volume (mm³)")
        rec = np.array([b / a for a, b, _ in inj])
        ax.set_title(f"3. Known 150 µm scar added: recovered {np.median(rec)*100:.0f}% (median)"); ax.legend(fontsize=8)
        fig.suptitle(f"{dn}: validation", fontsize=13); fig.tight_layout()
        fig.savefig(OUT / f"{dn}_validation.png", dpi=90); plt.close(fig)
        summary[dn] = dict(choice=c, dev_median=float(np.median(dv)), dev_p90=float(np.percentile(dv, 90)),
                           test=[round(v["sig_um"], 1) for v in t.values()], test_names=[short(k) for k in t],
                           inj_rec_median=float(np.median(rec)), inj_rec_range=(float(rec.min()), float(rec.max())), variants=R["variants"])
    with open(OUT / "wear_volumes.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)


def main():
    p = argparse.ArgumentParser(); p.add_argument("folder"); p.add_argument("--design", required=True)
    p.add_argument("--exclude", nargs="*", default=[]); p.add_argument("--out", default=None)
    a = p.parse_args()
    OUT = Path(a.out or f"validation_{a.design}"); OUT.mkdir(parents=True, exist_ok=True)
    files = sorted(glob.glob(str(Path(a.folder) / "*.redx")))
    files = [f for f in files if not Path(f).name.startswith(tuple(a.exclude))]
    grids = []
    for f in files:
        grids.append(lt.grid_scan(f)); print("  gridded", grids[-1]["name"], flush=True)
    poses, ref, costs, s_ref, mt = lt.align_outlines(grids)
    EXCLUDE = {g["name"]: "side unknown" for g in grids if g["side"] is None}
    EXCLUDE.update({g["name"]: f"outline fit {costs[g['name']]:.2f} mm" for g in grids
                    if g["side"] is not None and costs[g["name"]] > OUTLINE_MAX_MM})
    for k, v in EXCLUDE.items():
        print(f"  EXCLUDED {k}: {v}")
    d = a.design
    R = run(grids, poses, ref, EXCLUDE)
    report(d, grids, poses, ref, R, EXCLUDE, OUT)
    c = R["choice"]; Tf = R["Tfull"][c][0]
    gains = [R["final"][(c, k)]["g"] for k in R["elig"]]
    dev = R["devres"][c]; test = [v["sig_um"] for v in R["testres"].values()]
    rec = [R["final"][(c, k)]["inj"]["recovered"] / R["final"][(c, k)]["inj"]["true"] for k in R["names"]]
    val = dict(method="20% locked test set; model chosen by leave-one-out on the other 80%; wear by leave-one-out",
               dev_n=len(R["dev"]), dev_median_um=round(float(np.median(dev)), 1), dev_p90_um=round(float(np.percentile(dev, 90)), 1),
               test_n=len(test), test_um=[round(float(t), 1) for t in test],
               injected_scar_recovery_median=round(float(np.median(rec)), 3),
               injected_scar_recovery_range=[round(float(min(rec)), 3), round(float(max(rec)), 3)],
               summary=f"median {np.median(dev):.0f} um (LOO), test {min(test):.0f}-{max(test):.0f} um")
    vols = [R["final"][(c, k)]["vol"] for k in R["elig"]]
    cohort = dict(n_liners=len(R["elig"]), depth_factor_range=[round(float(min(gains)), 3), round(float(max(gains)), 3)],
                  volume_range_mm3=[round(float(min(vols)), 1), round(float(max(vols)), 1)])
    reference.save(reference.REF_DIR / f"{d}.json", d, Tf, ref, s_ref, cohort, val)
    print("saved", reference.REF_DIR / f"{d}.json")


if __name__ == "__main__":
    main()
