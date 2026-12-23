# liner-wear

Wear of unicompartmental knee (UKA) tibial liners, measured from RedLux `.redx`
surface scans against a **population reference surface**: an estimate of the
never-used articular surface of each design, built from many retrieved liners.

Retrieved liners rarely have enough unworn surface around the wear scar for a
per-liner fit. In that case a polynomial fitted to the remaining unworn patches
can only extrapolate across the scar. Here the shape of the surface comes from
the whole cohort instead. Each new liner contributes only how the reference
sits on it: a depth factor from its outer 5 mm band, plus tilt and offset.

## Lab app (browser)

**Start the app.** You need git and Python 3.10 or newer.

```bash
git clone https://github.com/carolinahaboba/liner-wear.git
```

Then double-click **`start.command`** (Mac) or **`start.bat`** (Windows). Each start
pulls the latest code, installs what is needed the first time, and opens
http://127.0.0.1:8050 in the browser. The app runs only on that computer
(127.0.0.1), because the data are patient scans.

**Using it**

- **Sections.** Each implant family has its own section. *Poly UKA* has a ZUK and a Sigma tab.
- **Measure.** Drop one or more `.redx` files. The design is detected from the file name and the outline, and the side comes from the file name; both can be overridden.
- **Result page:**
  - volume, max depth, worn area, reference error and depth factor;
  - warnings, if any;
  - the **sensor intensity** image (greyscale, as in RedLux) next to the **wear map**, zooming together;
  - an overlay view and a depth-contour view (100 µm steps);
  - flip/rotate controls, the 3D window, and PNG/VTP downloads.
- **Learning.** A liner measured with no warnings is added to the design's
  reference cohort, and the reference is rebuilt in the background. The
  rebuilt reference replaces the current one only if its leave-one-out error is
  not worse (×1.10 + 2 µm, set in Settings). Every reference has a version
  (v1, v2, …), and every result records the version it was measured with.
  Older results can be measured again with the current reference.
  - A liner with warnings is never added automatically, but can be added by hand.
  - The same scan file is never added twice.
  - Liners can be excluded from the cohort in the *Reference cohort* table.
- **Shared database.** All of this is kept in the data folder (`data/` by default, never in
  git). In *Settings*, point every lab computer to the same folder on a shared
  drive, so everyone sees the same cohorts, results and references. A
  rebuild locks the folder, so two computers can't rebuild at once.

**Seeding the database** (done once):

```bash
.venv/bin/python -m liner_wear.cli import-cohort "path/to/ZUK front" --design ZUK --exclude "CASE-017=reason"
```

This stores only the gridded scans (≈100 KB each) and a leave-one-out baseline.

## Install (command line only)

```bash
python3 -m venv .venv
.venv/bin/pip install -e .
```

## Measure a new liner (command line)

A new liner is a retrieved liner scanned with RedLux (`.redx`) that is measured against
its design's reference; it does not change the reference.

```bash
.venv/bin/liner-wear measure CASE-001-L-ZUK-front.redx --design ZUK --show
.venv/bin/liner-wear measure "path/to/new scans/" --design Sigma          # a whole folder
.venv/bin/liner-wear show results/<scan name>                              # reopen the 3D view
```

Results go to `results/<scan name>/` and one row per liner to `results/wear_results.csv`
(columns and warning flags: [runbook](docs/RUNBOOK.md#measure-a-new-liner-command-line)).

## Borders and cutting

*Fit to outline* clips the view to the design outline and fills scan gaps (display only).
*Cut regions* removes drawn areas, or keeps only them, and measures the liner again.

## Two-body vs third-body wear (pits)

Pits (small craters from embedded particles) are found under a rolling-ball surface, measured
one by one and shown in purple; they can be edited on the page.

## All liners at a glance (gallery)

Every liner of a design as a tile in the same frame: intensity, wear map, pits and outline.

## Group comparison (designs side by side)

Designs side by side: pits, total, two-body and third-body wear per liner, with dot plots and CSV export.

## Reference surfaces

`.venv/bin/liner-wear reference` shows them in 3D. Leave-one-out error: 23 µm (ZUK, 25 liners),
31 µm (Sigma, 14 liners); the files hold coefficients and statistics only, no scan data.

## Adding liners to a reference

`.venv/bin/python scripts/validate_cohort.py "path/to/ZUK front" --design ZUK` repeats the
full validation and replaces the reference (30–60 min).

## Method notes

Depth = reference − scan on a 0.25 mm grid; the reference is a robust upper-envelope fit, so
worn points are rejected. Full notes: [runbook](docs/RUNBOOK.md).

## Tests

```bash
.venv/bin/pip install -e ".[test]" && .venv/bin/pytest
```

The tests use synthetic liners generated from the reference surfaces, with a
known scar on left and right liners. No patient data is needed, so they run in
GitHub Actions on every push.

## Data

Never commit scans: `.gitignore` blocks `*.redx`, `*.red`, `results/` and `validation_*/`.
