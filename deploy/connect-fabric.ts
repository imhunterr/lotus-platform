// Runs in the LOTUS container just before the API starts (deploy/Dockerfile). `npm run network:up`
// writes the Fabric network's connection files for an API on the same computer, so they reach
// every service at localhost. Inside a container, localhost is the container itself. This copies
// the files into the data volume with each address changed to the service's name on the shared
// Docker network "lotus", where the network's containers answer to those names.
//
// The copy is made once. The API adds each staff identity it enrolls to its own gateway.json, and
// copying again would lose them. After `npm run network:reset`, delete the app's volume too
// (docs/DEPLOY.md, "Starting over").
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { FIREFLY_PORT, ORDERER, ORGS } from "../network/lib/settings.ts";

/** Where each host port of the network is reached on the shared Docker network. */
const ADDRESSES = new Map<string, string>([
  ...ORGS.flatMap((org): [string, string][] => [
    [String(org.port), `${org.peer}:${org.port}`],
    [String(org.operationsPort), `${org.peer}:${org.operationsPort}`],
  ]),
  [String(ORDERER.port), `${ORDERER.host}:${ORDERER.port}`],
  [String(ORDERER.operationsPort), `${ORDERER.host}:${ORDERER.operationsPort}`],
  // FireFly listens on 5000 inside its container; compose.yaml publishes it on this host port.
  [String(FIREFLY_PORT), "firefly:5000"],
]);

/** The file's text with every localhost address replaced by its name on the Docker network. */
function toNetworkAddresses(text: string, file: string): string {
  return text.replace(/\b(?:localhost|127\.0\.0\.1):(\d+)/g, (address, port: string) => {
    const replacement = ADDRESSES.get(port);
    if (!replacement) throw new Error(`${file} names ${address}, which has no network address.`);
    return replacement;
  });
}

function copyOnce(from: string, to: string) {
  if (existsSync(to)) return console.log(`Fabric connection file kept: ${to}`);
  if (!existsSync(from))
    throw new Error(`${from} not found: run \`npm run network:up\` in /opt/lotus on the server.`);
  mkdirSync(dirname(to), { recursive: true });
  writeFileSync(to, toNetworkAddresses(readFileSync(from, "utf8"), from), { mode: 0o600 });
  console.log(`Fabric connection file written: ${to}`);
}

/** A required environment variable; deploy/compose.yaml sets all three. */
function setting(name: string): string {
  const value = process.env[name];
  if (!value) throw new Error(`${name} is not set.`);
  return value;
}

try {
  const state = setting("LOTUS_FABRIC_STATE");
  copyOnce(join(state, "gateway.json"), setting("LOTUS_FABRIC_CONFIG"));
  copyOnce(join(state, "firefly.json"), setting("LOTUS_FIREFLY_CONFIG"));
} catch (error) {
  console.error(`LOTUS: ${(error as Error).message}`);
  process.exit(1);
}
