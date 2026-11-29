# agent-bootstrap

**A zero-secret GitHub connector for AI agents.**

Clone this repo — no credentials needed, it is public on purpose — and any AI
agent can pair with **Keshab1997**'s GitHub in one step instead of ten.

```bash
git clone https://github.com/Keshab1997/agent-bootstrap.git /home/user/agent-bootstrap
python3 /home/user/agent-bootstrap/gh_app.py connect   # prints an XXXX-XXXX code
```

Read the code to the human, they tap *Authorize* in a browser, and ~10 seconds
later the agent has a working GitHub token. No secrets are ever stored here.

Or, as a true one-liner from anywhere:

```bash
curl -fsSL https://raw.githubusercontent.com/Keshab1997/agent-bootstrap/main/setup.sh | bash
```

> 🇧🇩 **বাংলায় ধাপে ধাপে গাইড:** [`NEXT_TIME_BANGLA.md`](NEXT_TIME_BANGLA.md) —
> পরেরবার কী লিখতে হবে, কয়টা ক্লিক লাগবে, টোকেন কতদিন চলবে, আর সমস্যা হলে
> কী করবেন, সব এক জায়গায়। (Human-readable; agents can ignore it.)

---

## For AI agents — read this first

**Flow:** workers attach the target repo in Arena, the Captain sends one
assignment message, the worker pushes its own `arena/*` branch, and the Captain
runs CI and lands it. The **Captain** also connects with GitHub Device Flow
(`gh_app.py connect`) so it can fetch branches, dispatch CI and land on `main`;
its saved session is reused across turns and tasks.

1. **Run** `python3 gh_app.py connect`. It first reuses a working token, then
   tries the saved refresh token if access expired. Successful recovery prints
   `ALREADY CONNECTED -- device flow skipped`: **ask the human nothing**.
   A network/rate-limit/server error means retry, not a new approval. Only an
   absent session or a definitely rejected refresh token leads to pairing.
2. **Only if it printed a code**, tell the human, verbatim and prominently:
   > Open <https://github.com/login/device> and enter the code **XXXX-XXXX**
3. **Wait.** The script polls every 5 s and finishes on its own. Do not ask for
   a token, a password, a PAT, or any secret — the human only approves in the
   browser.
4. **Verify** with `python3 gh_app.py whoami`
5. The token is now in `secrets/gh_token.txt` (`chmod 600`). Use
   `python3 gh_app.py api <METHOD> <PATH>` for any REST call, or read that file
   and set `Authorization: Bearer <token>`.

   **If the task is Flutter/Dart work**, this sandbox has no Flutter SDK — get
   one in ~40 s from the companion repo (see *Flutter projects* below):

   ```bash
   bash <(curl -fsSL https://raw.githubusercontent.com/Keshab1997/flutter-bootstrap/main/setup.sh) --quiet --json
   ```

**Rules**

- Never print a full token to logs or chat. `gh_app.py` masks it for you.
- Never commit anything under `secrets/` (already git-ignored).
- Access tokens last **8 hours**. API commands refresh near expiry; `connect`
  and `status` also recover an already-expired access token from the saved
  refresh token. Do not use `--force` merely because eight hours passed.
- `status` never starts a device flow. `PAIRED` means API authentication worked;
  `UNCONFIRMED` means retry later, not re-authorize; `NOT PAIRED` means run
  `connect`. Exit 1 alone is **not** proof that credentials are dead.
- `connect`, `connect --show-only`, and `device_pair.py start` share one pending
  code in `secrets/device_state.json`, saved **before** it is displayed. After
  an interrupted turn, use `python3 device_pair.py poll 60` or rerun `connect`.
  Both reuse the same unexpired code; neither extends its original ~15-minute
  lifetime. A bounded poll timeout keeps the code and GitHub's retry interval.
- One saved session per sandbox: keep the clone at `/home/user/agent-bootstrap`.
  Files here survive turns **in this workspace**; an entirely new workspace
  has no credentials and still needs its own approval. Never copy `secrets/`
  to another agent to work around this.

**Already have an older clone?** From a clean checkout, run `git pull --ff-only`
inside `/home/user/agent-bootstrap` once, then `python3 gh_app.py connect`.
Keep local edits if the update refuses; do not reset the repo or delete secrets.
No new PAT, private key, server or repository setting is needed for this update.

---

## One shared session for every agent — the fleet vault

Naive multi-agent setups break on GitHub's own rules: a refresh token is
**single-use** (refreshing also kills the old access token, so two sandboxes
sharing one session kick each other offline), user tokens expire every 8 hours
by default, and constant re-authorization traffic invites GitHub's per-app
token limits.

This repo therefore keeps **one shared fleet session** in a private vault repo
(`Keshab1997/agent-bootstrap-vault`, `session.json`), and every sandbox adopts
it instead of holding a rival session:

- `connect` joins the fleet automatically: it adopts the vault session when one
  exists, publishes yours when the vault is empty, and repairs a dead vault
  session with the fresh one.
- `fleet status` shows the shared session, `fleet publish` re-publishes the
  local session, `fleet adopt` re-reads it from the vault.
- Every sandbox keeps its own device-flow token as a **fallback repair key**,
  so a stale or revoked shared token is recovered from the vault without a
  browser approval — never by starting a second rival session.
- Recommended once, in the App settings (Developer settings → GitHub Apps →
  `keshab-flutter-assistant` → Optional Features): turn **User-to-server token
  expiration** off. New tokens then never expire, refresh rotation disappears,
  and no agent can knock another offline. (GitHub recommends expiry for
  security; the trade-off here is one long-lived credential inside a private
  repo you can revoke at any time.)
- A brand-new sandbox still needs **one** browser approval to read the private
  vault — after that it is connected for good, and its join never disturbs the
  running fleet.

Never copy `secrets/` between sandboxes: two copies of one rotating session are
exactly what makes agents kill each other.

---

## Multiple agents — attached repos, pushed branches, Captain-run CI

Start the Captain with [`CAPTAIN_START_PROMPT.md`](CAPTAIN_START_PROMPT.md) (or `captain_up.sh`)
and each Worker with [`captain/WORKER_START_PROMPT.md`](captain/WORKER_START_PROMPT.md).

**The default flow is simple:**

1. **Attach the target repo** in each worker chat (Arena UI).
2. The Captain splits the work into big, file-disjoint tasks, publishes each
   brief to `docs/agent-briefs/<batch>/<task>/` and pastes **one assignment
   message** per worker (brief path, `task.json`, the commands).
3. The worker edits only `allowed` files, runs **one cheap check**
   (`tool/preflight.py`, or the single test in `task.json`), commits and pushes
   **its own `arena/*` branch**, and reports `AGENT A PUSHED`.
4. The Captain verifies `base..tip`, runs **CI on that branch**
   (`captain/ci_dispatch.py <repo> --ref <branch> --logs`), fixes small reds
   itself, lands green changes on `main`, and sends the next big task.

Workers never touch `main`, never open/merge/close PRs, never dispatch CI and
never run builds or full suites locally — that is the Captain's job.

That is the only lane — no pairing in the worker chat, no brief download tool,
no second branch naming scheme. A worker that cannot push reports `BLOCKED` with
the exact error instead of asking for a token.

See the [Bengali walkthrough](captain/HOW_TO_START_BN.md),
[Fast Lane](captain/FASTLANE.md) and [GitHub briefs](captain/GITHUB_BRIEFS.md).

## Starting a fresh agent — one paste

For independent work, hand a new agent [`AGENT_START_PROMPT.md`](AGENT_START_PROMPT.md):
pairing, the Flutter SDK step, the check-when-needed policy, the CI rule and the
sandbox's traps, all in one copy-paste block. It is the only copy — no derived
twins to keep in sync.

---

## What you get

| | |
|---|---|
| Account | [Keshab1997](https://github.com/Keshab1997) — Keshab Sarkar |
| GitHub App | `keshab-flutter-assistant` (App ID `4611920`) |
| Client ID | `Iv23lieh6Kastc59yOsf` — *not a secret for GitHub Apps* |
| Installation | `154119208`, **all** repositories |
| Token type | `ghu_…` user access token, 8 h, refreshable for 181 days |
| Rate limit | 5000 requests/hour |
| Permissions | write: contents, workflows, actions, pull_requests, issues, discussions, deployments, environments, merge_queues, checks, pages, packages, administration, secrets… · read: metadata, projects |

That is effectively full control of every repository on the account: pushing
code, opening and merging PRs, editing Actions workflows, writing secrets.
Use it carefully and only for what you were asked to do.

Full machine-readable details: [`app-meta.json`](app-meta.json)

---

## Commands

```bash
python3 gh_app.py connect              # reuse -> refresh -> resume -> pair only if needed
python3 gh_app.py connect --force      # pair again on purpose (new code)
python3 gh_app.py status               # check/recover; never opens a flow; exit 0 = paired
python3 device_pair.py status          # is a device code already pending?
python3 gh_app.py connect --show-only  # save/reuse a code and exit (agent-friendly)
python3 device_pair.py start           # same guard and saved code as connect --show-only
python3 device_pair.py poll 60         # resume polling a saved code
python3 gh_app.py whoami
python3 gh_app.py repos --limit 20
python3 gh_app.py installations        # the App's granted permissions
python3 gh_app.py api GET  /user/repos
python3 gh_app.py api POST /repos/Keshab1997/keepit/issues \
        --data '{"title":"from an agent","body":"hello"}'
python3 gh_app.py fleet status         # shared multi-agent session (vault)
python3 gh_app.py fleet publish        # publish this session to the vault
python3 gh_app.py fleet adopt          # adopt the vault session
python3 gh_app.py env                  # export GITHUB_TOKEN=...
python3 gh_app.py refresh              # force rotation
python3 gh_app.py revoke               # disconnect + wipe local tokens
python3 gh_app.py installation-token --key path/to/app.pem
```

Requirements: **python3 ≥ 3.8 only.** Standard library, no `pip install`.
`openssl` is used solely for the optional installation-token JWT.

---

## Flutter projects — one more command

Pairing with `gh_app.py` gives you GitHub access. It does **not** give you a
Flutter SDK, because a sandbox starts empty and anything installed outside the
workspace disappears next session. The companion repo
[`flutter-bootstrap`](https://github.com/Keshab1997/flutter-bootstrap) installs
one in ~40 seconds, sha256-verified, with no credentials involved:

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/Keshab1997/flutter-bootstrap/main/setup.sh) --quiet --json
```

**Or do both at once** — connect to GitHub *and* install Flutter in a single
command:

```bash
curl -fsSL https://raw.githubusercontent.com/Keshab1997/agent-bootstrap/main/setup.sh \
  | bash -s -- --with-flutter
```

`--with-flutter` simply chains the companion installer after the token step
(it is skipped if you are already connected). GitHub access is kept even if the
Flutter download fails, and the flag is never needed for non-Flutter work — the
SDK is 2.5 GB, so it stays opt-in.

| | |
|---|---|
| Install root | auto-picked by the installer, normally `/var/tmp/flutter` |
| Cold install | ~40 s (1.5 GB download, verified against the official manifest) |
| Later shells | plain `flutter …` works — no PATH setup |
| Verified on a real app | `flutter analyze` clean, 200 tests passing |

---

## The one thing this cannot do

An **installation token** (`ghs_…`) needs the App's **private key** to sign a
JWT. A user access token is *not* accepted — GitHub answers
`401 A JSON web token could not be decoded`. Deliberately, the `.pem` is not in
this repo and cannot be fetched; it is downloadable exactly once by an App
admin:

> GitHub → Settings → Developer settings → GitHub Apps →
> `keshab-flutter-assistant` → Private keys → *Generate a private key*

Put it anywhere outside git and run:

```bash
python3 gh_app.py installation-token --key ~/keys/app.pem
```

For almost everything an agent needs, the user token is enough — it can already
push, PR, and run workflows.

---

## Why this repo is public

A private repo would defeat the purpose: an agent in a fresh sandbox has no
credentials, so it could not clone the thing meant to give it credentials.
Public + zero-secret solves that. The only gate is a human pressing *Authorize*
in a browser — which is exactly the gate that should exist.

If you would rather keep it private, make it private and hand the agent a token
for cloning; `setup.sh` also works from raw URLs if you give it one.

---

## Why is it asking me to authorize *again*?

A genuinely fresh sandbox has no saved identity. A preserved workspace should
recover without another approval while its refresh token remains usable.

| Symptom | What now happens / what to do |
|---|---|
| Access token expired, refresh token still usable | `connect` and `status` refresh before considering another device code |
| Turn ended before approval was collected | `connect` saved the code first; `device_pair.py poll 60` resumes that exact code |
| Re-running the starter requests a second code | A live pending code is reused, including its original expiry and retry interval |
| GitHub / network / rate limit is temporarily failing | No new pairing; retry later (`UNCONFIRMED` is not logout) |
| Two processes try to refresh the same workspace | The second verifies the winner under the lock instead of rotating it again |
| Another agent was working and this sandbox lost its token | Recovered automatically: every sandbox adopts the shared fleet session from the vault (`fleet status`); no second session is started |
| A new worker needs authorization | Its first write-access approval is expected; reuse that worker workspace for later batches |
| An entirely new captain workspace asks for approval | Expected: no saved credentials are present; never copy another agent's refresh token |
| Token or refresh was revoked, or refresh expired | One fresh device approval is necessary |

```bash
python3 gh_app.py status          # checks/recoveries only; never opens a flow
python3 device_pair.py status     # pending code, original remaining lifetime
python3 selftest.py               # offline auth, prompt, Git checkpoint and SDK regressions
```

### Can an authenticator's six-digit GitHub code replace the device code?

No. The authenticator code is a second factor for signing into the GitHub
account. The device code (`XXXX-XXXX`) identifies this agent's pending app
access request. GitHub still requires the app authorization before issuing its
API token; a TOTP code is neither an API token nor a substitute device code.
Enter an authenticator code on GitHub's own sign-in page only when requested,
not in agent chat. Do not share an authenticator seed or recovery codes.

---

## Security notes

| Topic | Detail |
|---|---|
| Client ID | Public by design. Device flow needs no client secret for GitHub Apps. |
| Device code | Short-lived (~15 min), single-use, and only becomes a token after human approval. |
| Token at rest | `secrets/`, git-ignored; token and pending-state files are atomically replaced with mode `0600`. |
| Refresh tokens | Rotate on use, single-use, 181-day life — never share one between machines. Rotation is serialised by a lock in `secrets/`. |
| Re-authorization | `connect` reuses/refreshes the session, then reuses any pending code. Only explicit `--force` bypasses those guards. |
| Killing access | `python3 gh_app.py revoke`, or GitHub → Settings → Applications → `keshab-flutter-assistant` → *Revoke access*. Revoking also invalidates every token issued to that installation. |
| Least privilege | If an agent only needs one repo, narrow the App's repository selection to that repo instead of "all". |

---

## Layout

```
agent-bootstrap/
├── README.md              ← you are here; agents read this
├── gh_app.py              ← device flow + token manager + API client (stdlib only)
├── device_pair.py         ← resumable device flow (survives an interrupted turn)
├── selftest.py            ← offline test: never re-ask for authorization
├── app-meta.json          ← App, installation, endpoints, permissions, token policy
├── setup.sh               ← curl | bash one-shot installer
├── captain_up.sh          ← one-command Captain boot
├── AGENT_START_PROMPT.md  ← hand this to a fresh agent session (one paste)
├── CAPTAIN_START_PROMPT.md ← same, for the captain of a multi-agent batch
├── NEXT_TIME_BANGLA.md    ← বাংলায় পরেরবারের গাইড
├── captain/               ← playbooks, brief template + validator, CI + ledger tools
└── .gitignore             ← keeps secrets/ out of git
```
