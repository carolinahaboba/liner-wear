"""liner-wear command line.

  liner-wear measure SCAN.redx [SCAN2.redx ...] --design ZUK [--side L] [--out results] [--show]
  liner-wear show RESULT_DIR                     3D view of a measured liner
  liner-wear reference [ZUK Sigma]               3D view of reference surfaces
  liner-wear build FOLDER --design ZUK            rebuild a reference from a cohort folder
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
    a = p.parse_args(argv)
    a.func(a)


if __name__ == "__main__":
    main()
