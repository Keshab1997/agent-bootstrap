#!/usr/bin/env python3
"""Fast zero-dep git helper for Keshab1997's Captain, Workers, and Single Agents.

Eliminates repetitive git setup, Arena `.git/config` drops, and parallel-worker
push races on `main`:

    python3 fast.py repo <repo> [--dir PATH] [--branch main]
    python3 fast.py push <repo_or_dir> -m "feat(scope): msg" [--no-preflight] -- <files...>

- `repo`: fast `--single-branch` clone if missing, auto-repairs dropped
  `.git/config` + credential helper if present, and rebases onto latest `main`.
- `push`: secret guard -> optional `tool/preflight.py` -> stages ONLY the given
  files -> commits -> auto-retries `git pull --rebase && git push` on push races
  (never force-pushes; aborts cleanly on real conflict) -> verifies remote SHA.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path, PurePosixPath
import subprocess
import sys
import time

BOOT = Path(__file__).resolve().parent
if str(BOOT) not in sys.path:
    sys.path.insert(0, str(BOOT))
import gh_app  # noqa: E402

ACCOUNT = gh_app.ACCOUNT
GIT_USER = "Keshab Sarkar"
GIT_EMAIL = f"{ACCOUNT}@users.noreply.github.com"

SECRET_NAMES = {
    "key.properties", "google-services.json",
    "gh_token.txt", "gh_refresh_token.txt", "pat.txt", "token.txt",
}
SECRET_DIRS = {"secrets", "secret"}
SECRET_SUFFIXES = (".jks", ".keystore", ".pem", ".key", ".p12", ".pfx")


def die(msg: str, code: int = 1) -> None:
    print(f"ERROR: {msg}", file=sys.stderr, flush=True)
    raise SystemExit(code)


def run(cmd: list[str], cwd: Path | None = None, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, cwd=str(cwd) if cwd else None, capture_output=True, text=True)
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        die(f"{' '.join(cmd)} failed (rc={proc.returncode}):\n{detail}")
    return proc


def normalize_repo(spec: str) -> tuple[str, str]:
    """Return (owner/name, name) from 'docify' or 'Keshab1997/docify'."""
    s = spec.strip().rstrip("/")
    if s.endswith(".git"):
        s = s[:-4]
    if s.startswith("https://github.com/"):
        s = s[len("https://github.com/"):]
    if "/" in s:
        owner, name = s.split("/", 1)
        return f"{owner}/{name}", name
    return f"{ACCOUNT}/{s}", s


def cred_helper(token_file: str | None = None) -> str:
    tf = token_file or gh_app.TOKEN_FILE
    return f'!f(){{ echo username=x-access-token; echo "password=$(cat \'{tf}\')"; }}; f'


def ensure_git_config(repo_dir: Path, remote_url: str, token_file: str | None = None) -> None:
    """Repair dropped `.git/config` and apply fast sandbox git defaults."""
    if not (repo_dir / ".git").is_dir():
        die(f"{repo_dir} is not a git clone (missing .git/)")
    if not (repo_dir / ".git" / "config").is_file():
        run(["git", "init", "-q"], cwd=repo_dir)
    chk = run(["git", "remote", "get-url", "origin"], cwd=repo_dir, check=False)
    if chk.returncode != 0 or not chk.stdout.strip():
        run(["git", "remote", "add", "origin", remote_url], cwd=repo_dir)
    run(["git", "config", "core.fileMode", "false"], cwd=repo_dir)
    run(["git", "config", "user.name", GIT_USER], cwd=repo_dir)
    run(["git", "config", "user.email", GIT_EMAIL], cwd=repo_dir)
    run(["git", "config", "pull.rebase", "true"], cwd=repo_dir)
    if remote_url.startswith("http"):
        run(["git", "config", "credential.helper", cred_helper(token_file)], cwd=repo_dir)


def is_secret_path(rel_path: str) -> bool:
    p = PurePosixPath(rel_path.replace("\\", "/"))
    name = p.name.lower()
    parts = {part.lower() for part in p.parts}
    return (
        name in SECRET_NAMES
        or bool(parts & SECRET_DIRS)
        or name.startswith(".env")
        or name.endswith(SECRET_SUFFIXES)
    )


def cmd_repo(args) -> int:
    full, name = normalize_repo(args.repo)
    remote = args.remote or f"https://github.com/{full}.git"
    dest = Path(args.dir) if args.dir else Path("/home/user") / name
    branch = args.branch

    if not (dest / ".git").is_dir():
        dest.parent.mkdir(parents=True, exist_ok=True)
        cmd = ["git"]
        if remote.startswith("http"):
            cmd += ["-c", f"credential.helper={cred_helper()}"]
        cmd += ["clone", "--single-branch", "--branch", branch, remote, str(dest)]
        run(cmd)
        ensure_git_config(dest, remote)
    else:
        existing = run(["git", "remote", "get-url", "origin"], cwd=dest, check=False)
        eff_remote = existing.stdout.strip() if existing.returncode == 0 and existing.stdout.strip() else remote
        ensure_git_config(dest, eff_remote)
        dirty = bool(run(["git", "status", "--porcelain"], cwd=dest).stdout.strip())
        pull_cmd = ["git", "pull", "--rebase"] + (["--autostash"] if dirty else []) + ["origin", branch]
        res = run(pull_cmd, cwd=dest, check=False)
        if res.returncode != 0:
            run(["git", "rebase", "--abort"], cwd=dest, check=False)
            die(f"pull --rebase failed (aborted cleanly; local edits preserved):\n{(res.stderr or res.stdout).strip()}")

    sha = run(["git", "rev-parse", "--short", "HEAD"], cwd=dest).stdout.strip()
    print(f"READY {dest} ({branch} @ {sha})", flush=True)
    return 0


def _resolve_dir_and_remote(target: str, explicit_remote: str | None) -> tuple[Path, str]:
    p = Path(target)
    if p.is_dir() and (p / ".git").is_dir():
        repo_dir = p.resolve()
        full, _ = normalize_repo(repo_dir.name)
    else:
        full, name = normalize_repo(target)
        repo_dir = Path("/home/user") / name
        if not (repo_dir / ".git").is_dir():
            die(f"repo clone not found at {repo_dir} — run `fast.py repo {target}` first")
    existing = run(["git", "remote", "get-url", "origin"], cwd=repo_dir, check=False)
    remote = explicit_remote or (existing.stdout.strip() if existing.returncode == 0 and existing.stdout.strip()
                                 else f"https://github.com/{full}.git")
    return repo_dir, remote


def cmd_push(args) -> int:
    repo_dir, remote = _resolve_dir_and_remote(args.target, args.remote)
    ensure_git_config(repo_dir, remote)
    branch = args.branch

    files = list(args.files)
    if not files:
        die("list the exact owned files to commit/push (pass them after `--`)")

    for f in files:
        if is_secret_path(f):
            die(f"refusing to stage secret/credential path: {f}")

    if not args.no_preflight and (repo_dir / "tool" / "preflight.py").is_file():
        pre = subprocess.run([sys.executable, "tool/preflight.py"], cwd=str(repo_dir))
        if pre.returncode != 0:
            die(f"tool/preflight.py failed (rc={pre.returncode}); fix before pushing")

    run(["git", "add", "-A", "--", *files], cwd=repo_dir)
    staged = run(["git", "diff", "--cached", "--name-only"], cwd=repo_dir).stdout.strip().splitlines()
    for f in staged:
        if is_secret_path(f):
            run(["git", "reset", "-q", "HEAD", "--", f], cwd=repo_dir, check=False)
            die(f"secret guard blocked staged file: {f}")

    if staged:
        run(["git", "commit", "-m", args.message], cwd=repo_dir)
    else:
        ahead = run(["git", "rev-list", "--count", f"origin/{branch}..HEAD"], cwd=repo_dir, check=False)
        if ahead.returncode != 0 or ahead.stdout.strip() == "0":
            sha = run(["git", "rev-parse", "HEAD"], cwd=repo_dir).stdout.strip()
            print(f"UP TO DATE {repo_dir.name} ({branch}) sha={sha}", flush=True)
            return 0

    retries = max(1, args.retries)
    last_err = ""
    for attempt in range(1, retries + 1):
        pull = run(["git", "pull", "--rebase", "--autostash", "origin", branch], cwd=repo_dir, check=False)
        if pull.returncode != 0:
            run(["git", "rebase", "--abort"], cwd=repo_dir, check=False)
            die("CONFLICT during git pull --rebase (aborted cleanly; local commit preserved — "
                f"do NOT force-push):\n{(pull.stderr or pull.stdout).strip()}")
        push = run(["git", "push", "origin", branch], cwd=repo_dir, check=False)
        if push.returncode == 0:
            local_sha = run(["git", "rev-parse", "HEAD"], cwd=repo_dir).stdout.strip()
            remote_sha = run(["git", "rev-parse", f"origin/{branch}"], cwd=repo_dir).stdout.strip()
            if local_sha != remote_sha:
                die(f"SHA mismatch after push (local={local_sha}, origin={remote_sha})")
            print(f"PUSHED {repo_dir.name} ({branch})", flush=True)
            print(f"sha: {local_sha}", flush=True)
            print(f"files: {', '.join(staged or files)}", flush=True)
            return 0
        last_err = (push.stderr or push.stdout).strip()
        if attempt < retries:
            time.sleep(0.4 * attempt)

    die(f"push failed after {retries} attempts:\n{last_err}")
    return 1


def main() -> int:
    p = argparse.ArgumentParser(prog="fast.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("repo", help="fast clone / repair .git/config / rebase latest main")
    r.add_argument("repo", help="repo name or owner/repo (e.g. docify or Keshab1997/docify)")
    r.add_argument("--dir", help="destination directory (default: /home/user/<repo>)")
    r.add_argument("--branch", default="main")
    r.add_argument("--remote", help="override remote URL/path")
    r.set_defaults(f=cmd_repo)

    pu = sub.add_parser("push", help="preflight + secret guard + commit + auto-retry rebase/push")
    pu.add_argument("target", help="repo name, owner/repo, or local directory path")
    pu.add_argument("-m", "--message", required=True, help="conventional commit message")
    pu.add_argument("--branch", default="main")
    pu.add_argument("--remote", help="override remote URL/path")
    pu.add_argument("--no-preflight", action="store_true", help="skip tool/preflight.py")
    pu.add_argument("--retries", type=int, default=4, help="rebase+push retry count (default: 4)")
    pu.add_argument("files", nargs="+", help="exact repo-relative files to stage and push")
    pu.set_defaults(f=cmd_push)

    args = p.parse_args()
    return args.f(args)


if __name__ == "__main__":
    raise SystemExit(main())
