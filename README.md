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

```bash
.venv/bin/liner-wear measure CASE-001-L-ZUK-front.redx --design ZUK --show
.venv/bin/liner-wear measure "path/to/new scans/" --design Sigma          # a whole folder
```

- **Side.** The side (L/R) is read from the file name, as in `-L-` or `258R-`; give
  `--side L` to override it. Left liners are mirrored onto the right-side
  reference.
- **Output.** Results go to `results/<scan name>/`:
  - `summary.json`
  - `wear_map.png`
  - `wear.vtp`: the scan with depth per vertex
  - `reference.vtp`: the reference placed on the liner

  One row per liner is also appended to `results/wear_results.csv`.
- **View.** `liner-wear show results/<scan name>` reopens the 3D view. Press `t` to
  show or hide the reference.

**What is reported**

| column | meaning |
|---|---|
| `volume_mm3` | material missing below the reference (wear + creep), summed over cells deeper than `threshold_um`; a 1 mm band along the scan edge is not counted |
| `max_depth_um`, `worn_area_mm2` | deepest point; area of the counted cells |
| `ref_error_um` | how closely the reference matches the liner's unworn surface (robust, upper-envelope); `threshold_um` = 3 x this |
| `depth_factor` | dish depth of this liner relative to the reference (from the outer band) |
| `unworn_fraction` | share of the surface matched as unworn |
| `outline_fit_mm` | how well the scan outline matches the design outline |
| `flags` | warnings: see below |

**Flags.** Check these before using a number:
- **outline fit > 0.9 mm:** the scan is cropped or damaged, or the liner is not this design.
- **side label disagrees with the outline:** check the L/R in the file name.
- **reference error at its cap (75 µm):** the reference does not fit this liner well.
- **depth factor outside the cohort range:** an unusual dish depth, which may mean another size or design.

## Borders and cutting

- **Borders: fit to outline** cuts the view to the design's mean outline (placed on this liner) and fills
  scan gaps inside it by interpolation. It is display only; a second "outline" volume is shown for comparison.
- **✂ Cut regions**: click point by point around a region (click the first point or press Enter to close).
  Choose to remove what is *inside* the shapes or everything *outside* them (keep only the inside). The liner
  is measured again without those points; the full scan is kept and "Remove all cuts" undoes it. When keeping
  only the inside, keep the unworn rim inside the shape: the reference is fitted to it.

## Two-body vs third-body wear (pits)

Each result page splits the volume into the broad two-body wear scar and third-body pits: small,
round, localized craters left by embedded particles. Pits are shown in purple (2D, 3D and the saved PNG).

How pits are found (`liner_wear/pits.py`):

1. A paraboloid "rolling ball" (1.6 mm radius) is run under the depth map. It follows the broad, gently
   curved wear scar but cannot enter narrow, sharp craters, so it traces the two-body surface.
2. Candidates are spots more than *min pit depth* (default 30 µm, or 4× the scan noise if higher) below
   that surface. A candidate counts as a pit if it is compact (aspect ratio ≤ 2.5, solidity ≥ 0.6), between
   0.05 mm² and the *max diameter* (3 mm) in size, and away from the scan edge. Long scratches are rejected.
3. Each pit, widened by 0.25 mm to include its rim, is measured against the surface interpolated from the
   scar around it. Third-body = sum of the pits; two-body = total − third-body.
4. Each pit is marked **inside** or **outside the main wear scar**: inside when at least half of it lies in the
   largest connected area deeper than the liner's wear threshold (small gaps closed, holes filled). The page shows
   the count, volume and share of total wear for each.

On synthetic maps with known pits the total pit volume is recovered within about 5%. Shallow pits (below the
depth threshold) are missed, so check the purple regions against the intensity image. On the page you can:

- change *min pit depth*, *max diameter* and *min area*;
- **Click to remove** a false pit, or remove it from the table;
- **Draw to add** a pit point by point (its volume is measured the same way);
- restore removed pits, or reset to automatic detection.

These settings and edits are saved with the result.

## All liners at a glance (gallery)

**All liners: wear maps** (on the implant page and the group comparison) shows every measured liner as a tile:
sensor intensity with the wear map over it, pits in purple, and the design outline in black. All liners of a design are
drawn in the same frame: aligned on the design's mean outline with the pose found when measuring, scaled to the design's
median size, anterior up as in photos of the liners (checked against photos: in the packaged reference frames ZUK liners
are turned 180°, Sigma liners are not). Left liners are shown as left, or mirrored to right with "Left liners as left" off.
The outline alone cannot tell anterior from posterior on a nearly symmetric liner, so ⟲ on a tile turns that liner 180°,
and "Turn all" turns a whole design (saved in the data folder). Wear scale, overlay strength, pits, "Borders: fit to outline",
tile size and sorting (liner, total wear, pit wear, number of pits) apply to every tile. Click a tile to open that liner.

## Group comparison (designs side by side)

**Compare … : wear and pits** (on the implant page, next to the design tabs) opens one page per implant family
with its designs side by side. It uses every measured liner, counting only the newest measurement of each:

- a table of median (range) for pits per liner, total wear, third-body (pit) wear, two-body wear and the pits' share of
  the total, plus the total pit count and how many liners have at least one pit;
- dot plots (one dot per liner, bar at the median) for pits, total wear and pit wear; click a dot to open that liner;
- one table of liners per design. Untick a liner to leave it out of the numbers, or leave out all liners with
  warnings. These choices are remembered in the browser;
- **Download CSV** saves the summary and the per-liner values.

Pit numbers include any manual pit edits made on a liner's page.

## Reference surfaces

```bash
.venv/bin/liner-wear reference            # 3D window with all designs
```

Each `references/<design>.json` file holds only population-level numbers:
- polynomial coefficients
- the mean outline, as a bit mask
- fit settings
- validation statistics

It contains no scan data and no liner identifiers.

| design | model | liners | leave-one-out error (median) | locked test error |
|---|---|---|---|---|
| ZUK | order 2, 'similar' | 25 | 23 µm | 19–42 µm (5 liners) |
| Sigma | order 3, 'fixed' | 14 | 31 µm | 20–65 µm (3 liners) |

**Validation design:**
- 20% of the liners were locked away as a test set.
- The polynomial order and size model were chosen by leave-one-out on the other 80%.
- The chosen model was applied once to the test set.
- A 150 µm scar of known volume was added to every liner and measured back. The median recovery was 100% (ZUK) and 104% (Sigma).

## Adding liners to a reference

Put the new scans in the design's cohort folder and run:

```bash
.venv/bin/python scripts/validate_cohort.py "path/to/ZUK front" --design ZUK --exclude CASE-017 CASE-020
```

- **Runtime:** about 30–60 minutes.
- **Automatic exclusions:** scans with no side in the name, or an outline fit above 0.9 mm, are left out. Any names given with `--exclude` are left out too.
- **What it does:** it repeats the whole validation, writes figures and `wear_volumes.csv` to `validation_<design>/`, and replaces `references/<design>.json`.
- **Quicker option:** `liner-wear build FOLDER --design ZUK` rebuilds with the current model settings and only a leave-one-out check.

## Method notes

- **Scan frame.** Heights run along the scan's outward normal, towards the scanner. They are put on a 0.25 mm grid. RedLux's default intensity filter (1–4095) is applied.
- **Robust fit.** Wear and creep only remove material, so the unworn surface is the *upper envelope*. Points more than 2.5σ below the model are rejected as worn. σ is estimated from the points above the model and capped at 75 µm.
- **Sign.** depth = reference − scan. Positive means material is missing.

## Tests

```bash
.venv/bin/pip install -e ".[test]" && .venv/bin/pytest
```

The tests use synthetic liners generated from the reference surfaces, with a
known scar on left and right liners. No patient data is needed, so they run in
GitHub Actions on every push.

## Data

Never commit scans. `.gitignore` blocks `*.redx`, `*.red`, `results/` and
`validation_*/`.
