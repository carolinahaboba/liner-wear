"""liner-wear command line.

  liner-wear measure SCAN.redx [SCAN2.redx ...] --design ZUK [--side L] [--out results] [--show]
  liner-wear show RESULT_DIR                     3D view of a measured liner
  liner-wear reference [ZUK Sigma]               3D view of reference surfaces
  liner-wear build FOLDER --design ZUK            rebuild a reference from a cohort folder
  liner-wear app                                 lab web app in the browser
  liner-wear import-cohort FOLDER --design ZUK    register scans as reference cohort liners (app database)
"""
import argparse
import glob
import sys
from pathlib import Path


def _measure(a):
    from . import measure, reference, view
    ref = reference.load(a.design)
    files = [f for p in a.scans for f in (sorted(glob.glob(str(Path(p) / "*.redx"))) if Path(p).is_dir() else [p])]
    if not files:
        sys.exit("no .redx files found")
    last = None
    for f in files:
        res = measure.measure(f, ref, a.side)
        od = measure.save(res, a.out)
        s = measure.summary(res)
        print(f"{s['name']}: {s['volume_mm3']:.2f} mm3, max depth {s['max_depth_um']:.0f} um, "
              f"worn area {s['worn_area_mm2']:.1f} mm2 | reference error {s['ref_error_um']:.0f} um, "
              f"depth factor {s['depth_factor']:.2f} -> {od}")
        for fl in res["flags"]:
            print("   FLAG:", fl)
        last = od
    print(f"results appended to {Path(a.out) / 'wear_results.csv'}")
    if a.show and last is not None:
        view.view_result(last)


def _show(a):
    from . import view
    view.view_result(a.result_dir, screenshot=a.screenshot)


def _reference(a):
    from . import view
    view.view_references(a.designs or None, screenshot=a.screenshot)


def _build(a):
    from . import build
    build.build(a.folder, a.design, order=a.order, model=a.model, exclude=a.exclude, out=a.out, loo=not a.no_loo)


def _app(a):
    from .web import app
    app.run(port=a.port, open_browser=not a.no_browser)


def _import(a):
    from . import service, store
    excl = dict(x.split("=", 1) if "=" in x else (x, "excluded by hand") for x in a.exclude)
    n = service.import_folder(a.implant, a.design, a.folder, excl)
    print(f"{n} liners registered in {store.design_dir(a.implant, a.design)}")
    if not a.no_baseline:
        print("leave-one-out baseline of the current reference (a few minutes)...")
        rec = service.rebuild(a.implant, a.design, mode="never")
        print(f"baseline: leave-one-out median {rec['loo_median_um']} um over {rec['n_used']} liners")


def main(argv=None):
    p = argparse.ArgumentParser(prog="liner-wear", description="UKA liner wear against a population reference surface")
    sub = p.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("measure", help="measure wear of one or more scans (files or folders)")
    m.add_argument("scans", nargs="+")
    m.add_argument("--design", required=True, help="reference name (references/<design>.json) or path to a .json")
    m.add_argument("--side", choices=["L", "R", "l", "r"], help="override the side read from the file name")
    m.add_argument("--out", default="results")
    m.add_argument("--show", action="store_true", help="open a 3D window for the (last) liner")
    m.set_defaults(func=_measure)
    s = sub.add_parser("show", help="3D view of a measured liner")
    s.add_argument("result_dir"); s.add_argument("--screenshot")
    s.set_defaults(func=_show)
    r = sub.add_parser("reference", help="3D view of reference surfaces")
    r.add_argument("designs", nargs="*"); r.add_argument("--screenshot")
    r.set_defaults(func=_reference)
    b = sub.add_parser("build", help="build a reference surface from a folder of scans of one design")
    b.add_argument("folder"); b.add_argument("--design", required=True)
    b.add_argument("--order", type=int, default=None); b.add_argument("--model", default=None, choices=["similar", "outline", "fixed"])
    b.add_argument("--exclude", nargs="*", default=[], help="file name prefixes to leave out")
    b.add_argument("--out", default=None, help="output .json (default references/<design>.json)")
    b.add_argument("--no-loo", action="store_true", help="skip the leave-one-out error estimate (fast)")
    b.set_defaults(func=_build)
    w = sub.add_parser("app", help="start the lab web app")
    w.add_argument("--port", type=int, default=8050); w.add_argument("--no-browser", action="store_true")
    w.set_defaults(func=_app)
    im = sub.add_parser("import-cohort", help="register a folder of scans as reference cohort liners")
    im.add_argument("folder"); im.add_argument("--design", required=True); im.add_argument("--implant", default="poly-uka")
    im.add_argument("--exclude", nargs="*", default=[], help='name prefixes to register as excluded, optionally "PREFIX=reason"')
    im.add_argument("--no-baseline", action="store_true", help="skip the leave-one-out baseline")
    im.set_defaults(func=_import)
    a = p.parse_args(argv)
    a.func(a)


if __name__ == "__main__":
    main()
