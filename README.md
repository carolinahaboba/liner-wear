# liner-wear

[![tests](https://github.com/carolinahaboba/liner-wear/actions/workflows/tests.yml/badge.svg)](https://github.com/carolinahaboba/liner-wear/actions/workflows/tests.yml)
[![licence: MIT](https://img.shields.io/badge/licence-MIT-green)](LICENSE)
![python](https://img.shields.io/badge/python-3.10%2B-blue)

**Wear of unicompartmental knee (UKA) tibial liners from RedLux surface scans.**

Each liner is measured against a **population reference surface**: an estimate of the
never-used articular surface of its design, built from many retrieved liners. Retrieved
liners rarely keep enough unworn surface for a per-liner fit, so the shape comes from the
whole cohort, and each liner contributes only how the reference sits on it (a depth factor
from its outer 5 mm band, plus tilt and offset). Wear is split into the two-body wear scar
and third-body pits, and a local lab app measures, maps and compares liners.

## Validation

* Reference surfaces chosen by leave-one-out on 80% of the liners, then applied once to a
  locked 20% test set: median leave-one-out error 23 µm (ZUK, 25 liners) and 31 µm (Sigma,
  14 liners).
* A 150 µm scar of known volume added to every liner is measured back with a median
  recovery of 100% (ZUK) and 104% (Sigma).
* Pit volume on synthetic maps with known pits: recovered within about 5%.

## Requirements

* Python ≥ 3.10 and git
* RedLux `.redx` scans of the liners

## Usage

```bash
git clone https://github.com/carolinahaboba/liner-wear.git
```
Lab app: double-click `start.command` (Mac) or `start.bat` (Windows); it opens
http://127.0.0.1:8050 and runs only on that computer.

Command line:
```bash
python3 -m venv .venv
.venv/bin/pip install -e .
.venv/bin/liner-wear measure CASE-001-L-ZUK-front.redx --design ZUK --show
.venv/bin/liner-wear measure "path/to/new scans/" --design Sigma
.venv/bin/liner-wear reference
```

## Documentation

* [docs/RUNBOOK.md](docs/RUNBOOK.md): step-by-step procedure, the lab app, every command,
  output columns and warning flags, pits, gallery, group comparison, reference surfaces, tests.

## Related repositories

* [Patellofemoral-Joint-FEA](https://github.com/carolinahaboba/Patellofemoral-Joint-FEA):
  automated patient-specific finite element models of the patellofemoral joint.
* [TKA-wear-simulation-FEA](https://github.com/carolinahaboba/TKA-wear-simulation-FEA):
  finite element wear simulation of total knee replacement inserts (ISO 14243-1).

## Patient data

This repository contains code only. `.gitignore` blocks `*.redx`, `*.red`, `results/` and
`validation_*/`; the reference files hold coefficients and statistics only, no scan data.

## Licence

MIT, see [LICENSE](LICENSE).

## Contact

Errors, questions or suggestions: Carolina Haboba, carolina.haboba@hotmail.com, or open an
*Issue* on GitHub. Please do not send patient scans unless this has been agreed.
