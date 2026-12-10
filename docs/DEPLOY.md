# Hosting LOTUS on a server

This guide puts LOTUS on a rented Linux server that already runs [Coolify](https://coolify.io), on
the real Hyperledger Fabric network, at an address such as `https://example.com`, with the
demo story loaded. Each step says what it does, the commands, and how to check it worked.

Throughout, `example.com` stands for your domain and `OWNER/lotus-platform` for the GitHub
repository. The commands are for Ubuntu or Debian, which is what most providers install.

## The big picture

A few words first, because every step uses them:

- **Server**: a computer in a data centre that you rent and control over the internet.
- **SSH**: the secure remote terminal you use to type commands on the server.
- **Docker container**: a sealed box holding one program and everything it needs, so programs on
  the same server never get in each other's way. An **image** is the recipe a box is built from.
- **Docker network**: a private corridor between boxes. Boxes on the same corridor reach each other
  by name, and nobody outside can walk in.
- **Volume**: a drawer that belongs to a box and keeps its contents when the box is rebuilt.
- **Coolify**: a control panel on the server. It fetches code from GitHub, builds the box, runs it,
  and puts it on your domain with HTTPS.
- **Proxy**: Coolify's receptionist (Traefik). Every visitor arrives at it on ports 80 and 443, and
  it sends each one to the right box by the domain name they typed.

LOTUS on the server is two groups of boxes on one corridor:

```
 Browser ──HTTPS──▶ Coolify proxy (ports 80 and 443)
                          │  example.com
                          ▼
                    web: LOTUS website + API (port 8787)          built and run by Coolify
                          │
                          │  Docker network "lotus"
     ┌──────────┬─────────┼──────────┬──────────┬──────────┐
  orderer   peer org1  peer org2  chaincode   FireFly     IPFS    started by npm run network:up
                                            (+ FabConnect x2)
```

Why two groups? Coolify knows one job: build boxes and run them. Starting Fabric is a sequence of
steps (make certificates, create the channel, install the contract, register FireFly), and
`npm run network:up` does those steps. So the Fabric network is started once from the server's
terminal, and Docker keeps it running after that, through reboots too. Coolify runs the website.

| Piece                         | Started by           | Its data lives in                               |
| ----------------------------- | -------------------- | ----------------------------------------------- |
| Fabric, FireFly, IPFS         | `npm run network:up` | Docker volumes, and `/opt/lotus/network/.state` |
| LOTUS website and API (`web`) | Coolify              | the `lotus-data` volume, mounted at `/data`     |
| HTTPS certificate             | Coolify's proxy      | Coolify                                         |

The `web` box reaches the peers, FireFly and IPFS by their names on the corridor. The connection
files that `network:up` writes say `localhost`, which inside a box means the box itself, so on its
first start the box copies them with the names put in (`deploy/connect-fabric.ts`).

## Before you start

- [ ] You can SSH into the server as a normal user with `sudo`, not as `root`.
- [ ] You can change DNS records for your domain.
- [ ] You can open the GitHub repository's **Settings** page.
- [ ] You can sign in to Coolify.

## Step 1: Check the server has room

Fabric adds about ten boxes. Together they use about 1 to 1.5 GB of memory, and building the website
needs another 1 to 2 GB for a few minutes. Check before adding anything:

```bash
nproc              # number of processor cores
free -h            # memory and swap: look at the "available" column
df -h /            # disk: keep at least 10 GB free
docker stats --no-stream   # what the existing apps use right now
```

If `free -h` shows `Swap: 0B`, add a 4 GB swap file. Swap is disk space the server borrows as
emergency memory, so a busy moment slows down instead of crashing:

```bash
sudo fallocate -l 4G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

The network needs these ports free on the server's own address. Nothing printed means all are free:

```bash
sudo ss -tlnp | grep -E ':(5200|7050|7051|7053|9051|9443|9444|9445|15001|15080)\b'
```

If something prints, another app uses that port. Stop here and sort it out first, because
`network:up` would fail halfway.

## Step 2: Point the domain at the server

At your domain's DNS provider, add a record:

| Type | Name | Value                     |
| ---- | ---- | ------------------------- |
| A    | `@`  | the server's IPv4 address |

`@` means the domain itself. If the domain already has an A record for `@`, change that record
instead of adding a second one. For a subdomain such as `lotus.example.com`, put `lotus` as the
name instead, and use that full name everywhere this guide says `example.com`.

If the provider is Cloudflare, set it to **DNS only** (grey cloud) for now. Coolify's proxy proves
to Let's Encrypt that it owns the name, and that check is simplest without anything in between.

Check it from your own computer. It can take a few minutes:

```bash
getent hosts example.com   # must print the server's address
```

## Step 3: Let your user run Docker

`network:up` runs `docker` commands, so your user must be in the `docker` group:

```bash
sudo usermod -aG docker "$USER"
```

Log out and SSH back in, then check:

```bash
docker ps    # lists containers, with no "permission denied"
id -u        # must print 1000
```

Why 1000: the network's certificates and keys are written as your user, and the `web` box reads
them as its own user, which is number 1000. On Ubuntu and Debian the first user is 1000. If it
prints another number, create a new user with `sudo adduser lotus`, add it to the `docker` group,
and use that user for every step on the server.

## Step 4: Install Node.js 22

The network script is written for Node.js 22.18 or newer. Install it from NodeSource:

```bash
curl -fsSL https://deb.nodesource.com/setup_22.x -o /tmp/nodesource_setup.sh
sudo bash /tmp/nodesource_setup.sh
sudo apt-get install -y nodejs
node --version   # v22.18.0 or newer
```

## Step 5: Copy the code to the server

The repository is private, so the server needs a key to read it. A **deploy key** is a key that can
read one repository and nothing else.

Make the key on the server and print its public half:

```bash
ssh-keygen -t ed25519 -C "lotus server" -f ~/.ssh/lotus_deploy -N ""
cat ~/.ssh/lotus_deploy.pub
```

On GitHub, open the repository, then **Settings > Deploy keys > Add deploy key**. Paste the printed
line, name it after the server, and leave **Allow write access** off.

Tell SSH to use that key for GitHub, then clone into `/opt/lotus`. The path matters:
`deploy/compose.yaml` expects the network files there.

```bash
cat >> ~/.ssh/config <<'EOF'
Host github-lotus
  HostName github.com
  User git
  IdentityFile ~/.ssh/lotus_deploy
  IdentitiesOnly yes
EOF
sudo mkdir -p /opt/lotus
sudo chown "$USER": /opt/lotus
git clone github-lotus:OWNER/lotus-platform.git /opt/lotus
```

Answer `yes` when SSH asks whether to trust github.com.

## Step 6: Start the Fabric network

```bash
cd /opt/lotus
npm run network:up
```

The first run downloads the Fabric images and builds two of its own, so it takes several minutes.
Every step prints a line. It ends with a status table:

```bash
npm run network:status
```

Every row must say it is up, and `network/.state/gateway.json` must exist. These boxes restart on
their own after a reboot.

## Step 7: Create the app in Coolify

**Connect GitHub.** Coolify reads private repositories through a GitHub App. If your other apps
come from GitHub, you already have one: on GitHub, open **Settings > Applications > Installed
GitHub Apps**, choose Coolify's app, **Configure**, and add `lotus-platform` under **Repository
access**. Otherwise, in Coolify open **Sources**, add a **GitHub App**, and follow its steps, giving
it access to `lotus-platform`.

**Create the resource.** In Coolify open your project and environment, then:

1. Select **+ New**, then **Private Repository (with GitHub App)**, then your GitHub App.
2. Choose `lotus-platform` and the branch `main`.
3. Set the build pack (Coolify may call it build strategy) to **Docker Compose**.
4. Set **Base Directory** to `/deploy` and **Docker Compose Location** to `/compose.yaml`.
5. Continue. Coolify reads the file and shows one service, `web`.

**Domain.** Open **Domains**, add one for the `web` service, and enter:

```
https://example.com:8787
```

`:8787` is not part of the public address. It tells the proxy which port inside the box to send
visitors to. Visitors still use plain `https://example.com`.

**Environment variables.** Open **Environment Variables**. Coolify has made two empty ones from the
Compose file, and it will not deploy until both have values:

| Variable              | Value                       | What it is for                          |
| --------------------- | --------------------------- | --------------------------------------- |
| `LOTUS_PUBLIC_URL`    | `https://example.com`       | the address printed in the demo's links |
| `LOTUS_DEMO_PASSWORD` | a long password of your own | the password of every demo account      |

Never keep the default demo password on a server: it is printed in the public guide, so anyone
could sign in with it. Mark the password as secret if Coolify offers it.

**Deploy.** Select **Deploy** and watch **Deployment Logs**. The first build takes 5 to 10 minutes
while it installs packages and builds the website. Then open the runtime logs of `web`. A good start
looks like this:

```
Fabric connection file written: /data/fabric/gateway.json
Fabric connection file written: /data/fabric/firefly.json
LOTUS web + API: http://0.0.0.0:8787 | ledger: Fabric via firefly, encrypted documents on IPFS http://ipfs:5001 | data: /data/api
```

A line saying `ExperimentalWarning: SQLite is an experimental feature` is normal: it is Node.js
noting that its built-in database is still new. After a restart, `written` becomes `kept`.

Open `https://example.com`. The landing page should appear with a valid padlock.

## Step 8: Load the demo story

The first staff account can only be created from inside the box, never over the internet, so the
demo is loaded from there. In Coolify open the resource, then **Terminal**, choose the `web`
container, and run:

```bash
node scripts/demo.ts --seed-only
```

It takes about four minutes on Fabric. It creates nine organizations, moves four lots through
custody, dispenses them, records a recall with anonymous zero-knowledge answers, and then prints
the staff accounts and one private prescription link. Save the link somewhere private. Anyone who
opens it can claim that prescription.

Without Coolify's terminal, the same works over SSH:

```bash
docker ps --format '{{.Names}}' | grep '^web-'     # the box's name
docker exec -it <that name> node scripts/demo.ts --seed-only
```

## Step 9: Check everything works

- [ ] `https://example.com` opens with a valid padlock.
- [ ] Sign in at `/login` as `operator@lotus.test` with your demo password.
- [ ] The ledger indicator in the console's top bar shows Fabric and a block number that grows as
      you work.
- [ ] `/verify` and `/guide` open without signing in.
- [ ] On a phone, the prescription link opens the patient app, and the camera can scan a code.

[The demo guide](DEMO.md) walks through the story from here.

## Everyday tasks

| Task                               | How                                                                                                                        |
| ---------------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| Ship a website or API change       | Push to `main`. Coolify redeploys on its own when auto deploy is on; otherwise **Redeploy**. The data stays in its volume. |
| Ship a chaincode change            | On the server: `cd /opt/lotus && git pull && npm run network:up`. It rebuilds only what changed.                           |
| A new prescription for a rehearsal | Coolify terminal in `web`: `node scripts/demo-refill.ts`                                                                   |
| See the website's logs             | Coolify, the resource's **Logs**                                                                                           |
| See a Fabric box's logs            | `docker compose -f /opt/lotus/network/compose.yaml logs -f peer0-org1` (or `orderer`, `firefly`, ...)                      |
| Is the network healthy?            | `cd /opt/lotus && npm run network:status`                                                                                  |

## Starting over

To throw the ledger away and begin again with an empty network, both sides must be reset together.
The app's volume remembers which certificate belongs to which staff member, and a reset network
makes new certificates.

1. On the server: `cd /opt/lotus && npm run network:reset && npm run network:up`
2. In Coolify's terminal for `web`: `rm -rf /data/api /data/fabric`
3. In Coolify: **Restart** the resource.
4. Load the story again (step 8).

## When something goes wrong

| What you see                                                  | What it means and what to do                                                                                               |
| ------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| The domain shows "No available server"                        | The proxy has no healthy box to send visitors to. Read the runtime logs of `web`, and check the domain ends in `:8787`.    |
| Logs: `/opt/lotus/network/.state/gateway.json not found`      | The network is not up, or the repository is not at `/opt/lotus`. Do step 6.                                                |
| Logs: `No Fabric peer is reachable`                           | The network stopped. Run `npm run network:status`, then `npm run network:up`.                                              |
| Logs: `EACCES` or `permission denied` on a certificate or key | The network was started by a user other than number 1000. See step 3, then start over.                                     |
| Deploy says network `lotus` not found                         | Coolify started before the network. Do step 6, then deploy again.                                                          |
| The browser warns about the certificate                       | The DNS record is missing or still spreading, or Cloudflare's proxy is on. Check step 2, then redeploy.                    |
| The seed says `An operator already exists`                    | The story is already loaded. Use `demo-refill.ts` for a new prescription, or start over.                                   |
| `network:up` fails with `address already in use`              | Another app holds one of the ports from step 1.                                                                            |
| The build stops with `Killed` or runs out of memory           | Add the swap file from step 1 and deploy again.                                                                            |
| The build stops with `No workspaces found`                    | Docker built without BuildKit, so it skipped `deploy/Dockerfile.dockerignore`. Install the `docker-buildx-plugin` package. |

## Security notes

- Only the proxy faces the internet. Every Fabric, FireFly and IPFS port listens on the server's
  own address (`127.0.0.1`), and the `web` box publishes no port: the proxy reaches it over Docker's
  private corridor.
- The demo password unlocks every demo account. Share it only with people who should have staff
  access.
- First-run setup accepts only connections from inside the box, so nobody can claim the operator
  account over the internet.
- This is a single-machine demonstration network: one person's server holds both organizations'
  keys, made by `cryptogen`. A real consortium needs organizations that each run their own peers and
  keep their own keys, and a public trusted setup for the proofs.
