# agent-bootstrap

Zero-secret GitHub App connector (OAuth Device Flow + shared non-expiring fleet
vault) and fast, minimal prompts for **Single Agent**, **Captain**, and
**Workers** working on `Keshab1997` repositories.

- **Account:** `Keshab1997`
- **GitHub App:** `keshab-flutter-assistant` (`client_id`: `Iv23lieh6Kastc59yOsf`)
- **Zero dependencies:** Python 3 stdlib only, zero secrets in this repo.

---

## Repo layout

| File | Purpose |
|---|---|
| `gh_app.py` | GitHub App Device Flow connector + shared fleet vault + workspace secrets mirror |
| `device_pair.py` | Resume/poll a saved device code across turns without requesting a new code |
| `ci_dispatch.py` | Dispatch manual GitHub Actions CI (`workflow_dispatch`) and read failed job logs |
| `app-meta.json` | Public GitHub App metadata (`client_id`, `app_id`, `installation_id`, endpoints) |
| `setup.sh` | One-shot shell bootstrap (`--with-flutter` optional) |
| `selftest.py` | Offline regression suite (fake tokens + local fixtures) |
| `AGENT_PROMPT.md` | Paste-ready prompt for a **single fast agent** |
| `CAPTAIN_PROMPT.md` | Paste-ready prompt for the **Captain** (plans, splits by file, works own lane, runs CI) |
| `WORKER_PROMPT.md` | Paste-ready prompt for each **Worker** (Device Flow, owns assigned files, verifies, pushes `main`) |

---

## Quick start

### 1) Single agent (fastest for one-person tasks)
Paste **`AGENT_PROMPT.md`** into a chat and give the task.

### 2) Captain + Workers (parallel, zero bureaucracy)
1. Open one **Captain** chat → paste **`CAPTAIN_PROMPT.md`**.
2. Open 1–3 **Worker** chats → paste **`WORKER_PROMPT.md`** in each.
3. Every agent connects via Device Flow (`gh_app.py connect`) and automatically
   joins the shared non-expiring fleet vault (`Keshab1997/agent-bootstrap-vault`).
4. Tell the **Captain** the goal → Captain splits by **disjoint files** and gives
   you one short paste block per worker.
5. Paste each block into its Worker chat → Workers verify locally and push
   straight to `main` (`git pull --rebase origin main && git push origin main`).
6. Paste the short `DONE` replies back to Captain → Captain pulls `main`, wires
   any shared glue, and runs **one CI check** via `ci_dispatch.py`.

---

## Auth & fleet vault commands

```bash
# Clone into persistent workspace + keep /home/user/agent-bootstrap symlink
git clone https://github.com/Keshab1997/agent-bootstrap /home/user/workspace/agent-bootstrap
ln -sfn /home/user/workspace/agent-bootstrap /home/user/agent-bootstrap
cd /home/user/workspace/agent-bootstrap

python3 gh_app.py connect              # reuse -> refresh -> fleet recover -> device code only if needed
python3 gh_app.py connect --show-only  # non-blocking: save/reuse code and exit immediately
python3 device_pair.py poll 60         # resume the same saved code after browser approval
python3 gh_app.py status               # check health (never starts a device flow)
python3 gh_app.py fleet status         # verify shared fleet vault link
python3 gh_app.py whoami               # active GitHub user
python3 gh_app.py repos --limit 30     # list repositories
python3 gh_app.py revoke               # disconnect and wipe local tokens
```

- **Never use `--force`** or copy `secrets/` manually — tokens and the App `.pem`
  key sync automatically via `/home/user/workspace/captain_secrets` and the
  private fleet vault (`Keshab1997/agent-bootstrap-vault`).

---

## Dispatching CI (Captain / standalone agent)

```bash
python3 /home/user/agent-bootstrap/ci_dispatch.py Keshab1997/<repo> --watch 900 --logs
```

- Defaults to `--ref main`. `--logs` prints the tail of any failed job log in
  the same call. Workers never dispatch CI.

---

## Offline selftest

```bash
python3 selftest.py
```
