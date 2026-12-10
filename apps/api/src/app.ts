// Builds the API: opens the SQLite database and the chosen ledger, creates the shared
// services every route uses, and wires the Express middleware and routers in order.
// main.ts and the tests both start the API through createApp.
import { mkdirSync, readFileSync } from "node:fs";
import type { DatabaseSync } from "node:sqlite";
import express, { type Express } from "express";
import { resolveConfig, StartupError, type Config } from "./config.ts";
import type { AppContext } from "./context.ts";
import { sessionMiddleware } from "./http/auth.ts";
import { apiNotFound, errorHandler } from "./http/errors.ts";
import { rateLimit, securityHeaders } from "./http/security.ts";
import { FabricLedger } from "./ledger/fabric.ts";
import { LocalLedger, localNetwork } from "./ledger/local.ts";
import type { Ledger } from "./ledger/types.ts";
import { anonymousRoutes } from "./routes/anonymous.ts";
import { documentRoutes } from "./routes/documents.ts";
import { draftRoutes } from "./routes/drafts.ts";
import { importRoutes } from "./routes/imports.ts";
import { invitationRoutes } from "./routes/invitations.ts";
import { ledgerRoutes } from "./routes/ledger.ts";
import { publicRoutes } from "./routes/public.ts";
import { receiptRoutes } from "./routes/receipts.ts";
import { sandboxRoutes } from "./routes/sandbox.ts";
import { sessionRoutes } from "./routes/session.ts";
import { webRoutes } from "./routes/web.ts";
import { workspaceRoutes } from "./routes/workspace.ts";
import { Sealer } from "./services/sealer.ts";
import { createStatusReader } from "./services/status.ts";
import { LedgerStream } from "./services/stream.ts";
import { openDatabase } from "./storage/database.ts";
import { IpfsStore } from "./storage/ipfs.ts";
import { claimLedgerProfile, loadKeyMaterial, receiptSigner } from "./storage/keys.ts";
import { createVault } from "./storage/vault.ts";

export interface LotusApp {
  app: Express;
  db: DatabaseSync;
  ledger: Ledger;
  stream: LedgerStream;
  sealer: Sealer;
  /** Ends live streams, waits for in-flight commands and closes ledger connections and the database. */
  close(): Promise<void>;
}

/** Every router, each mounted under /api in this order. */
const ROUTERS = [
  sessionRoutes,
  invitationRoutes,
  workspaceRoutes,
  documentRoutes,
  draftRoutes,
  receiptRoutes,
  importRoutes,
  publicRoutes,
  anonymousRoutes,
  sandboxRoutes,
  ledgerRoutes,
];

function openLedger(config: Config, db: DatabaseSync): Ledger {
  if (config.mode === "local") {
    claimLedgerProfile(config.dataDir, { mode: "local", network: localNetwork(config.sandbox) });
    return new LocalLedger(db, { sandbox: config.sandbox, anonymityFloor: config.anonymityFloor });
  }
  // Fabric is selected explicitly and has no fallback: without its connection file
  // the API refuses to start rather than quietly committing to SQLite.
  if (!config.fabricConfigPath)
    throw new StartupError(
      "A Fabric connection file is required in fabric mode; local fallback is disabled.",
    );
  const { network } = JSON.parse(readFileSync(config.fabricConfigPath, "utf8")) as {
    network: string;
  };
  claimLedgerProfile(config.dataDir, { mode: "fabric", network });
  return new FabricLedger(db, config.fabricConfigPath, config.fireflyConfigPath);
}

/**
 * Opens the database, then the ledger. If the ledger cannot open (a missing Fabric file, or
 * a data directory that belongs to another ledger), the database is closed again so nothing
 * is left open.
 */
function openStorage(config: Config): { db: DatabaseSync; ledger: Ledger } {
  mkdirSync(config.dataDir, { recursive: true });
  const db = openDatabase(config.dbPath);
  try {
    return { db, ledger: openLedger(config, db) };
  } catch (error) {
    db.close();
    throw error;
  }
}

/** Creates the shared services and bundles them into the context every router receives. */
function buildContext(config: Config, db: DatabaseSync, ledger: Ledger): AppContext {
  const ipfs = config.ipfsApi ? new IpfsStore(config.ipfsApi) : null;
  const keys = loadKeyMaterial(config.dataDir);
  const readStatus = createStatusReader(ledger, ipfs);
  return {
    config,
    db,
    ledger,
    ipfs,
    keys,
    vault: createVault(keys.storageKey),
    signReceipt: receiptSigner(keys.receiptPrivate, ledger.options.network),
    stream: new LedgerStream({
      activity: ledger.activity,
      status: readStatus,
      heartbeatMs: config.heartbeatMs,
    }),
    readStatus,
  };
}

/**
 * Wires the middleware. The order matters:
 * 1. Security headers first, so every response carries them, even errors and web files.
 * 2. The JSON body parser. Its 8 MB limit fits a 5 MB document, which grows by a third
 *    when sent as base64 text.
 * 3. Under /api only: the rate limit, then the session reader (which also blocks
 *    cross-site writes).
 * 4. The routers, then a JSON 404 for any other /api path, so a mistyped API call never
 *    receives the web app's index.html.
 * 5. The built web app, when there is one.
 * 6. The error handler last, so it catches errors from everything above.
 */
/**
 * Rejects JSON bodies with a field named toString or valueOf, anywhere. Such a field makes
 * String(), template strings and Number() throw when the server reads a value as text or a number
 * (`{"token": {"toString": 1}}`), which would surface as a server fault rather than bad input.
 * The body parser answers the thrown error with a 400.
 */
function refuseConversionOverrides(key: string, value: unknown): unknown {
  if (key === "toString" || key === "valueOf")
    throw new Error(`A request field may not be named "${key}".`);
  return value;
}

function buildExpressApp(context: AppContext): Express {
  const { config, db } = context;
  const app = express();
  // Drops the "X-Powered-By: Express" header, which only helps an attacker identify the server.
  app.disable("x-powered-by");
  // Behind one proxy, req.ip is the visitor's address from X-Forwarded-For, not the proxy's.
  // First-run setup still checks the connection's own address, so it stays limited to this
  // computer.
  if (config.trustProxy) app.set("trust proxy", 1);
  app.use(securityHeaders);
  app.use(express.json({ limit: "8mb", reviver: refuseConversionOverrides }));
  app.use("/api", rateLimit(), sessionMiddleware(db));
  for (const routes of ROUTERS) app.use("/api", routes(context));
  app.use("/api", apiNotFound);
  if (config.webDist) app.use(webRoutes(config.webDist));
  app.use(errorHandler);
  return app;
}

/** Builds the HTTP application for one data directory and one ledger. */
export function createApp(input: Partial<Config> = {}): LotusApp {
  const config = resolveConfig(input);
  const { db, ledger } = openStorage(config);
  const context = buildContext(config, db, ledger);
  // Every few seconds the sealer adds waiting fills to their lots' Merkle trees
  // (services/sealer.ts).
  const sealer = new Sealer(ledger, config.sealIntervalMs);
  sealer.start();
  const app = buildExpressApp(context);

  return {
    app,
    db,
    ledger,
    stream: context.stream,
    sealer,
    async close() {
      // End live streams, finish the current sealing pass, let queued commands commit,
      // and only then close the database they write to.
      context.stream.closeAll();
      await sealer.stop();
      await ledger.close();
      db.close();
    },
  };
}
