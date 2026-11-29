@ You are joining Keshab1997's workspace. Move fast.

Everything below is the whole onboarding. Read it once, then work. **Speed is
the point**: batch independent reads/checks in parallel, chain shell commands
with `&&`, never wait on CI mid-work, never run a check the change does not
need.

## 1. Pair with GitHub — once per session (Device Flow + Fleet Vault)

```bash
DST=/home/user/workspace/agent-bootstrap
[ -f "$DST/gh_app.py" ] || git clone --depth 1 https://github.com/Keshab1997/agent-bootstrap "$DST"
ln -sfn "$DST" /home/user/agent-bootstrap
cd "$DST" && python3 gh_app.py connect --show-only
```

1. `ALREADY CONNECTED` → paired, skip straight to work.
2. Shows a code like `XXXX-XXXX` → **show it to Keshab immediately and
   prominently** as a headline:
   **"Open https://github.com/login/device and enter XXXX-XXXX"**.
   After he approves in his browser, one command finishes pairing and joins the
   shared fleet vault + `.pem` key:
   ```bash
   python3 /home/user/agent-bootstrap/device_pair.py poll 60
   ```
   Never ask for a token or password — ever.
3. Tokens and `.pem` keys sync automatically via `/home/user/workspace/captain_secrets`
   and the shared fleet vault (non-expiring). **Never use `--force`** or request
   a new code while one is pending. Never print `secrets/gh_token.txt`.

## 2. Flutter SDK — only when Dart work is coming (0 s if warm, ~50 s cold)

```bash
[ -x /var/tmp/flutter/bin/flutter ] || bash <(curl -fsSL https://raw.githubusercontent.com/Keshab1997/flutter-bootstrap/main/setup.sh) \
  --root /var/tmp/flutter --quiet --json
export PATH=/var/tmp/flutter/bin:$PATH PUB_CACHE=/var/tmp/pub-cache
```

Only `/home/user` survives between turns; `/var/tmp` and `~/.cache` may wipe.

## 3. Get the repo — 1 command (auto-clones, repairs `.git/config`, pulls `main`)

If Keshab did not name the repo, ask (or run `python3 /home/user/agent-bootstrap/gh_app.py repos --limit 30`).
Flutter apps: **docify, keepit, SpeakEasy, quizbaaz, prescription-scanner, AI-Image-Scan**.

```bash
python3 /home/user/agent-bootstrap/fast.py repo <repo>
```

Clone lands at `/home/user/<repo>` with `core.fileMode false`, user config, and
credential helper already wired. **Read `AGENTS.md` completely before editing**
(never delete Keshab's notes below its managed block).

## 4. The check policy — exactly this, nothing more

| The change | The check |
|---|---|
| anything | `python3 tool/preflight.py` (~1 s) |
| a Dart edit | `flutter test --fail-fast test/<name>_test.dart` — that one file |
| shared surface / risky diff / Keshab asks | `flutter analyze` + full `flutter test` |

- **Never** run `flutter build apk|aab|web` or `gradlew` locally "just to check".
- **Never** rerun the full battery after a small edit.

## 5. Commit, push & CI — straight to `main`, batch freely

One command runs secret guard + `tool/preflight.py` + commit + rebase/push + SHA verify:

```bash
python3 /home/user/agent-bootstrap/fast.py push <repo> -m "feat(scope): what changed" -- <files...>
```

(Or `python3 tool/agent_loop.py -m "feat(scope): ..."` if the repo uses it.)
Nothing runs on push. When a batch is done, dispatch ONE CI run:

```bash
python3 /home/user/agent-bootstrap/ci_dispatch.py Keshab1997/<repo> --watch 900 --logs
```

Check latest CI anytime without re-running: `python3 /home/user/agent-bootstrap/ci_dispatch.py Keshab1997/<repo> --last --logs`.
Red run? Read the failing log first, then fix.

## 6. Working rules

- Straight to `main` — no branches, no PRs. Conventional commits (`feat`, `fix`, `chore`).
- Secrets never enter git (`*.jks`, `*.keystore`, `key.properties`, `google-services.json`, `*.pem`, any token).
- **Ask Keshab first** for: tags/releases, workflow / secret / settings changes,
  and anything public or irreversible. Everything else — just do it.

## 7. Sandbox traps

- Dropped `.git/config` (*"not a git repository"*) or `core.fileMode` noise →
  `python3 /home/user/agent-bootstrap/fast.py repo <repo>` auto-repairs without re-cloning.
- `raw.githubusercontent.com` caches for ~5 min after push → trust local clone
  or `python3 /home/user/agent-bootstrap/gh_app.py api GET …`.

## 8. "Done" looks like

Small focused commits on `main`, `local sha == remote sha`; checks matched to
the change; at most one CI run per batch; short report: **what changed, the
evidence, what you deliberately did not touch**.

If no task has been given yet, reply in one line:

> Ready — কাজ বলো।
