# LOTUS

**Lot-Oriented Traceability for Unlinkable Subjects.** A permissioned-blockchain system that traces
medicine lots to the pharmacy counter and tells patients about recalls, without anyone holding a list
of which patient received which lot.

This report explains LOTUS completely, from the basics to the details of the code. It builds up in
layers, so you can stop at the depth you need:

- **Sections 1–2** say what the problem is and what LOTUS achieves.
- **Section 3** explains every building block from scratch: hashes, blockchains, Fabric, Merkle trees,
  commitments, zero-knowledge proofs, secret sharing and encryption. No prior knowledge is assumed.
- **Sections 4–6** show how LOTUS puts those blocks together, following one pack of medicine from the
  factory to an anonymous response, then layer by layer through the software.
- **Section 7** is the technical reference: every command, record, endpoint, algorithm and constant.
- **Sections 8–12** cover why each choice was made, the evaluation, security, limits and next steps.
- **Section 14** is a glossary of every term used.

**Contents**

1. [Summary](#1-summary)
2. [The problem](#2-the-problem)
3. [The building blocks](#3-the-building-blocks)
4. [The idea](#4-the-idea)
5. [How it works, step by step](#5-how-it-works-step-by-step)
6. [Inside each layer](#6-inside-each-layer)
7. [Technical reference](#7-technical-reference)
8. [Why these choices](#8-why-these-choices)
9. [Evaluation](#9-evaluation)
10. [Security: what is protected, and where it stops](#10-security-what-is-protected-and-where-it-stops)
11. [Limitations](#11-limitations)
12. [Future work](#12-future-work)
13. [Running it](#13-running-it)
14. [Glossary](#14-glossary)
15. [References](#15-references)

## 1. Summary

**Problem.** When a medicine lot is recalled, the patients who took it are the people who most need
to know, and the hardest to reach. Pharmacies usually don't record which lot they dispensed, and
recording it the obvious way would create a registry of who takes which medicine.

**Idea.** At the counter, the patient's own phone gives the pharmacy a one-time code, called a
commitment. The ledger stores that code against the exact lot. Only the patient's phone can recognize
its own codes later. When a lot is recalled, every phone checks itself privately, and an affected
patient can respond with a zero-knowledge proof that says "I received this lot" without saying who
they are.

**What is new.** Three parts exist separately in other work: blockchain recall in supply chains,
on-device matching in contact tracing, and anonymous one-time proofs in cryptocurrency and voting.
LOTUS combines them for medicine recall, and adds two contributions of its own:

- **An anonymity floor enforced by the ledger.** A proof is refused unless the lot holds at least five
  records, so a response can never hide its sender among fewer than that.
- **Two-phase accumulation.** Recording a fill and adding it to the lot's tree are separate
  transactions, so pharmacies sharing one lot no longer block each other, with no loss of privacy.

**Results.**

| Measure                                              | Result                                                      |
| ---------------------------------------------------- | ----------------------------------------------------------- |
| Precision on 200 real FDA recalls                    | LOTUS 99.8%, product-code matching 48.6%                    |
| Accuracy on the same recalls                         | LOTUS 99.3%, product-code matching 49.1%                    |
| One lot shared by 10 pharmacies                      | 8.07 fills per second, no failed fills                      |
| One lot shared by 4 pharmacies                       | 2.59–3.19 fills per second, up from 0.5–0.82                |
| UK recalls stating their depth that reached patients | 7.5% (8 of 107)                                             |
| Tests passing                                        | 323 unit, 87 evaluation, 11 live Fabric, 3 browser journeys |
| Mutation testing of the evaluation code              | 80.3% of 2,575 mutants detected                             |

The recall figures use simulated patients and assumed failure rates. Section 9.4 says exactly what is
real and what is assumed.

## 2. The problem

### 2.1 Patients are hard to reach at lot level

Gadgil et al. built automated recall notification for patients at a large health system. It worked
technically, but they could not deploy it, because a prescription could not be traced to the lot a
community pharmacy actually dispensed. They conclude that this missing audit trail precludes clinical
use [1]. Prescribing records name the product, not the lot.

Real recall data shows the same gap. Of 107 UK MHRA recall notices that state how far the recall
goes, only 8 (7.5%) went down to patient level; the rest stopped at pharmacies and wholesalers. Many
stop early for good reasons, such as a minor defect, so this is not the share of patients missed. It
does show that patients are rarely the people a recall reaches.

### 2.2 Notifying by product over-notifies

Without the lot, the fallback is to alert everyone who received the product. Across 4,717 FDA recall
events, a recall names a median of 2 lots, and only 6.7% cover every lot of a product. So most
patients alerted by product were never affected. Replayed on 200 real FDA recalls, product-code
matching reaches 34–66% precision, depending on how many lots a product has.

### 2.3 Recording the lot creates a registry

The obvious fix, a central list of who received which lot, reveals each patient's medication and
often their diagnosis. Supply-chain blockchains avoid this by stopping before the patient, which keeps
patients private and leaves the recall unable to reach them [2, 3, 4].

## 3. The building blocks

This section explains each technique LOTUS uses, from first principles. Section 5 then shows where
each one appears.

### 3.1 Hash functions

A hash function turns any input into a fixed-size number, its hash or digest. A good one has three
properties:

- **Deterministic:** the same input always gives the same hash.
- **One-way:** given a hash, you can't work out the input.
- **Collision-resistant:** you can't find two inputs with the same hash.

Change one letter of the input and the hash changes completely. That makes a hash a fingerprint: if
two files have the same SHA-256 hash, they are the same file.

LOTUS uses three:

| Hash       | Where                                                | Why this one                                   |
| ---------- | ---------------------------------------------------- | ---------------------------------------------- |
| SHA-256    | File digests, lot ids, command fingerprints          | The standard choice for general data           |
| Keccak-256 | Permit secrets, topics and signals                   | Matches the tools LOTUS uses for these values  |
| Poseidon   | Patient commitments, nullifiers and the Merkle trees | Cheap to compute inside a zero-knowledge proof |

Poseidon matters most. A zero-knowledge proof (section 3.6) has to re-run the hash inside the proof,
and SHA-256 is hundreds of times more expensive there than Poseidon, which was designed for it.
Poseidon works on numbers in a large prime field, the BN254 scalar field, so all of LOTUS's private
values are numbers below a fixed 254-bit prime.

### 3.2 Blockchains and permissioned ledgers

A blockchain is a shared record kept by several parties, where each block of changes includes the hash
of the block before it. Changing an old record would change its block's hash, and every later block,
so tampering is obvious. Every party keeps a copy, so no single party controls the record.

Public blockchains such as Ethereum let anyone join and anyone read. **Permissioned** ledgers only
admit known, approved organizations, and let them decide who can read what. Medicine supply is run by
licensed manufacturers, distributors, pharmacies and regulators, so a permissioned ledger fits:
participants are known, and commercial supply data stays private.

### 3.3 Hyperledger Fabric

Hyperledger Fabric is the permissioned ledger LOTUS runs on. Its parts:

- **Organizations and identities.** Each organization has a certificate authority, and every user or
  server signs with a certificate it issued. Fabric calls an organization's identity setup its MSP
  (membership service provider). LOTUS has two: Org1 for care and safety, Org2 for supply.
- **Peers.** Servers that keep a copy of the ledger and run the business logic. Each organization runs
  its own peer.
- **The ledger.** Two parts: the chain of blocks, which is the full history, and the **world state**,
  a key-value store holding the latest value of every key. LOTUS reads and writes world state keys such
  as `lot:…` and `permit:…`.
- **Chaincode.** Fabric's name for a smart contract: the program that decides what may change. LOTUS
  runs it as a separate service the peers connect to.
- **Endorsement policy.** Which organizations must approve a transaction. LOTUS requires both peers,
  so neither organization can write anything alone.
- **Orderer.** Puts approved transactions into a single order and cuts blocks. LOTUS uses the Raft
  ordering protocol, with blocks cut at least every second.
- **Channels.** Separate ledgers on the same network. Demos and tests each get their own channel, so
  they never touch the main one.
- **Transient data.** Inputs given to chaincode that are never written into a block. LOTUS uses it for
  permit secrets.

A Fabric transaction goes through three phases, called **execute–order–validate**:

1. **Execute.** The client sends the transaction to each required peer. Each peer runs the chaincode
   against its current world state, without saving anything, and records which keys and versions it
   read and what it would write. If both peers agree, they sign (endorse) the result.
2. **Order.** The orderer puts endorsed transactions in sequence and packs them into a block.
3. **Validate.** Every peer checks each transaction in the block. If any key it read has changed since
   step 1, because an earlier transaction in the order wrote it, the transaction is marked invalid
   and none of its writes happen. This is a **read conflict**, also called an MVCC conflict.

Read conflicts are why two transactions that update the same key in the same block can't both
succeed. This shapes the design in section 5.5.

### 3.4 Merkle trees

A Merkle tree combines many values into one hash, the **root**, in a way that lets anyone prove one
value is included without revealing the others.

With four values `a`, `b`, `c` and `d`:

```
                root = H(H(a,b), H(c,d))
               /                        \
        H(a,b)                            H(c,d)
        /    \                            /    \
       a      b                          c      d
```

To prove `c` is in the tree, you give `d` and `H(a,b)`. Anyone can compute `H(c,d)`, then
`H(H(a,b), H(c,d))`, and check it equals the root. That list of siblings is the **Merkle path**: one
hash per level, so a tree of 65,536 values needs a path of only 16 hashes.

LOTUS uses a **lean incremental** tree: values are appended one at a time, and a node with no right
sibling is carried up unchanged instead of being paired with a dummy. With three values the root is
`H(H(a,b), c)`. The ledger only stores the tree's frontier, the rightmost node at each level, which is
all it needs to append the next value and compute the new root.

### 3.5 Commitments

A commitment is like a sealed envelope: you can show the envelope now, and later prove what was inside,
but nobody can open it without you. Formally it is a hash of a secret and a value. Without the secret
nobody can tell what it contains, and two commitments to different values look unrelated.

In LOTUS, the patient's phone keeps one long-term secret, and produces a fresh commitment for every
fill. Only that phone can recognize which commitments are its own.

### 3.6 Zero-knowledge proofs

A zero-knowledge proof convinces someone that a statement is true without revealing why it is true.
The classic example: proving you know the password to a door by walking through it, without saying the
password.

LOTUS needs to prove: "I know a secret whose commitment is one of the leaves of this lot's tree".
The proof reveals nothing else: not the secret, not the commitment and not which leaf.

The specific kind LOTUS uses is a **zk-SNARK**: a short, non-interactive proof that is quick to check.

- **Circuit.** The statement is written as a program of arithmetic constraints over the BN254 field.
  LOTUS writes it in the Circom language (section 7.5).
- **Public and private inputs.** Public inputs are seen by the checker, such as the tree's root.
  Private inputs, called the witness, stay with the prover, such as the secret and the Merkle path.
- **Groth16.** The proof system. A Groth16 proof is three elliptic-curve points, a few hundred bytes,
  and checking it takes the same short time however large the circuit is.
- **Trusted setup.** Groth16 needs a one-time setup that produces a proving key and a verification
  key. The setup uses random values that must be destroyed afterwards, sometimes called toxic waste:
  anyone who kept them could forge proofs. A public setup with many participants is safe if any one of
  them destroyed their part.

### 3.7 Nullifiers

Anonymous proofs create a new problem: if nobody knows who sent a response, how do you stop one person
responding a hundred times? A **nullifier** solves it. It is a hash of the prover's secret and a
**topic**, such as a recall:

```
nullifier = Poseidon(secret, topic)
```

The proof shows the nullifier was computed correctly. The same secret on the same topic always gives
the same nullifier, so the ledger can refuse a second use. A different topic gives an unrelated
nullifier, so two responses to different recalls can't be linked. The idea comes from Zerocash, which
uses it to stop anonymous coins being spent twice [5].

### 3.8 Shamir secret sharing

Shamir secret sharing splits a secret into pieces so that a chosen number of pieces recover it, and
fewer reveal nothing. LOTUS uses 2 of 3.

The idea for 2 of 3: draw a straight line whose height where it crosses the y-axis is the secret. Give
each guardian one point on the line, at x = 1, 2 and 3. Any two points fix the line, and so the
secret. One point alone fits every possible line, so it reveals nothing. LOTUS does this with numbers
in a prime field, not real numbers, which makes the "reveals nothing" exact.

### 3.9 Encryption and signatures

| Technique      | What it does                                                               | Where LOTUS uses it                       |
| -------------- | -------------------------------------------------------------------------- | ----------------------------------------- |
| AES-256-GCM    | Fast symmetric encryption that also detects tampering                      | The patient vault, documents, report text |
| RSA-OAEP       | Public-key encryption: anyone can encrypt, only the key holder can decrypt | Wrapping the key of a side-effect report  |
| PBKDF2-SHA-256 | Turns a passphrase into a key, slowly, so guessing is expensive            | The patient vault key, at 600,000 rounds  |
| scrypt         | A deliberately slow password hash that also uses lots of memory            | Staff passwords                           |
| ECDSA P-256    | Digital signatures that anyone can check with a public key                 | Dispense receipts                         |

A side-effect report uses **hybrid encryption**: the phone encrypts the text with a fresh AES key, then
encrypts that key with the safety authority's RSA public key. Only the authority can read it.

### 3.10 Supporting tools

- **IPFS** stores files addressed by a hash of their content (a CID). If a file changes, its address
  changes, so a stored address pins down the exact file.
- **Hyperledger FireFly** is middleware between applications and Fabric. It offers an API for calling
  chaincode, records every operation, and turns ledger events into a stream.
- **Hyperledger Caliper** is a benchmarking tool for blockchains. It sends transactions at set rates
  and measures throughput and latency.
- **Progressive web app (PWA).** A website that installs to a phone's home screen and works offline,
  using a service worker that caches the app's files.

## 4. The idea

### 4.1 In plain words

Think of a cloakroom. It keeps each coat against a ticket number, not the owner's name. If a coat is
found damaged, the cloakroom posts the ticket number on a board, and only the person holding that
ticket knows it is theirs.

LOTUS works the same way, with two differences. The patient's phone creates the ticket, a commitment,
so nobody can link two of a patient's tickets together. And the patient can later prove they hold a
ticket on the board, with a zero-knowledge proof, without showing which one.

### 4.2 Who takes part

| Participant  | What they do                                             | What they can see                                          |
| ------------ | -------------------------------------------------------- | ---------------------------------------------------------- |
| Manufacturer | Registers lots and ships them                            | Its own lots and shipments                                 |
| Distributor  | Receives and forwards stock                              | Its own stock and shipments                                |
| Pharmacy     | Receives stock and dispenses against prescriptions       | Its own stock, and the patients it serves in person        |
| Prescriber   | Issues prescriptions, called permits                     | The permits it issued                                      |
| Regulator    | Recalls lots, reads safety reports, sees regional counts | Recalls, encrypted reports, counts with small cells hidden |
| Auditor      | Reads the command journal                                | Every organization's operations, read only                 |
| Operator     | Approves organizations and invites staff                 | Organizations and staff accounts                           |
| Patient      | Keeps an encrypted vault on their phone                  | Their own medicines and recalls                            |
| Guardian     | Holds a piece of a patient's secret, for recovery        | One piece, which reveals nothing alone                     |
| Anyone       | Checks a pack at `/verify`                               | A lot's registration, expiry, recall status and custody    |

### 4.3 Who learns what

| Step      | What happens                                                  | Who learns what                                              |
| --------- | ------------------------------------------------------------- | ------------------------------------------------------------ |
| Prescribe | A prescriber issues a permit for a product and quantity       | The ledger stores only a hash of the permit's secret         |
| Dispense  | The pharmacy records the patient's commitment against the lot | The ledger learns a unit of the lot went out, not to whom    |
| Recall    | A regulator recalls the lot                                   | Everyone, publicly                                           |
| Match     | Each phone looks for its own commitments in the public feed   | Nobody: nothing is sent                                      |
| Respond   | The phone proves it received the lot, through a relay         | The regulator learns some recipient responded, not which one |

## 5. How it works, step by step

This section follows one pack of medicine from the factory to an anonymous response. Each step says
what happens, what the ledger stores and why it is done that way. Section 7 gives the exact rules.

```
Manufacturer ──▶ Distributor ──▶ Pharmacy ──▶ Patient's phone
  register lot    ship / receive    dispense     shows a one-time code
                                       │
                                       ▼
                         pending record ──seal──▶ lot's Merkle tree
                                                        │
 Regulator ── recall ──▶ public feed ◀──────────────────┘
                              │
                              ▼
          Each phone matches its own codes, on the device
                              │
                              ▼
     Groth16 proof ──▶ relay ──▶ chaincode checks floor, proof and nullifier
```

### 5.1 Setting up the network

An operator signs in once, from the computer running LOTUS, and creates the first account. The
operator then registers each organization with its type, region and facility, and invites its staff
by single-use link. Each staff member gets a ledger identity, so every action they take is signed as
them.

### 5.2 A lot is registered

The manufacturer registers a lot with its product code (NDC, GTIN or a local code), lot number,
quantity and expiry, and can attach a certificate. The lot's id is a SHA-256 hash of the manufacturer,
code type, product code and lot number, so the same lot can't be registered twice. The quantity
becomes the manufacturer's available stock. A lot's identity, expiry and recall status are public; its
quantities are not.

### 5.3 Custody moves through the supply chain

Every handover takes two steps. The sender ships, which moves units into transit, and the receiver
accepts or rejects. Accepting credits the receiver, and rejecting returns the units to the sender.
Each side signs its own step, so neither can claim a handover the other didn't agree to.

Each organization holds stock in buckets: available, quarantine, in transit, inbound, dispensed,
returned and shrinkage. Returns travel the same two-step way. Recalled or expired stock can only move
as a return, which takes from quarantine first and lands in the receiver's quarantine. Losses are
recorded with a reason and evidence, and can't be edited. A pharmacy can never account for more units
than it accepted, which the ledger checks on every fill.

_Why:_ two-sided custody is what makes the trail trustworthy. With one-sided records, any party could
rewrite where stock went.

### 5.4 A prescription is issued

A prescriber issues a permit for a product, quantity and expiry. The permit's secret goes to the
patient as a private link, and the ledger stores only its Keccak-256 hash, called the holder
commitment. The link carries the secret after the `#` in the address, a part browsers never send to a
server.

A permit can be filled in parts until its balance runs out. The first pharmacy to fill it is bound to
it. To move it, that pharmacy transfers it to another pharmacy, which needs the patient's credential.

_Why:_ a hash lets the ledger check the secret without storing it, so a leaked ledger can't be used to
fill prescriptions.

### 5.5 The pharmacy dispenses

The patient app's **Code** screen shows a QR code for 3 minutes. It holds the permit's id and secret
and a fresh commitment, and nothing that identifies the patient. The pharmacist scans it, picks the
shelf lot and records the fill. The phone notices the fill in the feed and confirms it.

The commitment for the patient's fill number `i` is

```
nonce_i      = Poseidon(secret, i)
commitment_i = Poseidon(secret, nonce_i)
```

where `secret` is a random number in the BN254 field that never leaves the phone. Each fill uses the
next `i`, so two fills from one patient produce unrelated numbers. A phone that holds the secret can
recompute every commitment it ever made by counting `i` up from zero.

The fill writes a **pending record** for the commitment, marks the commitment used so it can't be
replayed, lowers the permit balance and the pharmacy's stock, and returns a receipt. The API signs the
receipt with ECDSA, and the patient adds it to their vault, where the signature is checked. The permit
secret travels to the chaincode as Fabric transient data, so it is never written into a block.

_Why:_ Poseidon keeps the proof in step 5.9 cheap. Deriving each commitment from the secret, instead
of from fresh random numbers, is what lets a recovered phone find its old fills again.

### 5.6 Fills are sealed into the lot's tree

A separate **seal** transaction, which the API runs every 2 seconds, adds pending records to the lot's
Merkle tree (section 3.4).

The seal names the fills it is adding, up to 200 at a time, sorts them by commitment and appends them.
It records the new root and how many leaves it covers, and deletes the pending records. Sealing a fill
twice does nothing, so a seal sent with a stale list is harmless.

_Why two steps:_ a lot's tree is one key in world state. If every fill updated it, two pharmacies
filling the same lot in the same block would read the same version of that key, and the second would
fail validation as a read conflict (section 3.3). A shared lot then managed about one fill per block.
Now a fill writes only keys of its own, so fills from different pharmacies never collide. The seal
reads each named fill directly, because Fabric repeats a range scan when it validates a transaction,
and any fill arriving in between would invalidate the seal.

_Why sort:_ fills enter the tree in commitment order, which is random, so a leaf's position no longer
reveals when it was dispensed.

_Why not one tree per pharmacy:_ that would also remove the collisions, but a proof would then reveal
which pharmacy's tree it came from, and shrink the crowd to that pharmacy's patients.

### 5.7 A regulator recalls the lot

The regulator recalls a lot with a class (I, II or III), a reason and instructions for patients, and
can attach a notice. The recall is permanent and public, and blocks any further dispensing of the lot.
A fill racing the recall read the lot before it changed, so it fails validation.

A recall can also start from evidence. When anonymous side-effect reports raise a safety signal (step
5.10), the regulator can recall from that signal. Recall notices from outside sources can also be
imported, and the replay lab shows how many records a product-wide recall would reach compared with
the exact lots.

### 5.8 The phone finds out, privately

While the patient app is open, it downloads the public feed every 30 seconds: lots, recalls, the
sealed leaves of every tree, pending fills and the list of roots. It recomputes the patient's own
commitments and looks for them in the feed. If one sits in a recalled lot, the phone shows the alert.

Nothing about the patient is sent. Every phone downloads the same feed, so the server can't tell who
matched. Pending fills are matched too, so an alert never waits for a seal. Public recall notices show
even before the vault is unlocked, so a patient who hasn't signed in still sees that a recall exists.

_Why on the phone:_ the server never needs to know who received what. This is the pattern used by
privacy-preserving contact tracing [6, 7], applied to recorded dispensing events instead of Bluetooth
contacts.

### 5.9 The patient responds anonymously

The patient says what they did: stopped taking it, returned it, or consulted a professional. The phone
builds a Groth16 proof (section 3.6) that shows, without revealing the secret or which leaf is theirs:

1. The sender knows a secret whose commitment is a leaf under one of the lot's recorded roots.
2. The nullifier `Poseidon(secret, topic)` was computed correctly. The topic is the recall, so each
   patient has exactly one nullifier per recall (section 3.7).
3. The response is bound to the proof, so nobody in between can change it.

The proof goes to the API's anonymous relay, which submits it as one shared identity, so the ledger
can't tell senders apart. The chaincode then:

- checks that the root was recorded for this lot;
- **refuses the proof if that root covers fewer than five records**, the anonymity floor;
- checks the nullifier hasn't been used, and verifies the proof;
- stores the nullifier and counts the response.

A second response from the same patient carries the same nullifier and is refused, even though the
regulator never learns who sent either one.

_Why the floor:_ a proof hides its sender among the lot's recipients and no further. If a lot reached
four people, a response hides its sender among four. The chaincode enforces the floor, so a modified
app can't skip it. The phone checks the same rule first, and if a lot is too small or a fill is still
pending, it says so in plain language and points the patient to their pharmacist. Five matches the
rule LOTUS already uses for regional counts.

### 5.10 Side-effect reports and the safety picture

A patient can report a side effect for any medicine in their vault, with a severity from 1 to 5 and a
description. The phone encrypts the description to the safety authority's key (section 3.9), uploads
it anonymously and binds it to a proof by its hash. Here the nullifier's topic is the lot, so each
patient can report once per lot. When a lot collects three reports, the ledger raises a safety signal.

The regulator sees responses, reports and dispense counts by region. A region with fewer than five
records is hidden, and when hiding one region would let it be worked out by subtracting from the
total, the next smallest is hidden too.

### 5.11 Losing a phone

The patient's secret is split 2 of 3 with Shamir sharing (section 3.8). Each guardian keeps one share
in their own browser vault, and an encrypted backup holds the patient's prescriptions and receipts.

To recover, the patient brings two shares and the backup to a fresh browser. Fills made after the
backup are found again by recomputing commitments from the secret (section 7.4), so recall alerts keep
working.

_Why:_ there is deliberately no central account to reset. Guardians replace the account, without
giving any one person the secret.

### 5.12 Checking a pack

Anyone can scan or type a product code and lot number at `/verify`, with no sign-in, and see the lot's
registration, expiry, recall status and custody trail.

## 6. Inside each layer

```
 Browser                          API (Express)                    Docker network
 ───────                          ─────────────                    ──────────────
 Staff console ─── session ─────▶ sign-in, commands, documents ─┬─▶ FireFly ──▶ FabConnect ─┐
 Patient app ──── no session ───▶ anonymous relay, public feed  │                            ▼
 Guardian vault                   sealer, live ledger stream    ├─▶ Fabric Gateway ──▶ peers + chaincode
 Public verify                    SQLite (staff, sealed files)  └─▶ IPFS (ciphertext only)   + orderer
```

| Path              | What it holds                                                                  |
| ----------------- | ------------------------------------------------------------------------------ |
| `apps/web`        | The staff console, patient app, guardian vault, public pages and design system |
| `apps/api`        | Sign-in, commands, documents, the anonymous relay, the sealer, ledger adapters |
| `packages/domain` | Every business rule, as one engine                                             |
| `packages/zk`     | The circuit, proving files, Merkle tree, commitments and secret sharing        |
| `chaincode`       | The Fabric contract, a thin wrapper around the engine                          |
| `network`         | The Docker network and the tool that starts, stops and inspects it             |
| `bench`           | The Caliper benchmark                                                          |
| `research`        | Security simulations, the real-world data pipeline and the recall replay       |

### 6.1 The patient's phone

The patient app is a progressive web app that installs to the home screen and works offline. Its vault
holds the patient secret, permits, receipts, guardian arrangements and settings. It is encrypted with
AES-256-GCM under a key derived from the patient's passphrase with PBKDF2-SHA-256 at 600,000 rounds,
and stored in the browser's IndexedDB.

Matching runs on the phone (step 5.8). Proving runs in a background worker, using the circuit's
WebAssembly file and proving key, which the app keeps offline. A full proof was generated and accepted
by the chaincode in 2.8 seconds on a desktop browser. While one of the patient's own fills waits for
its seal, the app checks the feed every 3 seconds instead of every 30.

The patient app is available in English, Hindi, Kannada and Telugu.

### 6.2 The web app

One React application serves four audiences: staff, patients, guardians and the public. The staff
console shows each role only its own sections:

| Role         | Sections                                                            |
| ------------ | ------------------------------------------------------------------- |
| Manufacturer | Lots, shipments, inventory, returns, losses, documents              |
| Distributor  | Incoming, outgoing, inventory, returns, losses, documents           |
| Pharmacy     | Counter, incoming, inventory, returns, losses, transfers, documents |
| Prescriber   | Issue permit, active permits                                        |
| Regulator    | Investigations, recalls, regional view, recall sources, replay lab  |
| Operator     | Organizations, staff access, integrations, audit                    |
| Auditor      | Inventory, integrations, audit                                      |

Every role also has an overview of its live records and next actions.

The interface never shows success before the ledger commits. A command confirms only when the API
returns, keeps one request id across retries, and turns errors into plain language. The console
follows the ledger live through a server-sent event stream.

### 6.3 The API

The API, built on Express, has five jobs:

- **Staff sign-in.** Passwords use scrypt with a per-user salt, staff join by single-use invitation,
  and sessions use cookies with CSRF tokens.
- **Commands.** Each staff command runs on the ledger as that person's identity.
- **The anonymous relay.** Patients have no session. Proofs and encrypted reports arrive here, and are
  submitted as one shared relay identity.
- **The sealer.** Every 2 seconds it reads pending fills through a small dedicated query, not the
  whole feed, and seals them. A lot whose seal fails is retried on the next pass without holding up
  the others, and a pass ends at once if the ledger can't be reached.
- **Documents.** Files are encrypted with AES-256-GCM before they leave the API, so IPFS only ever
  receives ciphertext. The ledger stores the plaintext hash, the ciphertext hash and the IPFS address,
  and the browser re-hashes every download and refuses a file that doesn't match. A document id can
  be registered only once, and the API refuses to serve a file whose ledger record no longer matches
  it.
- **Errors.** A rule or request error comes back with its code, message and status. Any other failure
  returns a generic server error, and its details go only to the server log.

The API serves all patients one cached copy of the public feed, refreshed at most every 5 seconds. Its
own database, SQLite, holds staff accounts, sessions, invitations, encrypted files and the command
journal; nothing in it identifies a patient.

### 6.4 The rule engine

Every business rule lives in one package, `packages/domain`, as one function:
`execute(repository, actor, command, payload, requestId, options)`. A repository only offers `get`,
`put`, `delete` and `list(prefix)`. The Fabric chaincode implements it over world state, and the API
implements it over SQLite for development. The rules therefore can't behave differently in tests and
on the ledger, and development needs no Docker.

For every command, the engine:

1. checks the request id is well formed;
2. returns the stored result if this request id was already run with the same content, and refuses it
   if the content differs;
3. checks the actor and their organization are registered and active;
4. runs the command, which reads through a transaction-local view and stages its writes;
5. stores a record of the command and its result, then writes everything at once.

If any check fails, nothing is written.

### 6.5 The ledger: Hyperledger Fabric

- **Fabric 3.1, two organizations, Raft ordering.** The endorsement policy requires both organizations'
  peers, so neither can write or rewrite history alone.
- **Chaincode as a service.** The contract runs in its own container. It maps each caller's
  certificate to a LOTUS actor, then calls the rule engine; it holds no rules of its own.
- **Read conflicts.** When a transaction fails validation for a read conflict, it wrote nothing, so the
  API resubmits it, up to 6 attempts, after a random delay that grows with each attempt. Two-phase
  accumulation (step 5.6) removes these conflicts for shared lots.

### 6.6 FireFly and IPFS

FireFly sits between the API and Fabric. Most commands go through it, because it keeps a record of
every operation and indexes ledger events for the live console. Commands that carry permit secrets
skip it and go straight through the Fabric Gateway as transient data, so FireFly never stores a
secret. FireFly is optional: the API also runs on the Gateway alone.

IPFS stores encrypted documents, such as certificates, recall notices and report descriptions, on a
private node.

## 7. Technical reference

### 7.1 Commands

Every change to the ledger is one of these commands. "Relay" is the anonymous relay identity.

| Command              | Who                                            | What it checks                                                                                                                                                                                                               | What it writes                                                     |
| -------------------- | ---------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------ |
| `createOrganization` | Operator                                       | A business type (not operator)                                                                                                                                                                                               | An organization                                                    |
| `registerActor`      | Operator                                       | A known role, an active organization of that type, a new id                                                                                                                                                                  | A staff actor                                                      |
| `revokeActor`        | Operator                                       | Not the operator's own access                                                                                                                                                                                                | The actor, marked inactive                                         |
| `registerDocument`   | Manufacturer, distributor, pharmacy, regulator | A new document id, a valid SHA-256 digest, and storage details when the file is on IPFS                                                                                                                                      | A document record                                                  |
| `registerLot`        | Manufacturer                                   | A new lot id, a positive quantity, an expiry in the future                                                                                                                                                                   | The lot and the manufacturer's stock                               |
| `ship`               | Manufacturer, distributor, pharmacy            | An active stock holder as recipient, not itself; recalled or expired stock only as a return; enough stock                                                                                                                    | A pending shipment; units move into transit                        |
| `receive`            | The named recipient                            | The shipment exists and is still pending; accept or reject                                                                                                                                                                   | Units credited to the recipient, or returned to the sender         |
| `shrinkage`          | Manufacturer, distributor, pharmacy            | Enough stock in the bucket, a reason                                                                                                                                                                                         | A loss record                                                      |
| `quarantine`         | Manufacturer, distributor, pharmacy            | Enough available stock                                                                                                                                                                                                       | Units moved from available to quarantine                           |
| `issuePermit`        | Prescriber                                     | A positive quantity, an expiry in the future, a 32-byte holder commitment                                                                                                                                                    | A permit                                                           |
| `transferPermit`     | The bound pharmacy                             | Not expired or exhausted, the patient's credential, another active pharmacy                                                                                                                                                  | The permit, bound to the new pharmacy                              |
| `dispense`           | Pharmacy                                       | Lot not recalled or expired; permit found, current, for this product, unlocked by its secret, bound here or unbound, with enough balance; an unused commitment; the lot accepted here; stock never exceeds what was accepted | A pending fill, a used marker, a receipt; permit and stock updated |
| `dispenseBatch`      | Pharmacy                                       | 1 to 50 fills, each checked as above; any failure cancels all                                                                                                                                                                | As `dispense`, for each fill                                       |
| `seal`               | Relay                                          | 1 to 200 commitments; the lot exists; stale or padded commitments are skipped                                                                                                                                                | Leaves, the new root and tree; pending fills deleted               |
| `recall`             | Regulator                                      | The lot isn't already recalled; class 1, 2 or 3                                                                                                                                                                              | A permanent recall; the lot marked recalled                        |
| `acknowledge`        | Relay                                          | The recall exists; the root was recorded and covers at least the floor; action 1–3; unused nullifier; valid proof                                                                                                            | The nullifier; the recall's response counts                        |
| `report`             | Relay                                          | As above, with severity 1–5 and a 64-character report digest                                                                                                                                                                 | The nullifier, a report; the lot's counts and safety signal        |

Commitments and nullifiers are accepted only in plain decimal form, with no leading zeros, so one
number can never be stored under two ledger keys. Errors come back as a code, a plain message and an
HTTP status, for example `ANONYMITY_FLOOR` or `PERMIT_EXHAUSTED`. The engine raises an event for each change, such as `Dispensed`, `FillsSealed`,
`RecallIssued` and `SafetySignal`, which the live console shows.

### 7.2 Records

| Record          | Key                                  | Fields                                                                                                                                                                     |
| --------------- | ------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Organization    | `org:<id>`                           | id, name, type, region, facility, active                                                                                                                                   |
| Actor           | `actor:<id>`                         | id, organization, role, name, active                                                                                                                                       |
| Lot             | `lot:<id>`                           | id, name, code, code type, lot number, expiry, quantity, manufacturer, certificate, registered at, report count, severity sum, safety signal, current tree segment, recall |
| Stock           | `stock:<lot>:<organization>`         | fills, and the buckets: available, quarantine, in transit, inbound, dispensed, returned, shrinkage                                                                         |
| Shipment        | `shipment:<id>`                      | lot, from, to, quantity, status, kind (shipment or return), source bucket, manifest, created, reason, resolution                                                           |
| Loss            | `adjustment:<id>`                    | lot, organization, quantity, bucket, reason, time                                                                                                                          |
| Permit          | `permit:<id>`                        | code, code type, balance, quantity, expiry, prescriber, holder commitment, bound pharmacy, created                                                                         |
| Pending fill    | `pending:<lot>:<commitment>`         | lot, commitment                                                                                                                                                            |
| Leaf            | `leaf:<lot>:<segment>:<index>`       | lot, commitment, index, segment                                                                                                                                            |
| Tree            | `tree:<lot>:<segment>`               | size, depth, frontier nodes, root                                                                                                                                          |
| Root            | `root:<lot>:<segment>:<root>`        | time recorded, number of leaves it covers                                                                                                                                  |
| Receipt         | `receipt:<id>`                       | lot, pharmacy, region, quantity, commitment, time                                                                                                                          |
| Used commitment | `used:<commitment>`                  | the receipt                                                                                                                                                                |
| Recall          | `recall:<id>`                        | lot, class, reason, instructions, from a signal, notice, regulator, issued, responses, responses per action                                                                |
| Report          | `report:<id>`                        | lot, severity, encrypted document, digest, time                                                                                                                            |
| Spent nullifier | `nullifier:<network>:<kind>:<value>` | the request that spent it                                                                                                                                                  |
| Document        | `document:<id>`                      | name, digest, owner, public, type, storage, IPFS address, ciphertext digest                                                                                                |
| Command         | `command:<request id>`               | content fingerprint, actor, stored result                                                                                                                                  |

The receipt records which pharmacy dispensed, which is needed for regional counts, but receipts are
only visible to that pharmacy and the regulator. The public feed is built from fixed lists of allowed
fields: lots (identity, expiry, recall), recalls (class, reason, instructions, notice, time), leaves,
pending fills and root keys. A new field stays private unless someone adds it to a list on purpose.

### 7.3 API endpoints

All endpoints are under `/api`. Staff endpoints need a session and a CSRF token; public and anonymous
endpoints need neither.

| Endpoint                                               | Who               | Purpose                                                                    |
| ------------------------------------------------------ | ----------------- | -------------------------------------------------------------------------- |
| `GET /session`, `POST /login`, `POST /logout`          | Staff             | Sign in and out                                                            |
| `POST /setup`                                          | First user        | Create the operator account, from the local computer only                  |
| `POST /invitations`, `GET /invitations`                | Operator          | Invite staff, and list invitations                                         |
| `GET /invitations/:token`, `POST /join`                | Invitee           | Read and accept an invitation                                              |
| `GET /workspace`                                       | Staff             | The role's view of the ledger                                              |
| `POST /commands`                                       | Staff             | Run a command (section 7.1)                                                |
| `GET /audit`                                           | Operator, auditor | The command journal                                                        |
| `GET /integrations`                                    | Operator, auditor | Fabric, FireFly and IPFS details                                           |
| `POST /documents`, `GET /documents/:id`                | Staff             | Upload an encrypted file; download it, checked against the ledger's digest |
| `GET /receipts/:id`                                    | Pharmacy          | A signed dispense receipt                                                  |
| `GET /reports/:id`                                     | Regulator         | Decrypt a side-effect report                                               |
| `PUT /drafts/:id`, `GET /drafts/:id`                   | Staff             | Save and reload unsent forms                                               |
| `POST /imports/fetch`, `POST /imports`, `GET /imports` | Regulator         | Import outside recall notices                                              |
| `POST /sandbox/replay`                                 | Regulator         | Run the replay lab, on the sandbox profile only                            |
| `GET /ledger/status`, `/activity`, `/stream`           | Staff             | Network health, recent commands, the live event stream                     |
| `GET /public/feed`                                     | Anyone            | The public feed the phones match against                                   |
| `GET /public/verify`                                   | Anyone            | A pack's registration, expiry, recall and custody                          |
| `GET /public/safety-key`                               | Anyone            | The safety authority's public encryption key                               |
| `POST /anonymous/upload`                               | Patients          | Upload an encrypted report description                                     |
| `POST /anonymous/ack`, `POST /anonymous/report`        | Patients          | Submit a proof through the relay                                           |

Every address is limited to 300 requests a minute.

### 7.4 Algorithms

**Lot id.** `"0x" + SHA-256(manufacturer \0 code type \0 product code \0 lot number)`.

**Commitment and nullifier.** `commitment_i = Poseidon(secret, Poseidon(secret, i))` and
`nullifier = Poseidon(secret, topic)`.

**Topic.** `Keccak-256("LOTUS:v2:<network>:<kind>:<scope>")` reduced into the BN254 field, where kind
is `ack` or `report` and scope is the recall id or lot id. Including the network keeps proofs from one
network useless on another.

**Signal.** `Keccak-256` of the ABI encoding of (kind, value, report digest), reduced into the field.
It binds the action or severity, and the report text, to the proof.

**The counter code.** A QR code holding `{ v: 1, permitId, permitSecret, commitment }`, valid for 3
minutes on screen. It contains no index and no patient identifier.

**Matching.** The phone computes the commitments for every fill index it knows, and keeps the feed's
leaves and pending fills whose commitment is in that set. A recall affects the patient if any of their
matched records is in the recalled lot.

**Discovery after recovery.** A recovered phone doesn't know which indices it used after the backup.
It computes commitments for `i = 0, 1, 2, …` and looks each up in the feed, and stops after 20
consecutive indices with no match, the same idea as wallet address discovery.

**Sealing.** For a lot, take the named commitments, remove duplicates, sort them numerically, and
append each one that still has a pending record to the current tree segment, starting a new segment at
65,536 leaves. Write each leaf, delete each pending record, then record the tree and its new root with
its size and time.

**The floor.** Look up the root's record and refuse the proof if its size is below the floor, before
verifying the proof. The patient app runs the same check against the feed first.

**Regional suppression.** Count a recall's dispense records by region. Hide every region with fewer
than five. If exactly one region is hidden, also hide the next smallest, so the hidden count can't be
recovered by subtracting from the total.

**Safety signal.** Each accepted report adds to the lot's count and severity sum. When the count
reaches three, the lot is flagged and a `SafetySignal` event is raised once.

**Idempotency.** The engine stores each command's result under its request id, with a SHA-256
fingerprint of the actor, command and payload. A repeat with the same fingerprint returns the stored
result; a repeat with different content is refused.

### 7.5 The circuit

`packages/zk/circuits/lotus_membership.circom` with a maximum depth of 16.

| Input               | Kind    | Meaning                                                 |
| ------------------- | ------- | ------------------------------------------------------- |
| `root`              | Public  | A recorded root of the lot's tree                       |
| `nullifierHash`     | Public  | The nullifier for this topic                            |
| `externalNullifier` | Public  | The topic                                               |
| `signalHash`        | Public  | The signal binding the response                         |
| `secret`            | Private | The patient's secret                                    |
| `index`             | Private | The fill number                                         |
| `depth`             | Private | How many tree levels the path really uses               |
| `pathElements`      | Private | The sibling at each level, padded to 16                 |
| `pathIndices`       | Private | Whether the node is a left or right child at each level |

The circuit computes the leaf as `Poseidon(secret, Poseidon(secret, index))`, checks that
`Poseidon(secret, externalNullifier)` equals the public nullifier, walks the path through all 16
levels, and takes the node at level `depth` as the root, which must equal the public root. The signal
is squared into a constraint so it can't be swapped. The proof is generated with snarkjs and checked by
the chaincode with the shipped verification key.

### 7.6 Configuration and constants

| Setting                 | Value                             | Where                    |
| ----------------------- | --------------------------------- | ------------------------ |
| Anonymity floor         | 5 records                         | Engine; chaincode config |
| Safety signal threshold | 3 reports                         | Engine; chaincode config |
| Regional suppression    | Under 5 records                   | Engine                   |
| Seal interval           | 2 seconds                         | API                      |
| Fills per seal          | Up to 200                         | Engine                   |
| Fills per batch         | Up to 50                          | Engine                   |
| Leaves per tree segment | 65,536 (depth 16)                 | Engine and circuit       |
| Discovery gap           | 20 indices                        | Patient app              |
| Counter code lifetime   | 3 minutes                         | Patient app              |
| Feed check              | Every 30 s, or 3 s while sealing  | Patient app              |
| Feed cache              | 5 seconds                         | API                      |
| Read-conflict retries   | Up to 6 attempts                  | API                      |
| Rate limit              | 300 requests a minute per address | API                      |
| Vault key derivation    | PBKDF2-SHA-256, 600,000 rounds    | Patient app              |

The API reads these environment variables: `PORT`, `HOST`, `LOTUS_LEDGER` (`local` or `fabric`),
`LOTUS_DATA_DIR`, `LOTUS_SANDBOX`, `LOTUS_SECURE_COOKIES`, `LOTUS_IPFS_API`, `LOTUS_WEB_DIST`,
`LOTUS_FABRIC_CONFIG` and `LOTUS_FIREFLY_CONFIG`.

## 8. Why these choices

| Choice                           | Instead of                      | Why                                                                                                    |
| -------------------------------- | ------------------------------- | ------------------------------------------------------------------------------------------------------ |
| A permissioned ledger (Fabric)   | A public chain such as Ethereum | Participants are known organizations, supply data shouldn't be public, and patients shouldn't pay fees |
| Commitments                      | Pseudonymous patient IDs        | A pseudonym links all of a patient's fills; commitments can't be linked to each other                  |
| Matching on the phone            | A server that notifies patients | A server would have to know who received what                                                          |
| Groth16 membership proofs        | Anonymous credentials (Idemix)  | LOTUS must prove membership of one lot's fills with a one-time nullifier, not facts about a credential |
| Poseidon inside the proof        | SHA-256                         | Far fewer constraints, so proofs are fast enough on a phone                                            |
| The floor enforced in chaincode  | A warning in the app            | A modified app could ignore a warning                                                                  |
| Two-phase accumulation           | One tree per pharmacy           | Per-pharmacy trees shrink the crowd to one pharmacy's patients                                         |
| Guardians with 2-of-3 shares     | A central account               | A central account would be a registry by another name                                                  |
| One rule engine for both ledgers | Separate code for each          | Rules can't drift between tests and the real ledger                                                    |
| Encrypted files on IPFS          | Files on the ledger             | Ledgers are poor at large files, and content addresses still make tampering visible                    |

The trade-off with Fabric is trust: it relies on a consortium, and outsiders can't verify the ledger
themselves as they could a public chain. LOTUS accepts that, because medicine supply already runs
through regulators and licensed organizations.

## 9. Evaluation

### 9.1 Correctness

| Suite            | Tests | Runs against                                          |
| ---------------- | ----- | ----------------------------------------------------- |
| Rule engine      | 53    | The rule engine, including real proofs                |
| Zero knowledge   | 18    | The real circuit and prover                           |
| Chaincode        | 12    | The Fabric contract                                   |
| API              | 56    | The HTTP API on the local ledger                      |
| Web              | 184   | Components and client logic                           |
| Evaluation       | 87    | The Python evaluation pipeline, offline, 99% of lines |
| Live Fabric      | 11    | The running network, through the Gateway and FireFly  |
| Browser journeys | 3     | Every role, through the real interface                |

All pass. The three browser journeys (supply chain, patient, and care and safety) pass both on the
local ledger and on real Fabric, FireFly and IPFS, with real proofs verified in chaincode. One test
records every ledger key that two fills at different pharmacies read and write, and confirms they share
none.

Continuous integration runs on every change to the main branch: type checking, every unit suite and a
production build, then a fresh Fabric network on which the live tests run. A separate workflow runs the
evaluation tests with coverage and mutation testing on every pull request that changes the evaluation
code (section 9.6). The browser journeys are run locally, on the local ledger and on Fabric, but are
not yet part of continuous integration.

### 9.2 Security simulations

Six attacks run against the real rule engine and prover, in `research/redteam`.

| Attack                                       | Result         | Finding                                                     |
| -------------------------------------------- | -------------- | ----------------------------------------------------------- |
| Link two fills of one patient                | Resisted       | The best classifier reaches 51.0%, against 50% for guessing |
| Match a counter visit by timing              | Residual risk  | See below                                                   |
| Identify a rare drug in a small region       | Mitigated      | Cells under five are hidden, and none can be worked out     |
| Pharmacy and prescriber pool guardian shares | Trust boundary | Works only if the patient names both as guardians           |
| One patient files many reports               | Resisted       | The second proof shares a nullifier and is refused          |
| The regulator's view leaks an identifier     | Resisted       | None in 73 fields inspected                                 |

**Timing at real pharmacy volumes.** Someone watching a pharmacy counter could look for a fill
committed at the same moment as a visit. Using 12 months of NHS England data for 11,092 pharmacies,
with a median of 17.6 prescription forms per open hour, 64.5% of fills would be unique if submitted
immediately (57–77%, depending on assumed opening hours), and 1.7% with 15-minute batches (1–7%). A
quiet pharmacy needs batches of about 36 minutes to stay under 1%. The data is monthly, so hourly rates
assume opening hours and randomly spread visits.

![Share of fills identifiable by timing, at real pharmacy volumes](../research/real-world-reports/findings/timing-at-real-pharmacy-volumes.png)

### 9.3 Real-world evidence

Three public sources were used. Each file's address, retrieval date and checksum is recorded in
`research/real-world-reports/SOURCES.json`.

| Source                              | Used for                                     |
| ----------------------------------- | -------------------------------------------- |
| FDA drug recall reports [8]         | Lots per recall, and packs in a recalled lot |
| NHS England pharmacy dispensing [9] | Real dispensing volume at each pharmacy      |
| MHRA medicine recall notices [10]   | How often a recall reaches patient level     |

**How small are recalled lots?** Of 642 FDA prescription recalls that name one lot with a count of
packs, the median lot held 4,058 packs, and the smallest tenth held 50 or fewer. What matters for
privacy is how many enrolled patients a lot reaches:

| Share of a lot's packs held by enrolled patients | Lots under 5 | Lots under 20 | Lots under 100 |
| ------------------------------------------------ | ------------ | ------------- | -------------- |
| 1%                                               | 21.2%        | 38.5%         | 72.0%          |
| 5%                                               | 12.8%        | 20.2%         | 38.5%          |
| 25%                                              | 5.0%         | 11.8%         | 20.2%          |
| 100%                                             | 2.3%         | 5.0%          | 12.8%          |

This is the evidence for the anonymity floor: while few patients are enrolled, many lots would give a
response very little cover.

![Recalled lots below the anonymity floor, by enrolment](../research/real-world-reports/findings/anonymity-by-lot-size.png)

**How the numbers were produced.** FDA reports describe lots in free text, so a parser extracts lot
numbers and "all lots" recalls; it was right on 55 of 60 random records checked by hand (92%), and its
errors mostly count too few lots, so the small-lot shares above lean low. A pack is taken as one
dispense. MHRA depth comes from phrases like "pharmacy and wholesaler level"; the rule was checked by
hand against every patient-level match, which caught notices such as "this is not a patient level
recall". NHS volumes are prescription forms per pharmacy per month, turned into hourly rates under
assumed opening hours.

### 9.4 Recall accuracy on real recalls

200 real FDA prescription recalls were replayed through the real rule engine and the patient app's own
matching code. FDA reports supply which lots each recall covered. Patients are simulated, because no
public dataset records who received which lot: 150 per recall, each with 1 to 6 fills, across 12 lots
per product of equal size. A wrong scan is written to the ledger as a wrong record, and a lost phone
that guardians recover goes through the real restore path, so every error is one the code actually
made.

| Method                       | Lost phones | Wrong lot scanned | Precision | Sensitivity | Accuracy |
| ---------------------------- | ----------- | ----------------- | --------- | ----------- | -------- |
| Product-code matching        | 5%          | 0.5%              | 48.6%     | 97.9%       | 49.1%    |
| LOTUS                        | 5%          | 0.5%              | 99.8%     | 98.7%       | 99.3%    |
| LOTUS with existing channels | 5%          | 0.5%              | 99.8%     | 100.0%      | 99.9%    |
| Product-code matching        | 20%         | 2%                | 48.4%     | 98.1%       | 48.9%    |
| LOTUS                        | 20%         | 2%                | 99.2%     | 95.5%       | 97.5%    |
| LOTUS with existing channels | 20%         | 2%                | 99.2%     | 99.9%       | 99.6%    |

Precision is the share of alerts that reach someone affected, sensitivity is the share of affected
people who are alerted, and accuracy is the share of all patients handled correctly. Guardians are
assumed to recover 80% of lost phones, and product-code matching is assumed to find 85% of fills
through linked records. With 6 or 24 lots per product, product-code precision moves between 66.0% and
33.8%, while LOTUS stays at 99.8%. With no failures injected, LOTUS scores exactly 100%, which the
replay checks on every run. The brackets in the full results are 95% intervals from resampling the
recalls; they cover which recalls were sampled, not the assumptions.

Read these results with three cautions:

- **LOTUS matches exactly by design.** Its errors come only from the failure rates assumed, and real
  rates for wrong scans and lost phones haven't been measured.
- **Its advantage is precision, not sensitivity.** At the worst-case rates, LOTUS alone reaches fewer
  affected patients than product-code matching. That is why LOTUS belongs alongside existing recall
  channels, not instead of them.
- **Sensitivity assumes every patient is enrolled.** If only half are, LOTUS alone reaches about half.

These are not results from real patients. The full tables are in
`research/real-world-reports/findings/`.

### 9.5 Performance

Measured with Hyperledger Caliper on one laptop running every component, with two organizations and
1-second blocks.

| Operation                                   | Sustained        | p95     |
| ------------------------------------------- | ---------------- | ------- |
| Recall check, one lot                       | 800 TPS          | 8 ms    |
| Register a lot                              | 200 TPS          | 141 ms  |
| Dispense, separate lots                     | 100 TPS          | 224 ms  |
| Dispense, 25-fill batch                     | About 51 fills/s | 1581 ms |
| Dispense, one lot shared by four pharmacies | About 3 TPS      | 1050 ms |
| Dispense, one lot shared by ten pharmacies  | 8 TPS            | 1090 ms |
| Public feed, 221 lots                       | 80 TPS           | 26 ms   |
| Public feed, 9001 lots                      | 4 TPS            | 1750 ms |

**Two-phase accumulation, measured.** With a single-phase design, where every fill updated the lot's
tree, 214 of 240 concurrent fills on one shared lot were rejected for read conflicts, and the lot took
under 1 fill per second. With two phases:

| Pharmacies on one lot | Send rate | Fills/s, single phase | Fills/s, two phases | Failed fills, two phases |
| --------------------- | --------- | --------------------- | ------------------- | ------------------------ |
| 4                     | 4 TPS     | 0.5                   | 2.59                | 28 of 80                 |
| 4                     | 8 TPS     | 0.82                  | 3.19                | 96 of 160                |
| 10                    | 4 TPS     | not measured          | 4.31                | 0 of 80                  |
| 10                    | 8 TPS     | not measured          | 8.07                | 0 of 160                 |

All 430 fills in the ten-pharmacy run were sealed, with no failed seal. The limit is now about one fill
per pharmacy per block, because each fill still updates that pharmacy's own stock record. That is far
above real traffic of about 18 prescription forms per pharmacy per hour.

**The feed grows with the ledger.** After the full benchmark it was 4.95 MB, or about 1.0 MB
compressed, and every patient downloads all of it.

Every round is in [the benchmark results](benchmarks/README.md).

### 9.6 Test quality

Passing tests show the code does what the tests check; mutation testing shows whether the tests would
notice if it didn't. A tool makes many small deliberate changes to the code, called mutants (a `+`
becomes a `-`, a condition is flipped, a value is replaced), and counts how many make at least one
test fail.

For the Python evaluation pipeline, mutmut made 2,575 mutants across its seven modules. The tests
caught 2,066 and timed out on 2 more (a timeout also counts as caught), so 80.3% were detected, and
none was left without a test that runs it. Of the 507 that survived, 442 only change how a figure is
drawn, such as a color or a label's position, which the tests deliberately don't pin. The rest are
triaged one by one in `research/evaluation/MUTATION.md`. The same run on continuous integration gives
identical counts. The evaluation tests also cover 99% of the pipeline's lines, all but the lines that
start each script.

The TypeScript rule engine, circuit code and API are tested with real proofs, real HTTP requests and a
live Fabric network, but are not yet mutation-tested (section 12).

## 10. Security: what is protected, and where it stops

### 10.1 What LOTUS protects

| Asset                                | Why it matters                                   | How it is protected                                                |
| ------------------------------------ | ------------------------------------------------ | ------------------------------------------------------------------ |
| The link between a patient and a lot | Reveals medication, and often a condition        | Only commitments reach the ledger, and matching stays on the phone |
| The patient's secret                 | Opens every commitment the patient has           | Never leaves the phone, except as guardian shares                  |
| Permit secrets                       | Whoever holds one can fill the prescription      | Hashed on the ledger, and sent as transient data                   |
| Side-effect descriptions             | Health information that may identify the writer  | Encrypted on the phone to the safety authority's key               |
| Ledger integrity                     | Custody, recalls and signals must be trustworthy | Both organizations endorse every transaction                       |

### 10.2 Who is trusted with what

| Participant            | Trusted for                                     | Not trusted with                        |
| ---------------------- | ----------------------------------------------- | --------------------------------------- |
| Patient's phone        | The patient's own secret                        | Anyone else's data                      |
| Pharmacy, prescriber   | Honest records; they see the patient in person  | Learning what happens after the counter |
| Regulator              | Issuing recalls, reading encrypted reports      | Knowing who the affected patients are   |
| Fabric organizations   | Endorsing by policy                             | Rewriting history alone                 |
| API and relay operator | Availability, and the encrypted files it stores | Patient identity or proof contents      |
| Anyone else            | Nothing                                         | Anything beyond the public feed         |

### 10.3 What each guarantee rests on

| Guarantee                               | Mechanism                                              | Evidence                                           |
| --------------------------------------- | ------------------------------------------------------ | -------------------------------------------------- |
| No patient identifier on the ledger     | Permits and fills hold only hashes and commitments     | No identifier in 73 fields of the regulator view   |
| Fills can't be linked to each other     | Each commitment uses a different index                 | A classifier does no better than guessing          |
| Checking for recalls reveals nothing    | Matching runs on the phone against a shared feed       | No request is specific to a patient                |
| One response per patient and topic      | Nullifiers stored by the chaincode                     | Repeats refused, on the local ledger and on Fabric |
| A response comes from a real recipient  | A Groth16 proof verified in the chaincode              | Circuit and engine tests with real proofs          |
| Nobody can change a response in transit | The signal is bound into the proof                     | Circuit tests                                      |
| A response hides among at least five    | The anonymity floor, checked before the proof          | Engine, API and live Fabric tests                  |
| Nobody joins a lot after its recall     | A recall blocks dispensing                             | Engine tests                                       |
| No single organization forges a record  | Both organizations must endorse                        | The endorsement policy                             |
| Small regional counts stay hidden       | Suppression under five, plus a second cell when needed | 20.6% of cells would otherwise show 2 or fewer     |
| One number, one ledger key              | Commitments and nullifiers only in plain decimal form  | Engine tests, including real proofs                |
| A document can't be taken over          | An id is registered once; downloads recheck the record | Engine and API tests                               |

### 10.4 Where it stops

- **The pharmacy knows who it served.** A pharmacist sees the patient and the lot. LOTUS stops that
  knowledge becoming a shared, searchable registry, but can't remove it.
- **The floor counts records, not people.** One patient with five fills looks like five records. A
  dishonest pharmacy could pad a lot with fake fills, though it would spend real permits and stock.
- **A small recalled lot stays small.** Dispensing stops at a recall, so a lot under the floor stays
  under it, and its recipients can't respond anonymously. The app says nothing was sent and sends them
  to their pharmacist.
- **Timing.** At real volumes, most fills submitted immediately could be matched to a counter visit
  (section 9.2). Batching fills is the mitigation, and quiet pharmacies need it most.
- **The relay sees network details.** It can't read proofs or link them on the ledger, but it sees
  each request's address, time and size. An anonymizing network would reduce this, and LOTUS doesn't
  include one.
- **Guardians can collude.** If a patient names their pharmacist and prescriber as two guardians,
  those two can recover the secret. One family guardian removes the risk, and the app advises it.
- **A description can identify its writer.** The app warns before sending, but can't prevent it.
- **A compromised phone.** Malware on an unlocked phone can read the vault, and a weak passphrase can
  be guessed offline if the encrypted vault is stolen.
- **Alerts need the app.** Personal matching only runs while the app is open, so LOTUS supplements
  existing recall channels rather than replacing them.
- **Wrong scans.** A pharmacy that scans the wrong lot produces a wrong match.
- **Trusted setup.** The Groth16 setup was a local one, and whoever held its secret values could forge
  proofs. Production needs a public setup with many participants.

### 10.5 Staff-side controls

Passwords use scrypt with a per-user salt. Staff join by single-use invitation. Sessions use cookies
with CSRF tokens. First-run setup only works from the computer running LOTUS. The API limits each
address to 300 requests a minute and sets a strict Content Security Policy, and every network port is
bound to the local machine. Signing out, signing in or an expired session clears every cached staff
answer in the browser. API answers are never kept by browsers or proxies; only the web app's bundles,
whose names change with their content, are cached. Unexpected failures return a generic error, with
the details only in the server log.

### 10.6 Findings from code review

A module-by-module review of the whole codebase looked for faults and security weaknesses. Every
finding was fixed together with a test that fails without the fix. These were the security-relevant
ones:

| Weakness                                                                                                                                                 | Now                                                                                                 |
| -------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------- |
| Any staff member allowed to register documents could register another organization's document id again, changing its digest, owner or public flag        | An id is registered once, and a download is refused if the ledger record no longer matches the file |
| A commitment or nullifier written with a leading zero was a second ledger key for the same number, so a code could be reused or a response counted twice | Only the plain decimal form is accepted                                                             |
| Answers cached in the browser, such as decrypted reports, receipts and drafts, could outlive the session                                                 | Signing out, signing in and an expired session clear them                                           |
| An unexpected server error returned its raw message, which could include SQL or configuration details                                                    | A generic error is returned, and the details are logged                                             |
| The chaincode released whole organization records to any enrolled identity                                                                               | Only the id, name, type and status are released                                                     |
| The chaincode's prefix scans skipped keys containing characters such as emoji                                                                            | Scans use an exact upper bound                                                                      |
| A request field named `toString` made the server fail when reading it as text                                                                            | Such fields are refused as bad input                                                                |

Other findings improved robustness. The sealer keeps sealing the remaining lots when one fails, and
stops early when the ledger is unreachable. Refusals on Fabric carry the same HTTP status as on the
local ledger, while a refusal of the API's own identities is logged as a server fault. A new staff
member's certificate skips any that the ledger already holds. Every fix is covered by the test counts
in section 9.1.

## 11. Limitations

- **The evaluation uses simulated patients.** The recalls, lot structure and pharmacy volumes are real;
  who received what, and the failure rates, are not.
- **The real data isn't from India.** The FDA and NHS data describe the United States and England.
- **Small recalled lots can't respond anonymously.** At 5% enrolment, 12.8% of FDA recalled lots would
  stay under the floor.
- **Adoption is the hardest part.** LOTUS needs pharmacies to scan the lot at dispensing, which is the
  change the literature says is missing today.
- **The feed grows with every fill.** Every phone downloads every leaf and root.
- **Phone proving time hasn't been measured.** The 2.8-second figure is from a desktop browser.
- **Translations need review.** The Hindi, Kannada and Telugu text, including the safety messages,
  hasn't been reviewed by native speakers or clinicians.
- **This is a single-host deployment,** with `cryptogen` identities, one orderer and a local trusted
  setup.
- **Some checks aren't automated yet.** The browser journeys are run by hand, the TypeScript has no
  linter beyond the type checker and formatter, and mutation testing covers only the evaluation code.
- **The novelty search is incomplete.** OpenAlex, Crossref and web searches found no system combining
  these parts, but IEEE Xplore, Scopus, ACM and patent databases still need checking.

## 12. Future work

1. Let patients respond across several lots of one recall, so a small lot needn't block a response.
2. Make the feed incremental, so a phone only downloads what is new.
3. Measure the failure rates the replay assumes, such as wrong scans, in real pharmacies.
4. Measure proving time on low-end phones.
5. Run a small usability study with pharmacists and patients.
6. Run a public trusted setup, on a network operated by independent organizations.
7. Run the browser journeys and a static linter in continuous integration, and extend mutation
   testing to the rule engine and the zero-knowledge code.

## 13. Running it

```bash
npm install
npm run demo              # local ledger, seeded
npm run demo -- --fabric  # real Fabric, FireFly, IPFS and chaincode proofs, about four minutes
```

The [demo guide](DEMO.md) walks through the whole story in about ten minutes. Commands for tests,
benchmarks and research are in the [README](../README.md). To read the code itself, start with the
[learning guide](../LEARNING_GUIDE.md), which gives a reading order and follows one dispense through
every layer.

| Command                                                                    | Reproduces  |
| -------------------------------------------------------------------------- | ----------- |
| `npm test`, `npm run test:fabric`                                          | Section 9.1 |
| `research/evaluation/.venv/bin/python -m pytest research/evaluation/tests` | Section 9.1 |
| `mutmut run` in `research/evaluation` (see `MUTATION.md` there)            | Section 9.6 |
| `npm run research`                                                         | Section 9.2 |
| `research/evaluation/.venv/bin/python research/evaluation/real_world.py`   | Section 9.3 |
| `npm run replay -w research/redteam`                                       | Section 9.4 |
| `npm run bench`                                                            | Section 9.5 |

## 14. Glossary

| Term                 | Meaning                                                                                    |
| -------------------- | ------------------------------------------------------------------------------------------ |
| Anonymity floor      | The fewest records a lot's tree must hold before the ledger accepts a proof against it (5) |
| Anonymity set        | The group a proof hides its sender among: the lot's records                                |
| BN254                | The elliptic curve, and its number field, that Groth16 and Poseidon work over in LOTUS     |
| Chaincode            | Fabric's name for a smart contract                                                         |
| Commitment           | A hash of a secret and a fill number, which only the secret's holder can recognize         |
| Endorsement          | A peer's signature approving a transaction's result                                        |
| Feed                 | The public list of lots, recalls, leaves, pending fills and roots every phone downloads    |
| Fill                 | One dispense of a medicine against a permit                                                |
| Groth16              | The zero-knowledge proof system LOTUS uses                                                 |
| Guardian             | A person who holds one of a patient's three secret shares                                  |
| Leaf                 | A commitment that has been sealed into a lot's tree                                        |
| Lot                  | A batch of a medicine made together, with one lot number                                   |
| Merkle path          | The sibling hashes that prove a leaf is under a root                                       |
| Merkle root          | The single hash that summarizes a whole tree                                               |
| Mutation testing     | Making small deliberate changes to the code to check that the tests notice them            |
| MVCC conflict        | Fabric rejecting a transaction because a key it read changed before it was validated       |
| Nullifier            | A per-topic hash of the patient's secret, stored to stop a second response                 |
| Pending fill         | A fill recorded on the ledger but not yet sealed into its lot's tree                       |
| Permit               | A prescription on the ledger, unlocked by a secret the patient holds                       |
| Poseidon             | A hash function designed to be cheap inside zero-knowledge proofs                          |
| Precision            | The share of alerts that reach someone actually affected                                   |
| Relay                | The API identity that submits patients' proofs, so the ledger can't tell senders apart     |
| Seal                 | The transaction that adds pending fills to a lot's tree                                    |
| Sensitivity          | The share of affected people who are alerted                                               |
| Signal               | A hash that binds the content of a response to its proof                                   |
| Topic                | What a nullifier is scoped to: one recall, or one lot                                      |
| Transient data       | Chaincode input that is never written into a block                                         |
| Trusted setup        | The one-time generation of Groth16's proving and verification keys                         |
| World state          | Fabric's current value for every key                                                       |
| Zero-knowledge proof | A proof that a statement is true which reveals nothing else                                |

## 15. References

1. Gadgil MD, et al. Automating Individualized Notification of Drug Recalls to Patients: Complex
   Challenges and Qualitative Evaluation. JMIRx Med. doi:10.2196/68345
2. Agrawal D, et al. A robust drug recall supply chain management system using hyperledger blockchain
   ecosystem. Comput Biol Med, 2022. doi:10.1016/j.compbiomed.2021.105100
3. Sitaula A, et al. Zero-Knowledge Proof-Based Privacy-Preserving Pharmaceutical Traceability and
   Recall Using Blockchain. Blockchains, 2026. doi:10.3390/blockchains4020005
4. Uddin M, et al. Blockchain Medledger. Int J Pharm, 2021. doi:10.1016/j.ijpharm.2021.120235
5. Ben-Sasson E, et al. Zerocash: Decentralized Anonymous Payments from Bitcoin. IEEE S&P, 2014.
   doi:10.1109/sp.2014.36
6. Troncoso C, et al. Decentralized Privacy-Preserving Proximity Tracing. 2020.
   doi:10.3929/ethz-b-000448853
7. Lueks W, et al. CrowdNotifier: Decentralized Privacy-Preserving Presence Tracing. PoPETs, 2021.
   doi:10.2478/popets-2021-0074
8. U.S. Food and Drug Administration. openFDA drug enforcement reports. https://open.fda.gov
9. NHS Business Services Authority. Pharmacy and appliance contractor dispensing data.
   https://opendata.nhsbsa.net
10. Medicines and Healthcare products Regulatory Agency. Drug and medical device alerts.
    https://www.gov.uk/drug-device-alerts
