// Runtime configuration. A launch profile (dev, local, sandbox or fabric) supplies the
// defaults, environment variables override them, and resolveConfig fills in the rest.
import { existsSync } from "node:fs";
import { isAbsolute, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { ANONYMITY_FLOOR } from "@lotus/domain";

export type LedgerMode = "local" | "fabric";
export type Profile = "dev" | "local" | "sandbox" | "fabric";

export interface Config {
  mode: LedgerMode;
  sandbox: boolean;
  dataDir: string;
  dbPath: string;
  host: string;
  port: number;
  fabricConfigPath: string | null;
  fireflyConfigPath: string | null;
  ipfsApi: string | null;
  webDist: string | null;
  secureCookies: boolean;
  /**
   * True when one reverse proxy (such as the one in front of a hosted server) sits between
   * browsers and the API. The API then reads each visitor's address from the proxy's
   * X-Forwarded-For header, so the rate limit counts every visitor separately instead of
   * counting them all as the proxy.
   */
  trustProxy: boolean;
  /**
   * How often an empty comment is written to each live ledger stream (server-sent events),
   * so proxies and browsers do not drop the connection as idle.
   */
  heartbeatMs: number;
  /**
   * How often pending fills (dispenses not yet added to their lot's Merkle tree) are sealed
   * into the trees; 0 leaves them to `sealer.flush`.
   */
  sealIntervalMs: number;
  /**
   * Fewest records a local lot needs before it accepts a proof, so a patient always hides
   * among at least this many others. Fabric sets its own at bootstrap.
   */
  anonymityFloor: number;
}

/** Thrown when the process cannot start; main prints the message as a single line. */
export class StartupError extends Error {}

/** The repository root: three folders up from apps/api/src/config.ts. Relative paths start here. */
export const repoRoot = fileURLToPath(new URL("../../../", import.meta.url));
const fromRoot = (path: string) => (isAbsolute(path) ? path : resolve(repoRoot, path));

export const DEFAULT_FABRIC_CONFIG = "network/.state/gateway.json";
export const DEFAULT_FIREFLY_CONFIG = "network/.state/firefly.json";
export const DEFAULT_IPFS_API = "http://127.0.0.1:15001";

/** What each launch profile starts. Each has its own data folder, so their data never mixes. */
const PROFILE_DEFAULTS: Record<
  Profile,
  { mode: LedgerMode; sandbox: boolean; dataDir: string; port: number }
> = {
  dev: { mode: "local", sandbox: false, dataDir: ".lotus-dev-data", port: 8787 },
  local: { mode: "local", sandbox: false, dataDir: ".lotus-local-data", port: 8787 },
  sandbox: { mode: "local", sandbox: true, dataDir: ".lotus-sandbox-data", port: 8789 },
  fabric: { mode: "fabric", sandbox: false, dataDir: ".lotus-data", port: 8787 },
};

export function isProfile(value: string | undefined): value is Profile {
  return value !== undefined && Object.hasOwn(PROFILE_DEFAULTS, value);
}

/**
 * Completes a partial configuration. Used directly by tests, so it never reads the
 * environment: every value comes from `input` or a fixed default.
 */
export function resolveConfig(input: Partial<Config> = {}): Config {
  const mode = input.mode ?? "local";
  if (mode !== "local" && mode !== "fabric")
    throw new StartupError(`Ledger mode must be "local" or "fabric", not "${String(mode)}".`);
  const dataDir = fromRoot(input.dataDir ?? ".lotus-data");
  // null means "serve no web app"; only a missing value falls back to the default build folder.
  const webDist = input.webDist === undefined ? fromRoot("apps/web/dist") : input.webDist;
  return {
    mode,
    sandbox: input.sandbox ?? false,
    dataDir,
    dbPath: input.dbPath ?? resolve(dataDir, "lotus.sqlite"),
    host: input.host ?? "127.0.0.1",
    port: input.port ?? 8787,
    fabricConfigPath: input.fabricConfigPath ? fromRoot(input.fabricConfigPath) : null,
    fireflyConfigPath: input.fireflyConfigPath ? fromRoot(input.fireflyConfigPath) : null,
    ipfsApi: input.ipfsApi ?? null,
    // A folder without a built index.html is treated as no web app at all.
    webDist: webDist && existsSync(resolve(webDist, "index.html")) ? webDist : null,
    secureCookies: input.secureCookies ?? false,
    trustProxy: input.trustProxy ?? false,
    heartbeatMs: input.heartbeatMs ?? 15_000,
    sealIntervalMs: input.sealIntervalMs ?? 2_000,
    anonymityFloor: input.anonymityFloor ?? ANONYMITY_FLOOR,
  };
}

/**
 * Builds the runtime configuration for a launch profile, letting environment
 * variables override each default. Fabric connection files default to the files
 * `npm run network:up` writes into network/.state/.
 */
export function loadConfig(
  profile: Profile,
  env: NodeJS.ProcessEnv = process.env,
  { requireWeb = false } = {},
): Config {
  const defaults = PROFILE_DEFAULTS[profile];
  // Not checked here: resolveConfig rejects anything other than "local" or "fabric".
  const mode = (env.LOTUS_LEDGER ?? defaults.mode) as LedgerMode;
  const port = Number(env.PORT ?? defaults.port);
  if (!Number.isInteger(port) || port < 0 || port > 65535)
    throw new StartupError(`PORT must be a TCP port number, not "${env.PORT}".`);
  const partial: Partial<Config> = {
    mode,
    // A non-empty LOTUS_SANDBOX decides alone: "1" turns the sandbox on, any other value off.
    sandbox: env.LOTUS_SANDBOX ? env.LOTUS_SANDBOX === "1" : defaults.sandbox,
    dataDir: env.LOTUS_DATA_DIR ?? defaults.dataDir,
    host: env.HOST ?? "127.0.0.1",
    port,
    secureCookies: env.LOTUS_SECURE_COOKIES === "1",
    trustProxy: env.LOTUS_TRUST_PROXY === "1",
    ipfsApi: env.LOTUS_IPFS_API ?? (mode === "fabric" ? DEFAULT_IPFS_API : null),
  };
  // In development Vite serves the web app, so the API never serves a stale build.
  if (profile === "dev") partial.webDist = null;
  if (env.LOTUS_WEB_DIST) partial.webDist = env.LOTUS_WEB_DIST;
  if (mode === "fabric") {
    const fabric = fromRoot(env.LOTUS_FABRIC_CONFIG ?? DEFAULT_FABRIC_CONFIG);
    if (!existsSync(fabric))
      throw new StartupError(
        `Fabric connection file not found at ${fabric}: run \`npm run network:up\` or set LOTUS_FABRIC_CONFIG.`,
      );
    partial.fabricConfigPath = fabric;
    // FireFly is optional: a missing default file means "use the Fabric Gateway", but a
    // file named explicitly in LOTUS_FIREFLY_CONFIG must exist.
    const firefly = fromRoot(env.LOTUS_FIREFLY_CONFIG ?? DEFAULT_FIREFLY_CONFIG);
    if (existsSync(firefly)) partial.fireflyConfigPath = firefly;
    else if (env.LOTUS_FIREFLY_CONFIG)
      throw new StartupError(`FireFly connection file not found at ${firefly}.`);
  }
  const config = resolveConfig(partial);
  if (requireWeb && !config.webDist)
    throw new StartupError(
      `Built web app not found at ${fromRoot(partial.webDist ?? "apps/web/dist")}: run \`npm run build\` first.`,
    );
  return config;
}
