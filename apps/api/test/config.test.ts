// Tests for startup settings: what each profile chooses, how Fabric mode reports a missing
// connection file, and that a data directory stays tied to one ledger.
import assert from "node:assert/strict";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { test } from "node:test";
import { createApp } from "../src/app.ts";
import { loadConfig, repoRoot, StartupError } from "../src/config.ts";
import { startService } from "./support/harness.ts";

test("profiles choose ledger mode, sandbox, port and an isolated data directory", () => {
  const dev = loadConfig("dev", {});
  assert.equal(dev.mode, "local");
  assert.equal(dev.port, 8787);
  assert.equal(dev.dataDir, resolve(repoRoot, ".lotus-dev-data"));
  assert.equal(dev.ipfsApi, null);
  const sandbox = loadConfig("sandbox", {});
  assert.equal(sandbox.sandbox, true);
  assert.equal(sandbox.port, 8789);
  const overridden = loadConfig("local", {
    PORT: "8795",
    LOTUS_DATA_DIR: "/tmp/elsewhere",
    HOST: "127.0.0.1",
  });
  assert.equal(overridden.port, 8795);
  assert.equal(overridden.dataDir, "/tmp/elsewhere");
  assert.throws(() => loadConfig("local", { PORT: "http" }), StartupError);
});

test("fabric mode names the missing connection file and how to create it", () => {
  assert.throws(
    () => loadConfig("fabric", { LOTUS_FABRIC_CONFIG: "/nonexistent/gateway.json" }),
    (error: Error) =>
      error instanceof StartupError &&
      error.message.includes("/nonexistent/gateway.json") &&
      error.message.includes("npm run network:up"),
  );
});

test("fabric mode reads network/.state defaults and FireFly only when its file exists", (t) => {
  const dir = mkdtempSync(join(tmpdir(), "lotus-config-"));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const gateway = join(dir, "gateway.json");
  writeFileSync(gateway, "{}");
  const config = loadConfig("fabric", { LOTUS_FABRIC_CONFIG: gateway });
  assert.equal(config.mode, "fabric");
  assert.equal(config.fabricConfigPath, gateway);
  assert.equal(config.ipfsApi, "http://127.0.0.1:15001");
  assert.throws(
    () =>
      loadConfig("fabric", {
        LOTUS_FABRIC_CONFIG: gateway,
        LOTUS_FIREFLY_CONFIG: join(dir, "missing.json"),
      }),
    /FireFly connection file not found/,
  );
});

test("fabric mode without a connection file never falls back to the local ledger", () => {
  const dataDir = mkdtempSync(join(tmpdir(), "lotus-config-"));
  try {
    assert.throws(() => createApp({ dataDir, mode: "fabric" }), /local fallback is disabled/);
  } finally {
    rmSync(dataDir, { recursive: true, force: true });
  }
});

test("a data directory stays bound to the ledger profile that created it", async () => {
  const dataDir = mkdtempSync(join(tmpdir(), "lotus-config-"));
  try {
    await createApp({ dataDir, webDist: null }).close();
    assert.throws(
      () => createApp({ dataDir, sandbox: true, webDist: null }),
      /different ledger profile/,
    );
  } finally {
    rmSync(dataDir, { recursive: true, force: true });
  }
});

test("LOTUS_TRUST_PROXY=1 is the only value that trusts a proxy", () => {
  assert.equal(loadConfig("local", {}).trustProxy, false);
  assert.equal(loadConfig("local", { LOTUS_TRUST_PROXY: "1" }).trustProxy, true);
  assert.equal(loadConfig("local", { LOTUS_TRUST_PROXY: "yes" }).trustProxy, false);
});

/** Sends `count` requests that a proxy says came from `visitor`; returns the last status. */
async function requestsFrom(base: string, visitor: string, count: number) {
  let status = 0;
  for (let request = 0; request < count; request++)
    status = (await fetch(`${base}/api/session`, { headers: { "X-Forwarded-For": visitor } }))
      .status;
  return status;
}

test("behind a trusted proxy, each visitor has their own rate limit", async (t) => {
  const { base } = await startService(t, { trustProxy: true });
  assert.equal(await requestsFrom(base, "203.0.113.1", 300), 200);
  assert.equal(await requestsFrom(base, "203.0.113.1", 1), 429);
  assert.equal(await requestsFrom(base, "203.0.113.2", 1), 200);
});

test("without a trusted proxy, a forwarded address cannot escape the rate limit", async (t) => {
  const { base } = await startService(t);
  assert.equal(await requestsFrom(base, "203.0.113.1", 300), 200);
  assert.equal(await requestsFrom(base, "203.0.113.2", 1), 429);
});
