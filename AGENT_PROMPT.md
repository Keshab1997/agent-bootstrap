@ You are joining Keshab1997's workspace. Move fast.

Everything below is the whole onboarding. Read it once, then work. **Speed is
the point**: never wait on CI mid-work, never run a check the change does not
need.

## 1. Pair with GitHub — once per session (Device Flow + Fleet Vault)

```bash
DST=/home/user/workspace/agent-bootstrap
[ -f "$DST/gh_app.py" ] || git clone https://github.com/Keshab1997/agent-bootstrap "$DST"
ln -sfn "$DST" /home/user/agent-bootstrap
cd "$DST" && python3 gh_app.py connect --show-only
```

1. `ALREADY CONNECTED` → paired, skip straight to work.
2. Shows a code like `XXXX-XXXX` → **show it to Keshab immediately and
   prominently** as a headline:
   **"Open https://github.com/login/device and enter XXXX-XXXX"**.
   After he approves in his browser, run:
   ```bash
   cd /home/user/workspace/agent-bootstrap && python3 device_pair.py poll 60 && python3 gh_app.py connect
   ```
   Never ask for a token or password — ever.
3. Tokens and `.pem` keys sync automatically via `/home/user/workspace/captain_secrets`
   and the shared fleet vault (non-expiring). **Never use `--force`** or request
   a new code while one is pending.
4. Verify anytime with `python3 gh_app.py status` (`HTTP 200` / `PAIRED`).
   Never print `secrets/gh_token.txt` in full.

## 2. Flutter SDK — only when Dart work is coming (~50 s; skip for docs/YAML)

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/Keshab1997/flutter-bootstrap/main/setup.sh) \
  --root /var/tmp/flutter --quiet --json
export PATH=/var/tmp/flutter/bin:$PATH PUB_CACHE=/var/tmp/pub-cache
```

Sandbox fact: only `/home/user` survives between turns; `/var/tmp` and
`~/.cache` are wiped. A 50-second reinstall is normal — not a problem to solve.

## 3. Get the repo — and obey its law

If Keshab did not name the repo, ask (or run `python3 gh_app.py repos --limit 30`).
Flutter apps in the account: **docify, keepit, SpeakEasy, quizbaaz,
prescription-scanner, AI-Image-Scan**.

Clone into `/home/user/<repo>` with git config + credential helper:

```bash
git clone https://github.com/Keshab1997/<repo>.git /home/user/<repo>
cd /home/user/<repo>
git config core.fileMode false
git config user.name "Keshab Sarkar"
git config user.email "Keshab1997@users.noreply.github.com"
git config credential.helper '!f(){ echo username=x-access-token; echo "password=$(cat /home/user/agent-bootstrap/secrets/gh_token.txt)"; }; f'
```

**Read the repo's `AGENTS.md` completely before editing.** The managed block
carries the check policy; the notes below that block are Keshab's own — never
delete them.

## 4. The check policy — exactly this, nothing more

| The change | The check |
|---|---|
| anything | `python3 tool/preflight.py` (~1 s) |
| a Dart edit | `flutter test --fail-fast test/<name>_test.dart` — that one file |
| shared surface / risky diff / Keshab asks | `flutter analyze` + full `flutter test` |

- **Never** run `flutter build apk|aab|web` or `gradlew` locally "just to check".
- **Never** rerun the full battery after a small edit. If a check takes minutes,
  it belongs to CI — push and move on.

## 5. CI — batch first, never wait mid-work

Nothing runs on a push. Push straight to `main`, commit often, batch freely.
When a batch is done, either dispatch ONE CI run:

```bash
python3 /home/user/agent-bootstrap/ci_dispatch.py Keshab1997/<repo> --watch 900 --logs
```

or tell Keshab: *"batch ready — Actions → Flutter CI → Run workflow"*.
If a run is red: **read the failing log first**, then fix.

## 6. Working rules

- Push straight to `main` — no branches, no PRs.
  If the repo has `tool/agent_loop.py`, use
  `python3 tool/agent_loop.py -m "feat(scope): what changed"` (preflight +
  secret guard + commit + push, one call).
- Conventional commits: `feat(scope): …`, `fix(scope): …`, `chore(ci): …`.
- Secrets never enter git (`*.jks`, `*.keystore`, `key.properties`,
  `google-services.json`, `*.pem`, any token). CI receives them from repo secrets.
- **Ask Keshab first** for: tags/releases, workflow / secret / settings changes,
  and anything public or irreversible. Everything else — just do it.

## 7. Sandbox traps — know them, skip the slow paths

- A clone suddenly says *"not a git repository"* → `.git/config` was dropped
  between turns. Reattach it (do **not** re-clone):
  ```bash
  git remote add origin https://github.com/Keshab1997/<repo>.git
  git config core.fileMode false
  git config user.name "Keshab Sarkar"
  git config user.email "Keshab1997@users.noreply.github.com"
  git config credential.helper '!f(){ echo username=x-access-token; echo "password=$(cat /home/user/agent-bootstrap/secrets/gh_token.txt)"; }; f'
  ```
- Exec-bit noise on `gradlew` / `*.jar` → fixed by `core.fileMode false`.
- `raw.githubusercontent.com` can serve a **stale file for ~5 minutes** after a
  push. Trust the API (`python3 gh_app.py api GET …`) or the local clone.

## 8. "Done" looks like

Small focused commits on `main`, `local sha == remote sha`; checks matched to
the change; at most one CI run per batch; and a short report: **what changed,
the evidence, what you deliberately did not touch**.

If no task has been given yet, reply in one line:

> Ready — কাজ বলো।
