# Research

Evidence for the LOTUS security analysis and evaluation: adversary simulations that run against the
real domain engine and Groth16 prover (`redteam/`), and a reproducible synthetic evaluation of
recall notification accuracy (`evaluation/`, Python).

Terms used below: a commitment is the one-way fingerprint of a patient's secret that a dispense
records. A Groth16 proof is the zero-knowledge proof a patient's phone makes to show that one of a
lot's commitments is theirs without saying which; its nullifier is a one-time tag that lets the
ledger refuse a second answer from the same patient. A KS (Kolmogorov–Smirnov) test checks whether
two samples could come from the same distribution.

## Run

```bash
python3 -m venv research/evaluation/.venv                                  # once
research/evaluation/.venv/bin/pip install -r research/evaluation/requirements.txt
npm run research
```

Python tests and mutation testing are separate from `npm run research`; see
[`evaluation/MUTATION.md`](evaluation/MUTATION.md).

`npm run research` runs the red team, the evaluation, the byte-for-byte dataset check and the
figures, in that order, and stops at the first failure. It takes a few seconds. Each part can also
run on its own:

```bash
npm start -w research/redteam                 # red team only
npm run typecheck -w research/redteam
research/evaluation/.venv/bin/python research/evaluation/evaluate.py
research/evaluation/.venv/bin/python research/evaluation/manifest.py verify
research/evaluation/.venv/bin/python research/evaluation/figures.py
research/evaluation/.venv/bin/python research/evaluation/openfda.py --limit 50   # needs network
```

## Red team (`redteam/`)

TypeScript, run directly by Node. Every simulation is deterministic: random draws come from a
seeded generator and patient secrets are derived from fixed labels. A5 and A6 share one in-memory
ledger driven only through `execute` from `@lotus/domain`, the same engine the Fabric chaincode
runs: a manufacturer → distributor → pharmacy chain, four dispenses of one lot (two to the same
patient), then a recall.

| ID  | Attack                                       | What is measured                                                                                                                                                                    |
| --- | -------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A1  | Link two dispenses of one patient            | Hamming distances of same-patient vs different-patient commitment pairs (2,000 each): KS test and the best threshold classifier's accuracy.                                         |
| A2  | Timing correlation at the counter            | Anonymity set when an observer matches a counter visit to dispense transactions committed within ±30 s, for 4/20/60 dispenses per hour and immediate, 15-minute or hourly batching. |
| A3  | Rare drug in a small region                  | Share of region cells that would expose ≤ 2 patients, and whether `regionalRelease` hides every cell under 5 without leaving one recoverable by subtraction.                        |
| A4  | Pharmacy and prescriber pool guardian shares | Whether the two professionals can reconstruct the 2-of-3 secret with default guardians, and with a family guardian instead.                                                         |
| A5  | One patient files many reports               | Real Groth16 report proofs for both of the attacker's dispenses plus a replay, submitted through the relay; a second patient's report is the control.                               |
| A6  | Regulator view leaks a patient identifier    | Every field of the regulator snapshot and public feed, checked for identifying names, known secrets and nullifiers, and commitments outside the public leaves.                      |

Outputs, in `test-results/redteam/` (ignored by git):

- `results.json`: one object per attack with `outcome`, `finding` (one sentence), `scenario`,
  raw `metrics` and `durationMs`.
- `REPORT.md`: the same as a table plus each attack's metrics.

Outcomes: `resisted` (the attack fails), `mitigated` (a LOTUS control removes it),
`residual-risk` (it partly works; the metrics say how much), `trust-boundary` (it needs parties LOTUS
trusts to collude). `leak` or `investigate` make the run exit non-zero.

## Evaluation (`evaluation/`)

| Script             | What it does                                                                                                                                                  |
| ------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `cohort.py`        | Synthetic cohort: 10,000 patients, 1–6 dispenses each over 40 drugs × 6 lots, with ~15% of records lacking drug-level linkage. Seeded.                        |
| `evaluate.py`      | Precision and sensitivity of three notification methods over 30 lot recalls, injecting lost keys (0–20%) and misrecorded lots (0–2%).                         |
| `manifest.py`      | `verify` regenerates the cohort and results and compares SHA-256 hashes with `MANIFEST.json`; `write` records them after a generator changes.                 |
| `figures.py`       | Writes `docs/figures/accuracy.png` and `docs/figures/timing_attack.png` (the latter from the red-team A2 results).                                            |
| `openfda.py`       | Pulls real recall events and NDC identities from openFDA; with `--replace-web-sample` it also replaces the sample in `apps/web/src/data/fda-replay.json`.     |
| `fetch_reports.py` | Downloads the public recall and dispensing reports into `real-world-reports/`.                                                                                |
| `real_world.py`    | Computes recall depth, lots per recall, anonymity by lot size and timing at real pharmacy volumes. See [`real-world-reports/`](real-world-reports/README.md). |

The methods compared:

- **Drug-code matching (status quo):** alert everyone whose linked record shows the recalled
  drug, any lot.
- **LOTUS:** a patient is alerted when their device matches a commitment on the recalled lot. It
  misses patients who lost their key and were not restored by guardians (80% are), and patients
  whose dispense was scanned against the wrong lot.
- **LOTUS + existing recall channels:** LOTUS alongside today's notices, which still reach linked
  patients; only LOTUS alerts count toward precision.

`evaluate.py` prints precision and sensitivity for each combination and writes
`evaluation/data/out/eval.csv` and `scaling.csv` (1k, 10k and 100k patients). Precision is the
share of alerts that reach an affected patient; sensitivity is the share of affected patients
reached. In `accuracy.png` the sensitivity panel starts at 80% to show the gaps between methods;
the precision panel starts at zero.
