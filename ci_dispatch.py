#!/usr/bin/env python3
"""Dispatch a repo's manual CI (workflow_dispatch) and optionally watch it.

Used by the Captain (or a standalone agent) once a batch is pushed to `main`.
Workers never dispatch CI.

Rules:
  * dispatch only after local checks pass and commits are pushed,
  * never dispatch the same unchanged tree twice to fish for a pass,
  * on a red run, read the failing job log first before fixing.

    python3 ci_dispatch.py owner/repo [--workflow NAME|ID|FILE]
        [--ref BRANCH] [--watch SECONDS] [--logs] [--tail N]
        [--input k=v]... [--dry-run]
    python3 ci_dispatch.py owner/repo --last [--logs] [--watch SECONDS]

--ref defaults to `main` (accepts any branch).
--logs prints the tail of each failed job's log in the same call.
--last inspects the latest run (no dispatch) and optionally watches / reads logs.

Workflow resolution: --workflow (numeric id | exact name | filename), else a
workflow whose name contains "flutter ci", else flutter-ci.yml, else the
repo's only workflow; otherwise candidates are listed (exit 2).

Exit codes: 0 dispatched-and-success (or dispatched, no --watch) ·
1 run failed/cancelled · 2 usage/resolution/auth · 3 still running at
--watch timeout. For long watches prefer a background process.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

BOOT = Path(__file__).resolve().parent
if str(BOOT) not in sys.path:
    sys.path.insert(0, str(BOOT))
import gh_app  # noqa: E402

_CACHED_TOKEN: str | None = None


def _token() -> str:
    global _CACHED_TOKEN
    if _CACHED_TOKEN is None:
        _CACHED_TOKEN = gh_app.get_token()
    return _CACHED_TOKEN


def api(method: str, path: str, payload: dict | None = None):
    st, data = gh_app._api(method, path, token=_token(), payload=payload)
    if st == 0 or st >= 400:
        detail = json.dumps(data)[:400] if isinstance(data, (dict, list)) else str(data)[:400]
        raise SystemExit(f"ERROR: {method} {path} -> HTTP {st or 'transport'}\n{detail}\n"
                         "paired? run: python3 gh_app.py connect")
    return data


def candidates(wfs: list[dict]) -> str:
    return "\n".join(f"  {w['id']}  {w['name']}  ({w.get('path', '').split('/')[-1]})" for w in wfs)


def resolve(repo: str, want: str | None) -> dict:
    data = api("GET", f"/repos/{repo}/actions/workflows") or {}
    wfs = [w for w in data.get("workflows", []) if w.get("state") != "disabled_manually"]
    if not wfs:
        raise SystemExit(f"ERROR: {repo} has no Actions workflows")
    if want:
        for w in wfs:
            if str(w["id"]) == want or w["name"] == want or w.get("path", "").split("/")[-1] == want:
                return w
        raise SystemExit(f"ERROR: no workflow matches {want!r}. Available:\n{candidates(wfs)}")
    hits = [w for w in wfs if "flutter ci" in w["name"].lower()] \
        or [w for w in wfs if w.get("path", "").split("/")[-1] == "flutter-ci.yml"]
    if len(hits) == 1:
        return hits[0]
    if len(wfs) == 1:
        return wfs[0]
    raise SystemExit(f"ERROR: ambiguous — pick one with --workflow:\n{candidates(wfs)}")


def failed_log(repo: str, job_id: int, tail: int = 40, fetch=None) -> str:
    """Tail of a failed job's log, with the failing step first. Best-effort.

    `fetch(path)` returns the raw text body for an API path; injectable for
    offline testing.
    """
    fetch = fetch or raw_text
    try:
        raw = fetch(f"/repos/{repo}/actions/jobs/{job_id}/logs") or ""
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - a log must never break the report
        return f"      (log unavailable: {exc.__class__.__name__})"
    lines = raw.splitlines()
    if not lines:
        return "      (empty log)"
    marks = [i for i, line in enumerate(lines)
             if line.startswith("##[error]") or "Error:" in line or "FAILED" in line]
    start = max(0, (marks[0] if marks else len(lines)) - 5)
    chunk = lines[start:start + max(tail, 1)]
    return "\n".join("      | " + line[:400] for line in chunk)


def raw_text(path: str) -> str:
    st, data = gh_app._api("GET", path, token=_token())
    if st == 0 or st >= 400:
        raise RuntimeError(f"HTTP {st}")
    if isinstance(data, dict) and "_raw" in data:
        return str(data["_raw"])
    return json.dumps(data)


def _report_completed(repo: str, run: dict, show_logs: bool, tail: int) -> int:
    jobs = (api("GET", f"/repos/{repo}/actions/runs/{run['id']}/jobs") or {}).get("jobs", [])
    failed = [j for j in jobs
              if j.get("conclusion") not in (None, "success", "skipped", "neutral")]
    for j in failed:
        print(f"    FAILED job: {j.get('name')} -> {j.get('html_url')}", flush=True)
        if show_logs:
            print(failed_log(repo, j["id"], tail), flush=True)
    if run.get("conclusion") == "success":
        print("CI green.", flush=True)
        return 0
    print("CI red — read the failing job log before fixing.", flush=True)
    return 1


def _watch_run(repo: str, run_id: int, watch: int, show_logs: bool, tail: int, last_state: str = "") -> int:
    deadline = time.time() + max(watch, 0)
    run = None
    last = last_state
    while True:
        run = api("GET", f"/repos/{repo}/actions/runs/{run_id}") or {}
        state = f"{run.get('status')}{'/' + run['conclusion'] if run.get('conclusion') else ''}"
        if state != last:
            print(f"  run #{run.get('run_number')} {state}  {run.get('html_url')}", flush=True)
            last = state
        if run.get("status") == "completed":
            return _report_completed(repo, run, show_logs, tail)
        remaining = deadline - time.time()
        if remaining <= 0:
            print(f"still running ({watch}s): {run.get('html_url')}", flush=True)
            return 3
        time.sleep(min(8, remaining))


def main() -> int:
    p = argparse.ArgumentParser(prog="ci_dispatch.py", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("repo", help="owner/name, e.g. Keshab1997/docify")
    p.add_argument("--workflow", help="workflow id | exact name | filename (default: auto)")
    p.add_argument("--ref", default="main", help="branch to run on (default: main)")
    p.add_argument("--last", action="store_true",
                   help="inspect latest run without dispatching (combine with --logs or --watch)")
    p.add_argument("--watch", type=int, default=0, metavar="SECONDS",
                   help="poll until the run completes, up to SECONDS (0 = fire and forget)")
    p.add_argument("--logs", action="store_true",
                   help="print the tail of each failed job's log (with --watch or --last)")
    p.add_argument("--tail", type=int, default=40, metavar="LINES",
                   help="lines per failed job log with --logs (default 40)")
    p.add_argument("--input", action="append", default=[], metavar="K=V",
                   help="workflow_dispatch input (repeatable)")
    p.add_argument("--dry-run", action="store_true", help="resolve + print the POST, do not send")
    args = p.parse_args()

    if "/" not in args.repo:
        raise SystemExit("ERROR: repo must be owner/name")

    if args.last:
        wf_id = resolve(args.repo, args.workflow)["id"] if args.workflow else None
        data = api("GET", f"/repos/{args.repo}/actions/runs?per_page=10") or {}
        runs = data.get("workflow_runs") or []
        if wf_id is not None:
            runs = [r for r in runs if r.get("workflow_id") == wf_id]
        if args.ref:
            branch_runs = [r for r in runs if r.get("head_branch") == args.ref]
            if branch_runs:
                runs = branch_runs
        if not runs:
            raise SystemExit(f"ERROR: no workflow runs found for {args.repo}")
        run = runs[0]
        state = f"{run.get('status')}{'/' + run['conclusion'] if run.get('conclusion') else ''}"
        print(f"  run #{run.get('run_number')} ({run.get('name')}) {state}  "
              f"sha={str(run.get('head_sha', ''))[:7]}  {run.get('html_url')}", flush=True)
        if run.get("status") == "completed":
            return _report_completed(args.repo, run, args.logs, args.tail)
        if args.watch > 0:
            return _watch_run(args.repo, run["id"], args.watch, args.logs, args.tail, last_state=state)
        return 3

    wf = resolve(args.repo, args.workflow)
    inputs = {}
    for kv in args.input:
        if "=" not in kv:
            raise SystemExit(f"ERROR: --input must be K=V (got {kv!r})")
        k, v = kv.split("=", 1)
        inputs[k] = v
    payload: dict = {"ref": args.ref}
    if inputs:
        payload["inputs"] = inputs
    post_path = f"/repos/{args.repo}/actions/workflows/{wf['id']}/dispatches"

    if args.dry_run:
        print(json.dumps({"dry_run": True, "repo": args.repo,
                          "workflow": {"id": wf["id"], "name": wf["name"], "path": wf.get("path")},
                          "post": post_path, "payload": payload}, indent=1))
        return 0

    t0 = datetime.now(timezone.utc)
    api("POST", post_path, payload)
    print(f"dispatched: {wf['name']} ({args.repo}) ref={args.ref} at {t0:%Y-%m-%dT%H:%M:%S}Z", flush=True)
    if args.watch <= 0:
        print(f"no --watch: check later with `python3 ci_dispatch.py {args.repo} --last --logs`", flush=True)
        return 0

    floor = (t0 - timedelta(seconds=90)).strftime("%Y-%m-%dT%H:%M:%SZ")
    deadline = time.time() + args.watch
    delay = 5
    while time.time() < deadline:
        time.sleep(min(delay, max(0, deadline - time.time())))
        delay = 8
        data = api("GET", f"/repos/{args.repo}/actions/runs?per_page=10") or {}
        for r in data.get("workflow_runs", []):
            if r.get("workflow_id") == wf["id"] and r.get("event") == "workflow_dispatch" \
                    and (r.get("created_at") or "") >= floor:
                left = max(0, int(deadline - time.time()))
                return _watch_run(args.repo, r["id"], left, args.logs, args.tail)
    print(f"still running at --watch timeout ({args.watch}s): run not visible yet", flush=True)
    return 3


if __name__ == "__main__":
    raise SystemExit(main())
