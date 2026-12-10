// `npm run demo:refill`: restocks a running demo so the story can be told again. A dispense and a
// recall are real ledger commits, so a rehearsal uses up its lot and prescription. This adds new
// ones and keeps all history.
import { issuePatientLink, registerLot, signInStaff } from "./seed/world.ts";

const PRODUCT = { name: "Metrolene 500 mg tablets", code: "SMPL-2002-30" };

const baseUrl = `http://127.0.0.1:${process.env.PORT ?? "8787"}`;
// The address people open in a browser, for the printed link. On a server it is the public one.
const publicUrl = process.env.LOTUS_PUBLIC_URL ?? baseUrl;

try {
  const world = await signInStaff(baseUrl);
  // "TB" plus the last six base-36 digits of the time: a new, readable lot number on every run.
  const lotNumber = `TB${Date.now().toString(36).slice(-6).toUpperCase()}`;
  console.log(`Registering lot ${lotNumber} and moving it to Northside Pharmacy`);
  await registerLot(world, PRODUCT.name, PRODUCT.code, lotNumber, ["Northside"]);
  const link = await issuePatientLink(world, publicUrl, PRODUCT.code);
  console.log(
    `\nDispense lot ${lotNumber} at Northside Pharmacy, then recall it as the authority.`,
  );
  console.log(`\nNew prescription link:\n\n  ${link}\n`);
} catch (error) {
  console.error(`Could not refill the demo at ${baseUrl}. Is \`npm run demo\` running?`);
  console.error((error as Error).message);
  process.exit(1);
}
