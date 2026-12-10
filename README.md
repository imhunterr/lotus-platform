# LOTUS

**Lot-Oriented Traceability for Unlinkable Subjects.** Medicine you can trace. Recalls that find you, privately.

LOTUS follows every medicine lot from manufacturer to pharmacy on a shared Hyperledger Fabric ledger. Each dispense records only an opaque commitment. When a regulator recalls a lot, the patient's own browser works out whether they are affected, and nothing about them leaves the device. Patients can then acknowledge the recall or report a side effect anonymously with a zero-knowledge proof that the chaincode verifies.

## How it works

```
Manufacturer ──▶ Distributor ──▶ Pharmacy ──▶ Patient
     │ two-sided custody on Fabric    │ dispense records a Poseidon commitment
     ▼                                ▼ sealed into the lot's Merkle tree
  Regulator issues a lot recall ──▶ public bulletin
                                      ▼
              Patient's browser matches commitments locally
                                      ▼
              Anonymous Groth16 proof ──▶ verified inside chaincode
                                          (a nullifier stops duplicates)
```

| Layer              | Technology                                                                          |
| ------------------ | ----------------------------------------------------------------------------------- |
| Ledger             | Hyperledger Fabric 3.1 (Raft orderer, two organizations, both must endorse)         |
| Gateway and events | Hyperledger FireFly                                                                 |
| Documents          | IPFS Kubo, private node, encrypted content                                          |
| Privacy            | Circom + Groth16, Poseidon commitments, nullifiers, 2-of-3 Shamir guardian recovery |
| Benchmarks         | Hyperledger Caliper                                                                 |
| Application        | React 19, TypeScript, Tailwind CSS, Express, installable patient PWA                |

## Run it

Requires Node 22.18 or newer. Fabric mode also requires Docker.

```bash
npm install
npm run build

# Local ledger: no Docker needed
npm start

# A seeded network with a guided story, then see docs/DEMO.md
npm run demo              # local ledger
npm run demo -- --fabric  # real Fabric, FireFly, IPFS and chaincode proofs
npm run demo:refill       # add a new lot and prescription to a running demo
npm run demo:phone        # open a running demo to a phone over Tailscale

# Real blockchain network, empty
npm run network:up        # about 20 seconds once images are pulled
npm run start:fabric
```

Open <http://127.0.0.1:8787>. The first staff sign-in sets up the operator account. Patients start at `/patient`, guardians at `/guardian`, anyone can check a pack at `/verify`, and `/guide` explains how the whole system works.

| Command                                  | Purpose                                                      |
| ---------------------------------------- | ------------------------------------------------------------ |
| `npm run dev`                            | API and Vite on the local ledger; the web app hot-reloads    |
| `npm run sandbox`                        | Isolated profile with the recall replay lab, on port 8789    |
| `npm run network:status`                 | Containers, channel height, chaincode, FireFly and IPFS      |
| `npm run network:down` / `network:reset` | Stop the network / wipe it completely                        |
| `npm run network:channel -- <name>`      | Add an empty ledger channel to the running network           |
| `npm test`                               | Unit and API tests across every package                      |
| `npm run test:fabric`                    | Live tests against the running network, on their own channel |
| `npm run test:e2e`                       | Every browser journey on the local ledger                    |
| `npm run test:e2e:fabric`                | Every browser journey on real Fabric, FireFly and IPFS       |
| `npm run typecheck`                      | Type-check every package                                     |
| `npm run bench`                          | Caliper benchmarks against the running network               |
| `npm run research`                       | Red-team simulations, evaluation and report figures          |

Browser journeys need Chromium: set `CHROMIUM_PATH` if Playwright can't find it. Run one with `npm run e2e:patient -w apps/web`, `e2e:supply` or `e2e:care`.

To host LOTUS on a server running Coolify, on the real Fabric network, follow [the hosting guide](docs/DEPLOY.md).

## Repository

| Path              | Contents                                                                                   |
| ----------------- | ------------------------------------------------------------------------------------------ |
| `apps/web`        | Staff console, patient PWA, guardian vault, public verification and design system          |
| `apps/api`        | Authentication, commands, documents, anonymous relay, ledger adapters and live ledger feed |
| `packages/domain` | Business rules shared by the API and the chaincode                                         |
| `packages/zk`     | Circuit, proving artifacts, Merkle trees, commitments and guardian shares                  |
| `chaincode`       | Fabric contract, served as chaincode-as-a-service                                          |
| `network`         | Docker Compose network and lifecycle CLI                                                   |
| `bench`           | Caliper workloads                                                                          |
| `research`        | Adversary simulations and the recall evaluation pipeline                                   |
| `scripts`         | The dev runner, the demo, test runners and the shared seed                                 |
| `deploy`          | The container image and Coolify Compose file for hosting on a server                       |
| `docs`            | The full report, demo guide, benchmark results, figures and a standalone `guide/` page     |

Each package has its own README. Start with [the report](docs/REPORT.md), which explains the whole system from the basics up. To find your way around the code itself, read the [learning guide](LEARNING_GUIDE.md): a reading order, one action traced through every layer, and a glossary.

## Security notes

- The patient's root secret stays in an AES-GCM encrypted browser vault and is never sent to any service.
- Permit credentials travel as Fabric transient data, so they never enter the ledger.
- Regional figures suppress cells under five to prevent small-group identification.
- This is a single-host development network with `cryptogen` identities and a local proving ceremony. A production consortium needs independently run organizations, managed keys and a public trusted setup.

Recall accuracy is measured on real FDA recalls with simulated patients, not clinical data. See section 9 of the report.
