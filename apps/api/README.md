# @lotus/api

The LOTUS HTTP API: staff sessions and invitations, ledger commands, encrypted documents,
the anonymous proof relay, public verification, and the live ledger feed. It runs on one of
two ledgers: a local SQLite ledger, or Hyperledger Fabric through FireFly and the Fabric
Gateway. Fabric is selected explicitly and never falls back to SQLite.

TypeScript runs directly on Node ≥ 22.18 (native type stripping); there is no build step.

## Module map

```
src/
  main.ts                 profile + env → config → createApp → listen; one-line startup errors
  app.ts                  createApp(options): middleware, routers, web build; returns {app, db, ledger, stream, sealer, close}
  config.ts               typed Config, launch profiles, env overrides, network/.state defaults
  context.ts              AppContext handed to every router; role guard
  types.ts                @lotus/domain types the API uses, plus CommandResult and DomainOptions
  http/
    auth.ts               session cookie, CSRF + same-origin guard, authenticated/operatorOnly
    errors.ts             HttpError, asyncRoute, JSON 404 and error handler
    security.ts           security headers (CSP), per-address rate limit
    validation.ts         email, password hashing, sha256, bounded text
  routes/                 one router per area, all mounted under /api
    session.ts            GET session, POST setup (loopback only), login, logout
    invitations.ts        POST and GET invitations, GET invitations/:token, POST join
    workspace.ts          GET workspace, POST commands, GET audit, GET integrations
    documents.ts          POST documents, GET documents/:id
    drafts.ts             PUT/GET drafts/:id
    receipts.ts           GET receipts/:id (signed), GET reports/:id (decrypted for regulators)
    imports.ts            POST imports/fetch, POST/GET imports (openFDA)
    public.ts             GET public/feed, public/verify, public/safety-key
    anonymous.ts          POST anonymous/upload, anonymous/:kind (report | ack)
    sandbox.ts            POST sandbox/replay (sandbox mode only)
    ledger.ts             GET ledger/status, ledger/activity, ledger/stream (SSE)
    web.ts                built web app + client-side route fallback
  ledger/
    types.ts              Ledger interface, LedgerStatus
    local.ts              LocalLedger: execute + snapshot/publicFeed over SQLite; journal seq = block
    repository.ts         SqliteRepository: get / put / list(prefix) via key range
    fabric.ts             FabricLedger: FireFly or Gateway commits, transient permit secrets
    fabric-connection.ts  gateway.json, gRPC/Gateway connections, qscc height, peer probes
    fabric-activity.ts    LotusCommitted events (FireFly index or Gateway events) → activity
    firefly.ts            FireFly contract API client
  services/
    activity.ts           ActivityLog ring buffer + allow-listed ActivityItem
    stream.ts             LedgerStream: SSE fan-out, heartbeat, Last-Event-ID replay
    status.ts             public status reader (fields copied by name)
    openfda.ts            openFDA fetch and exact lot matching
    sealer.ts             Sealer: adds waiting fills to their lots' Merkle trees every few seconds
  storage/
    database.ts           SQLite schema, journal append
    keys.ts               storage/safety/receipt keys, receipt signing, ledger profile lock
    vault.ts              AES-256-GCM sealing at rest
    ipfs.ts               Kubo RPC client (ciphertext only)
```

## Request flow

```
browser ──HTTP──▶ securityHeaders ─▶ express.json ─▶ /api: rateLimit ─▶ sessionMiddleware
                                                                          │ (cookie → user,
                                                                          │  CSRF + Origin check)
                                                                          ▼
                                                  routes/<area>.ts  (authenticated? role?)
                                                        │
                       ┌────────────────────────────────┼─────────────────────────────┐
                       ▼                                ▼                             ▼
               storage/ (SQLite:                 Ledger interface               services/
               users, sessions, sealed           ├─ LocalLedger ─▶ domain        activity log ─▶ /ledger/stream
               documents, drafts)                │   engine ─▶ SQLite tx         status reader     (SSE)
                                                 └─ FabricLedger ─▶ FireFly │ Gateway ─▶ Fabric peers
                                                        │
                                                        ▼
                                             errorHandler → {error:{code,message}}
```

## Live ledger endpoints

All three are public and carry no patient data. Activity items are built from a fixed
allow-list (`txId, block, command, actorRole, orgName?, at, status`); organizations are
omitted for prescription and patient commands (`issuePermit, transferPermit, dispense,
dispenseBatch, report, acknowledge`). Local transaction ids are hashes of the network and
request id, so idempotency keys are never published.

- `GET /api/ledger/status` → `{mode, network, channel?, chaincode?, height, peers, firefly?, ipfs?, checkedAt}`
- `GET /api/ledger/activity?limit=25` → `{items: [...]}`, newest first, limit 1–100
- `GET /api/ledger/stream` → SSE: `status` on connect and after each commit, `activity` per
  commit with `id: <block>` (reconnects resume from `Last-Event-ID`), `: heartbeat` comments
  every 15 s. At most 200 concurrent streams.

## Running

From the repository root:

| Command                | What it starts                                                   |
| ---------------------- | ---------------------------------------------------------------- |
| `npm run dev`          | local-ledger API (`.lotus-dev-data`) + Vite dev server           |
| `npm start`            | local-ledger API serving `apps/web/dist` (run `npm run build`)   |
| `npm run start:fabric` | Fabric ledger from `network/.state/*` (run `npm run network:up`) |
| `npm run sandbox`      | isolated sandbox ledger on port 8789 with openFDA replay         |

Directly: `node apps/api/src/main.ts [dev|local|sandbox|fabric] [--web]`. `--web` requires the
built web app. If startup fails, one line says what is missing.

### Environment

| Variable               | Default                                          | Meaning                                     |
| ---------------------- | ------------------------------------------------ | ------------------------------------------- |
| `PORT`                 | 8787 (sandbox 8789)                              | HTTP port                                   |
| `HOST`                 | `127.0.0.1`                                      | bind address                                |
| `LOTUS_PROFILE`        | `local`                                          | profile when none is given as an argument   |
| `LOTUS_LEDGER`         | from profile                                     | `local` or `fabric`                         |
| `LOTUS_SANDBOX`        | from profile                                     | `1` enables sandbox replay                  |
| `LOTUS_DATA_DIR`       | `.lotus-{dev,local,sandbox}-data`, `.lotus-data` | keys, SQLite, profile lock                  |
| `LOTUS_FABRIC_CONFIG`  | `network/.state/gateway.json`                    | Fabric connection file                      |
| `LOTUS_FIREFLY_CONFIG` | `network/.state/firefly.json` (if present)       | FireFly connection file                     |
| `LOTUS_IPFS_API`       | `http://127.0.0.1:15001` in fabric mode          | Kubo RPC; documents stay in SQLite if unset |
| `LOTUS_WEB_DIST`       | `apps/web/dist`                                  | built web app to serve                      |
| `LOTUS_SECURE_COOKIES` | unset                                            | `1` marks the session cookie `Secure`       |
| `LOTUS_TRUST_PROXY`    | unset                                            | `1` reads visitor addresses from one proxy  |
| `LOTUS_WEB_PORT`       | Vite default                                     | `npm run dev` only: Vite port               |

A data directory is bound to the ledger that created it (`ledger-profile.json`); use a
separate directory per ledger.

## Testing

```
npm test -w apps/api                 # unit + HTTP tests on ephemeral ports and temp dirs
npm run test:integration -w apps/api # Fabric, FireFly and IPFS; each skips when its service is down
npm run typecheck -w apps/api
```

`test/routes.test.ts` asserts every route of the HTTP contract is mounted; a removed route
fails CI.
