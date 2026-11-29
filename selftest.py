#!/usr/bin/env python3
"""Offline regressions for auth, fleet vault, ci_dispatch, and prompts.

    python3 selftest.py

Uses stdlib, fake credentials, and isolated temporary files.
When piped without a local clone, the bootstrap step first downloads gh_app.py
and device_pair.py; the tests themselves are offline.
"""
from __future__ import annotations

import argparse
import atexit
import base64
import contextlib
import importlib.util
import io
import json
import html
import re
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock


def find_source() -> Path:
    here = Path(__file__).resolve().parent
    candidates = [os.environ.get("GH_APP_PY"), here / "gh_app.py",
                  Path("/home/user/agent-bootstrap/gh_app.py"), Path.cwd() / "gh_app.py"]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return Path(candidate).resolve()
    import urllib.request
    scratch = tempfile.TemporaryDirectory(prefix=".auth-selftest-src-", dir=Path.cwd())
    atexit.register(scratch.cleanup)
    dest = Path(scratch.name)
    for name in ("gh_app.py", "device_pair.py"):
        url = f"https://raw.githubusercontent.com/Keshab1997/agent-bootstrap/main/{name}"
        with urllib.request.urlopen(url, timeout=30) as response:
            (dest / name).write_bytes(response.read())
    return dest / "gh_app.py"


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


SRC = find_source()
gh = load_module("gh_app", SRC)
dp = load_module("device_pair", SRC.with_name("device_pair.py"))
OLD_TOKEN = "fake-access-before-refresh-not-a-real-credential"
OLD_REFRESH = "fake-refresh-before-rotation-not-a-real-credential"
NEW_TOKEN = "fake-access-after-refresh-not-a-real-credential"
NEW_REFRESH = "fake-refresh-after-rotation-not-a-real-credential"
DEVICE = {"device_code": "fake-device-secret", "user_code": "TEST-CODE",
          "expires_in": 900, "interval": 5, "verification_uri": "https://github.com/login/device"}
PAYLOAD = {"access_token": NEW_TOKEN, "refresh_token": NEW_REFRESH,
           "token_type": "bearer", "refresh_token_expires_in": 15638400}


def args(**overrides):
    data = dict(scope=gh.DEFAULT_SCOPE, show_only=True, force=False, token=None)
    data.update(overrides)
    return argparse.Namespace(**data)


class AuthTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix=".auth-selftest-", dir=SRC.parent)
        self.addCleanup(self.directory.cleanup)
        directory = self.directory.name
        paths = dict(SECRET_DIR=directory, WORKSPACE_SECRET_DIR=None,
                     TOKEN_FILE=os.path.join(directory, "access.txt"),
                     REFRESH_FILE=os.path.join(directory, "refresh.txt"),
                     STATE_FILE=os.path.join(directory, "state.json"),
                     DEVICE_STATE_FILE=os.path.join(directory, "device_state.json"),
                     FLEET_FILE=os.path.join(directory, "fleet.json"),
                     FALLBACK_FILE=os.path.join(directory, "fallback.json"),
                     KEY_FILE=os.path.join(directory, "app_private_key.pem"))
        self.patch(mock.patch.multiple(gh, **paths))
        self.output = io.StringIO()
        self.patch(contextlib.redirect_stdout(self.output))
        self.patch(contextlib.redirect_stderr(self.output))
        self.now = 1000.0
        self.patch(mock.patch.object(gh.time, "time", side_effect=lambda: self.now))
        self.patch(mock.patch.object(gh.time, "sleep", side_effect=self.sleep))
        self.patch(mock.patch.object(gh.urllib.request, "urlopen",
                                     side_effect=AssertionError("tests must not use the network")))
        self.api = self.patch(mock.patch.object(gh, "_api", return_value=(200, {"login": "test-user"})))
        self.expiry = self.patch(mock.patch.object(gh, "token_expiry", return_value=None))
        self.post = self.patch(mock.patch.object(gh, "_post_form",
                                                 side_effect=AssertionError("unexpected token request")))
        self.start = self.patch(mock.patch.object(gh, "start_device_flow",
                                                  side_effect=lambda *a, **k: dict(DEVICE)))

    def patch(self, patcher):
        # context managers as well as unittest.mock patches are supported.
        value = patcher.__enter__()
        self.addCleanup(patcher.__exit__, None, None, None)
        return value

    def sleep(self, seconds):
        self.assertGreaterEqual(seconds, 0)
        self.now += seconds

    def saved_session(self, refresh=True):
        gh._write_secret(gh.TOKEN_FILE, OLD_TOKEN)
        if refresh:
            gh._write_secret(gh.REFRESH_FILE, OLD_REFRESH)

    def respond(self, response):
        self.post.side_effect = None
        self.post.return_value = response

    def expired_then_recovered(self):
        self.api.side_effect = lambda *a, **kw: (
            (200, {"login": "test-user"}) if kw.get("token") == NEW_TOKEN
            else (401, {"message": "Bad credentials"}))
        self.respond((200, dict(PAYLOAD)))

    def pending(self, **updates):
        d = dict(DEVICE, issued_at=self.now, client_id=gh.CLIENT_ID)
        d.update(updates)
        gh._write_json(gh.DEVICE_STATE_FILE, d)
        return d

    def assert_no_pairing(self):
        self.start.assert_not_called()

    def test_valid_token_skips_device_flow(self):
        self.saved_session()
        self.assertEqual(gh.cmd_connect(args()), 0)
        self.assertIn("ALREADY CONNECTED", self.output.getvalue())
        self.assert_no_pairing()
        self.post.assert_not_called()

    def test_expired_access_refreshes_before_pairing(self):
        self.saved_session()
        self.expired_then_recovered()
        self.assertEqual(gh.cmd_connect(args()), 0)
        self.assertEqual(gh._read(gh.TOKEN_FILE), NEW_TOKEN)
        self.assertEqual(gh._read(gh.REFRESH_FILE), NEW_REFRESH)
        self.assert_no_pairing()
        self.assertEqual(self.post.call_count, 1)

    def test_status_recovers_without_device_flow(self):
        self.saved_session()
        self.expired_then_recovered()
        self.assertEqual(gh.cmd_status(None), 0)
        self.assertIn("verdict         : PAIRED", self.output.getvalue())
        self.assert_no_pairing()

    def test_missing_access_but_saved_refresh_recovers(self):
        gh._write_secret(gh.REFRESH_FILE, OLD_REFRESH)
        self.expired_then_recovered()
        self.assertEqual(gh.cmd_connect(args()), 0)
        self.assert_no_pairing()

    def test_dead_access_without_refresh_needs_one_code(self):
        self.saved_session(refresh=False)
        self.api.return_value = (401, {})
        self.assertEqual(gh.cmd_connect(args()), 0)
        self.assertEqual(self.start.call_count, 1)
        self.post.assert_not_called()

    def test_rejected_refresh_allows_new_pairing(self):
        self.saved_session()
        self.api.return_value = (401, {})
        self.respond((400, {"error": "bad_refresh_token"}))
        self.assertEqual(gh.cmd_connect(args()), 0)
        self.assertEqual(self.start.call_count, 1)

    def test_transient_refresh_errors_never_start_a_flow(self):
        self.saved_session()
        self.api.return_value = (401, {})
        for status, error in ((0, "transport"), (429, "rate_limit"), (503, "unavailable"),
                              (400, "unknown_error"), (401, "incorrect_client_credentials")):
            with self.subTest(status=status, error=error):
                self.respond((status, {"error": error}))
                self.assertEqual(gh.cmd_connect(args()), 1)
                self.assert_no_pairing()
                self.assertEqual(gh._read(gh.REFRESH_FILE), OLD_REFRESH)

    def test_api_blips_do_not_refresh_or_pair(self):
        self.saved_session()
        for status in (0, 403, 429, 500):
            with self.subTest(status=status):
                self.api.return_value = (status, {})
                self.assertEqual(gh.cmd_connect(args()), 1)
                self.assert_no_pairing()
                self.post.assert_not_called()

    def test_status_failure_never_opens_a_flow(self):
        self.assertEqual(gh.cmd_status(None), 1)
        self.assertIn("NOT PAIRED", self.output.getvalue())
        self.assert_no_pairing()

    def test_status_distinguishes_network_error_from_logout(self):
        self.saved_session()
        self.api.return_value = (503, {})
        self.assertEqual(gh.cmd_status(None), 1)
        self.assertIn("UNCONFIRMED", self.output.getvalue())
        self.assert_no_pairing()

    def test_missing_expiry_and_valid_token_does_not_rotate(self):
        self.saved_session()
        self.assertTrue(gh.refresh()[0])
        self.post.assert_not_called()

    def test_missing_expiry_and_network_error_does_not_rotate(self):
        self.saved_session()
        self.api.return_value = (0, {})
        self.assertFalse(gh.refresh()[0])
        self.post.assert_not_called()

    def test_far_expiry_does_not_rotate(self):
        self.saved_session()
        self.expiry.return_value = datetime.now(timezone.utc) + timedelta(hours=7)
        self.assertTrue(gh.refresh()[0])
        self.post.assert_not_called()

    def test_near_expiry_rotates_and_saves_both_tokens(self):
        self.saved_session()
        self.expiry.return_value = datetime.now(timezone.utc) + timedelta(seconds=30)
        self.respond((200, dict(PAYLOAD)))
        self.assertTrue(gh.refresh()[0])
        self.assertEqual(gh._read(gh.REFRESH_FILE), NEW_REFRESH)

    def test_failed_refresh_keeps_working_access(self):
        self.saved_session()
        self.respond((400, {"error": "bad_refresh_token"}))
        result = gh._refresh_result(force=True)
        self.assertTrue(result.ok)
        self.assertFalse(result.needs_pairing)

    def test_dead_refresh_and_dead_access_explain_repair(self):
        self.saved_session()
        self.api.return_value = (401, {})
        self.respond((400, {"error": "bad_refresh_token"}))
        result = gh._refresh_result(force=True)
        self.assertFalse(result.ok)
        self.assertTrue(result.needs_pairing)
        self.assertIn("re-pair", result.message)

    def test_post_refresh_check_error_does_not_pair(self):
        self.saved_session()
        self.api.side_effect = [(401, {}), (503, {})]
        self.respond((200, dict(PAYLOAD)))
        self.assertEqual(gh.cmd_connect(args()), 1)
        self.assert_no_pairing()
        self.assertEqual(gh._read(gh.TOKEN_FILE), NEW_TOKEN)

    def test_rotation_lock_does_not_rotate_the_winner_again(self):
        self.saved_session()

        @contextlib.contextmanager
        def another_process_wins(*a, **kw):
            gh._store_tokens(dict(PAYLOAD), "test")
            yield

        with mock.patch.object(gh, "_secret_lock", another_process_wins):
            result = gh._refresh_result(force=True)
        self.assertTrue(result.ok)
        self.post.assert_not_called()

    def test_rotation_winner_verification_blip_preserves_refresh(self):
        self.saved_session()
        self.api.return_value = (503, {})

        @contextlib.contextmanager
        def another_process_wins(*a, **kw):
            gh._store_tokens(dict(PAYLOAD), "test")
            yield

        with mock.patch.object(gh, "_secret_lock", another_process_wins):
            result = gh._refresh_result(force=True)
        self.assertFalse(result.ok)
        self.assertFalse(result.needs_pairing)
        self.post.assert_not_called()

    def test_force_can_replace_code_even_with_live_token(self):
        self.saved_session()
        self.pending(device_code="old-device")
        self.assertEqual(gh.cmd_connect(args(force=True)), 0)
        self.assertEqual(self.start.call_count, 1)
        self.assertEqual(gh.load_device_state()["device_code"], DEVICE["device_code"])

    def test_manual_token_cannot_inherit_old_refresh_or_pending_code(self):
        self.saved_session()
        self.pending()
        self.assertEqual(gh.cmd_connect(args(token=NEW_TOKEN)), 0)
        self.assertFalse(os.path.exists(gh.REFRESH_FILE))
        self.assertIsNone(gh.load_device_state())
        self.assertEqual(gh._read(gh.TOKEN_FILE), NEW_TOKEN)

    def test_atomic_write_restores_private_permissions(self):
        gh._write_secret(gh.TOKEN_FILE, OLD_TOKEN)
        os.chmod(gh.TOKEN_FILE, 0o644)
        gh._write_secret(gh.TOKEN_FILE, NEW_TOKEN)
        self.assertEqual(os.stat(gh.TOKEN_FILE).st_mode & 0o777, 0o600)
        self.assertFalse(list(Path(self.directory.name).glob(".pending-*")))

    def test_show_only_saves_resumable_code_privately(self):
        self.assertEqual(gh.cmd_connect(args()), 0)
        state = gh.load_device_state()
        self.assertEqual(state["issued_at"], self.now)
        self.assertEqual(state["client_id"], gh.CLIENT_ID)
        self.assertEqual(os.stat(gh.DEVICE_STATE_FILE).st_mode & 0o777, 0o600)

    def test_github_app_device_flow_omits_oauth_scopes(self):
        self.assertEqual(gh._scope_param("read:user repo"), None)
        self.assertEqual(gh._scope_param(""), None)
        self.assertEqual(gh._scope_param("offline_access"), "offline_access")
        with mock.patch.object(gh, "CLIENT_ID", "abcdef1234567890abcd"):
            self.assertEqual(gh._scope_param("read:user repo"), "read:user repo")

    def test_interrupt_after_printing_keeps_same_code(self):
        with mock.patch.object(gh, "poll", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                gh.cmd_connect(args(show_only=False))
        original = gh.load_device_state()
        self.assertEqual(gh.cmd_connect(args()), 0)
        self.assertEqual(self.start.call_count, 1)
        self.assertEqual(gh.load_device_state(), original)

    def test_repeated_connect_does_not_request_another_code(self):
        gh.cmd_connect(args())
        self.now += 100
        gh.cmd_connect(args())
        self.assertEqual(self.start.call_count, 1)
        self.assertEqual(gh.load_device_state()["issued_at"], 1000)
        self.assertIn("800s remaining", self.output.getvalue())

    def test_helper_start_reuses_connect_state(self):
        gh.cmd_connect(args())
        self.assertEqual(dp.start(), 0)
        self.assertEqual(self.start.call_count, 1)

    def test_helper_start_does_not_pair_a_live_session(self):
        self.saved_session()
        self.assertEqual(dp.start(), 0)
        self.assert_no_pairing()

    def test_expired_pending_code_is_replaced_once(self):
        self.pending(issued_at=self.now - 901)
        self.assertEqual(gh.cmd_connect(args()), 0)
        self.assertEqual(self.start.call_count, 1)
        self.assertEqual(gh.load_device_state()["issued_at"], self.now)

    def test_legacy_helper_state_without_client_id_is_accepted(self):
        d = self.pending()
        del d["client_id"]
        gh._write_json(gh.DEVICE_STATE_FILE, d)
        self.assertEqual(gh.get_device_flow()["device_code"], d["device_code"])
        self.assert_no_pairing()

    def test_corrupt_state_is_not_silently_replaced(self):
        for bad in ("not json", "[]", '{"device_code": "partial"}'):
            with self.subTest(bad=bad):
                gh._write_secret(gh.DEVICE_STATE_FILE, bad)
                with self.assertRaises(SystemExit):
                    gh.get_device_flow()
                self.assert_no_pairing()

    def test_wrong_app_pending_code_requires_explicit_replacement(self):
        self.pending(client_id="another-app")
        with self.assertRaises(SystemExit):
            gh.get_device_flow()
        self.assert_no_pairing()
        gh.get_device_flow(force=True)
        self.assertEqual(gh.load_device_state()["client_id"], gh.CLIENT_ID)

    def test_force_recovers_corrupt_state(self):
        gh._write_secret(gh.DEVICE_STATE_FILE, "broken json")
        self.assertEqual(gh.cmd_connect(args(force=True)), 0)
        self.assertIsNotNone(gh.load_device_state())

    def test_bounded_poll_resumes_without_restarting_expiry_or_interval(self):
        d = self.pending()
        self.respond((400, {"error": "authorization_pending"}))
        self.assertIsNone(gh.poll(d, budget=3))
        self.assertEqual(self.post.call_count, 1)
        saved = gh.load_device_state()
        self.assertEqual(saved["issued_at"], 1000)
        self.assertEqual(saved["next_poll_at"], 1005)
        self.assertIsNone(gh.poll(saved, budget=2))
        self.assertEqual(self.post.call_count, 1)
        self.assertIsNone(gh.poll(gh.load_device_state(), budget=1))
        self.assertEqual(self.post.call_count, 2)

    def test_slow_down_survives_restart(self):
        d = self.pending()
        self.respond((400, {"error": "slow_down"}))
        self.assertIsNone(gh.poll(d, budget=1))
        saved = gh.load_device_state()
        self.assertEqual(saved["interval"], 10)
        self.assertEqual(saved["next_poll_at"], 1010)
        self.assertIsNone(gh.poll(saved, budget=2))
        self.assertEqual(self.post.call_count, 1)

    def test_approval_saves_access_and_refresh_before_clearing_state(self):
        d = self.pending()
        self.respond((200, dict(PAYLOAD)))
        self.assertEqual(gh.poll(d, budget=60), PAYLOAD)
        self.assertEqual(gh._read(gh.TOKEN_FILE), NEW_TOKEN)
        self.assertEqual(gh._read(gh.REFRESH_FILE), NEW_REFRESH)
        self.assertIsNone(gh.load_device_state())

    def test_connect_completes_shared_polling_path(self):
        self.respond((200, dict(PAYLOAD)))
        self.assertEqual(gh.cmd_connect(args(show_only=False)), 0)
        self.assertEqual(gh._read(gh.REFRESH_FILE), NEW_REFRESH)
        self.assertIsNone(gh.load_device_state())

    def test_helper_polls_code_created_by_connect(self):
        gh.cmd_connect(args())
        self.respond((200, dict(PAYLOAD)))
        self.assertEqual(dp.poll(60), 0)
        self.assertEqual(self.start.call_count, 1)
        self.assertEqual(gh._read(gh.REFRESH_FILE), NEW_REFRESH)
        self.assertIsNone(gh.load_device_state())

    def test_helper_after_approval_does_not_start_new_flow(self):
        self.saved_session()
        self.assertEqual(dp.poll(60), 0)
        self.assert_no_pairing()

    def test_helper_budget_timeout_keeps_pending_code(self):
        self.pending()
        self.respond((400, {"error": "authorization_pending"}))
        self.assertEqual(dp.poll(1), 5)
        self.assertIsNotNone(gh.load_device_state())
        self.assert_no_pairing()

    def test_helper_expired_code_never_silently_starts_another(self):
        self.pending(issued_at=self.now - 901)
        self.assertEqual(dp.poll(60), 3)
        self.post.assert_not_called()
        self.assert_no_pairing()

    def test_poll_uses_original_expiry(self):
        d = self.pending(issued_at=self.now - 899)
        self.respond((400, {"error": "authorization_pending"}))
        with self.assertRaisesRegex(SystemExit, "EXPIRED"):
            gh.poll(d, budget=60)
        self.assertEqual(self.now, 1001)
        self.assertIsNone(gh.load_device_state())
        self.assertEqual(self.post.call_count, 1)

    def test_denial_clears_only_that_pending_flow(self):
        d = self.pending()
        self.respond((400, {"error": "access_denied"}))
        with self.assertRaisesRegex(SystemExit, "access_denied"):
            gh.poll(d, budget=60)
        self.assertIsNone(gh.load_device_state())
        self.assert_no_pairing()

    def test_poll_transport_error_preserves_code_and_backs_off(self):
        d = self.pending()
        self.respond((0, {"error": "transport"}))
        self.assertIsNone(gh.poll(d, budget=1))
        self.assertEqual(gh.load_device_state()["interval"], 10)
        self.assert_no_pairing()

    def test_transport_backoff_never_reduces_server_poll_interval(self):
        d = self.pending(interval=75)
        self.respond((0, {"error": "transport"}))
        self.assertIsNone(gh.poll(d, budget=1))
        self.assertEqual(gh.load_device_state()["interval"], 75)

    def test_poll_configuration_error_keeps_code_without_repair(self):
        d = self.pending()
        self.respond((400, {"error": "incorrect_client_credentials"}))
        with self.assertRaisesRegex(SystemExit, "do not request another code"):
            gh.poll(d, budget=60)
        self.assertIsNotNone(gh.load_device_state())

    def test_helper_without_code_or_session_does_not_mint_code(self):
        self.assertEqual(dp.poll(60), 2)
        self.assert_no_pairing()
        self.post.assert_not_called()

    def test_second_poller_is_rejected_without_network(self):
        d = self.pending()
        with mock.patch.object(gh, "_secret_lock", side_effect=BlockingIOError):
            with self.assertRaisesRegex(SystemExit, "already being polled"):
                gh.poll(d, budget=60)
        self.post.assert_not_called()

    def test_old_poller_cannot_delete_new_pending_code(self):
        old = self.pending()
        self.pending(device_code="newer-device")
        gh.clear_device_state(old)
        self.assertEqual(gh.load_device_state()["device_code"], "newer-device")

    def test_nonfinite_lifetimes_are_rejected(self):
        for value in (float("inf"), float("nan"), -1):
            with self.subTest(value=value):
                self.pending(expires_in=value)
                with self.assertRaises(SystemExit):
                    gh.load_device_state()
                self.assert_no_pairing()

    def test_replaced_flow_cannot_store_late_approval(self):
        d = self.pending()

        def late_response(*a, **kw):
            self.pending(device_code="replacement-device")
            return 200, dict(PAYLOAD)

        self.post.side_effect = late_response
        with self.assertRaisesRegex(SystemExit, "replaced"):
            gh.poll(d, budget=60)
        self.assertIsNone(gh._read(gh.TOKEN_FILE))
        self.assertEqual(gh.load_device_state()["device_code"], "replacement-device")

    def test_token_write_failure_does_not_clear_pending_code(self):
        d = self.pending()
        self.respond((200, dict(PAYLOAD)))
        real_write = gh._write_secret

        def interrupted_write(path, value):
            if path == gh.REFRESH_FILE:
                raise OSError("simulated interrupted write")
            return real_write(path, value)

        with mock.patch.object(gh, "_write_secret", side_effect=interrupted_write):
            with self.assertRaises(OSError):
                gh.poll(d, budget=60)
        self.assertIsNotNone(gh.load_device_state())

    def test_console_and_metadata_do_not_contain_full_credentials(self):
        self.respond((200, dict(PAYLOAD)))
        gh.cmd_connect(args(show_only=False))
        output = self.output.getvalue() + Path(gh.STATE_FILE).read_text()
        for secret in (NEW_TOKEN, NEW_REFRESH, DEVICE["device_code"]):
            self.assertNotIn(secret, output)
        state = json.loads(Path(gh.STATE_FILE).read_text())
        self.assertTrue(state["has_refresh_token"])


class FleetTests(unittest.TestCase):
    """One shared vault session; rotation by one sandbox never orphans another."""

    FLEET_TOKEN = "fake-fleet-access-not-a-real-credential"
    FLEET_REFRESH = "fake-fleet-refresh-not-a-real-credential"
    OWN_TOKEN = "fake-own-access-not-a-real-credential"
    DEAD_TOKEN = "fake-dead-access-not-a-real-credential"

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix=".fleet-selftest-", dir=SRC.parent)
        self.addCleanup(self.directory.cleanup)
        d = self.directory.name
        paths = dict(SECRET_DIR=d, WORKSPACE_SECRET_DIR=None,
                     TOKEN_FILE=os.path.join(d, "access.txt"),
                     REFRESH_FILE=os.path.join(d, "refresh.txt"),
                     STATE_FILE=os.path.join(d, "state.json"),
                     DEVICE_STATE_FILE=os.path.join(d, "device_state.json"),
                     FLEET_FILE=os.path.join(d, "fleet.json"),
                     FALLBACK_FILE=os.path.join(d, "fallback.json"),
                     KEY_FILE=os.path.join(d, "app_private_key.pem"),
                     VAULT_REPO="Keshab1997/test-vault")
        self.patch(mock.patch.multiple(gh, **paths))
        self.output = io.StringIO()
        self.patch(contextlib.redirect_stdout(self.output))
        self.patch(contextlib.redirect_stderr(self.output))
        self.now = 2000.0
        self.patch(mock.patch.object(gh.time, "time", side_effect=lambda: self.now))
        self.patch(mock.patch.object(gh.time, "sleep", side_effect=self.sleep))
        self.patch(mock.patch.object(gh.urllib.request, "urlopen",
                                     side_effect=AssertionError("tests must not use the network")))
        self.valid = {self.FLEET_TOKEN, self.OWN_TOKEN}
        self.vault_session = None
        self.vault_sha = None
        self.writes = 0
        self.repo_exists = False
        self.created = []
        self.user_status = None
        self.expiry = self.patch(mock.patch.object(gh, "token_expiry", return_value=None))
        self.post = self.patch(mock.patch.object(gh, "_post_form",
                                                 side_effect=AssertionError("unexpected token request")))
        self.start = self.patch(mock.patch.object(gh, "start_device_flow",
                                                  side_effect=lambda *a, **k: dict(DEVICE)))
        self.api = self.patch(mock.patch.object(gh, "_api", side_effect=self.router))

    def patch(self, patcher):
        value = patcher.__enter__()
        self.addCleanup(patcher.__exit__, None, None, None)
        return value

    def sleep(self, seconds):
        self.assertGreaterEqual(seconds, 0)
        self.now += seconds

    def router(self, method, path, token=None, payload=None):
        if path == "/user":
            if self.user_status is not None:
                return self.user_status, {}
            if token in self.valid:
                return 200, {"login": "test-user", "name": "Test User"}
            return 401, {"message": "Bad credentials"}
        if path == f"/repos/{gh.VAULT_REPO}":
            return (200, {}) if self.repo_exists else (404, {"message": "Not Found"})
        if path == "/user/repos" and method == "POST":
            self.repo_exists = True
            self.created.append(payload)
            return 201, {"full_name": gh.VAULT_REPO}
        if path == f"/repos/{gh.VAULT_REPO}/contents/{gh.VAULT_PATH}":
            if token not in self.valid:
                return 401, {"message": "Bad credentials"}
            if method == "GET":
                if self.vault_session is None:
                    return 404, {"message": "Not Found"}
                content = base64.b64encode(json.dumps(self.vault_session).encode()).decode()
                return 200, {"content": content, "sha": self.vault_sha}
            if method == "PUT":
                if self.vault_session is None and payload.get("sha"):
                    return 409, {"message": "conflict"}
                if self.vault_session is not None and payload.get("sha") != self.vault_sha:
                    return 409, {"message": "conflict"}
                self.writes += 1
                self.vault_session = json.loads(base64.b64decode(payload["content"]).decode())
                self.vault_sha = f"sha-{self.writes}"
                return 200, {"content": {"sha": self.vault_sha}}
        return 404, {"message": "unexpected path"}

    def vault_with(self, access_token=None, refresh_token=None, non_expiring=True, generation=1):
        self.repo_exists = True
        self.vault_session = {"schema": 1, "client_id": gh.CLIENT_ID, "account": gh.ACCOUNT,
                              "access_token": access_token or self.FLEET_TOKEN,
                              "refresh_token": refresh_token,
                              "non_expiring": non_expiring, "generation": generation}
        self.vault_sha = "sha-0"

    def linked(self):
        gh._write_json(gh.FLEET_FILE, {"vault_repo": gh.VAULT_REPO, "generation": 1})

    def own_session(self, refresh=True):
        gh._write_secret(gh.TOKEN_FILE, self.OWN_TOKEN)
        if refresh:
            gh._write_secret(gh.REFRESH_FILE, OLD_REFRESH)

    def respond(self, response):
        self.post.side_effect = None
        self.post.return_value = response

    def test_connect_publishes_fleet_when_vault_missing(self):
        self.valid.add(NEW_TOKEN)
        self.respond((200, dict(PAYLOAD)))
        self.assertEqual(gh.cmd_connect(args(show_only=False)), 0)
        self.assertTrue(self.repo_exists)
        self.assertEqual(self.vault_session["access_token"], NEW_TOKEN)
        self.assertEqual(self.vault_session["generation"], 1)
        self.assertTrue(os.path.exists(gh.FLEET_FILE))
        self.assertIn("published", self.output.getvalue())

    def test_connect_adopts_existing_fleet_session(self):
        self.vault_with()
        self.valid.add(NEW_TOKEN)
        self.respond((200, dict(PAYLOAD)))
        self.assertEqual(gh.cmd_connect(args(show_only=False)), 0)
        self.assertEqual(gh._read(gh.TOKEN_FILE), self.FLEET_TOKEN)
        fallback = json.loads(Path(gh.FALLBACK_FILE).read_text())
        self.assertEqual(fallback["access_token"], NEW_TOKEN)
        self.assertTrue(os.path.exists(gh.FLEET_FILE))
        self.assertIn("adopted", self.output.getvalue())

    def test_connect_repairs_dead_vault_session(self):
        self.vault_with(access_token=self.DEAD_TOKEN)
        self.valid.add(NEW_TOKEN)
        self.respond((200, dict(PAYLOAD)))
        self.assertEqual(gh.cmd_connect(args(show_only=False)), 0)
        self.assertEqual(self.vault_session["access_token"], NEW_TOKEN)
        self.assertEqual(gh._read(gh.TOKEN_FILE), NEW_TOKEN)

    def test_nonexpiring_token_needs_no_refresh_or_pairing(self):
        gh._write_secret(gh.TOKEN_FILE, self.OWN_TOKEN)
        gh._write_json(gh.STATE_FILE, {"non_expiring": True})
        self.assertTrue(gh.refresh()[0])
        self.post.assert_not_called()
        self.assertEqual(gh.cmd_connect(args()), 0)
        self.assertIn("ALREADY CONNECTED", self.output.getvalue())
        self.start.assert_not_called()

    def test_status_recovers_fleet_via_fallback_key(self):
        self.linked()
        self.vault_with()
        gh._write_secret(gh.TOKEN_FILE, self.DEAD_TOKEN)
        gh._write_json(gh.FALLBACK_FILE, {"access_token": self.FLEET_TOKEN})
        self.assertEqual(gh.cmd_status(None), 0)
        self.assertIn("PAIRED", self.output.getvalue())
        self.assertEqual(gh._read(gh.TOKEN_FILE), self.FLEET_TOKEN)

    def test_rotation_keeps_the_vault_current(self):
        self.linked()
        self.own_session(refresh=True)
        self.vault_with(access_token=self.OWN_TOKEN, refresh_token=OLD_REFRESH, non_expiring=False)
        self.expiry.return_value = datetime.now(timezone.utc) + timedelta(seconds=30)
        self.valid.add(NEW_TOKEN)
        self.respond((200, dict(PAYLOAD)))
        self.assertTrue(gh.refresh()[0])
        self.assertEqual(gh._read(gh.REFRESH_FILE), NEW_REFRESH)
        self.assertEqual(self.vault_session["access_token"], NEW_TOKEN)
        self.assertEqual(self.vault_session["generation"], 2)

    def test_stale_local_copy_adopts_vault_winner_without_rotating(self):
        self.linked()
        self.own_session(refresh=True)
        self.vault_with()
        self.expiry.return_value = datetime.now(timezone.utc) + timedelta(seconds=30)
        self.assertTrue(gh.refresh()[0])
        self.post.assert_not_called()
        self.assertEqual(gh._read(gh.TOKEN_FILE), self.FLEET_TOKEN)

    def test_nonexpiring_session_upgrades_an_expiring_vault(self):
        self.vault_with(non_expiring=False, refresh_token=self.FLEET_REFRESH)
        self.own_session(refresh=False)
        gh._write_json(gh.STATE_FILE, {"non_expiring": True})
        note = gh._fleet_sync(self.OWN_TOKEN)
        self.assertIn("published", note)
        self.assertEqual(self.vault_session["access_token"], self.OWN_TOKEN)
        self.assertTrue(self.vault_session["non_expiring"])
        self.assertEqual(gh._read(gh.TOKEN_FILE), self.OWN_TOKEN)

    def test_valid_local_session_repairs_a_stale_vault(self):
        self.linked()
        self.own_session(refresh=True)
        self.vault_with(access_token=self.DEAD_TOKEN)
        result = gh._refresh_result(force=True)
        self.assertTrue(result.ok)
        self.assertEqual(self.vault_session["access_token"], self.OWN_TOKEN)
        self.assertEqual(gh._read(gh.TOKEN_FILE), self.OWN_TOKEN)

    def test_unverified_vault_session_is_left_untouched(self):
        self.linked()
        self.own_session(refresh=False)
        self.vault_with()
        self.user_status = (503, {})
        note = gh._fleet_sync(self.OWN_TOKEN)
        self.assertIn("unverified", note)
        self.assertEqual(self.vault_session["access_token"], self.FLEET_TOKEN)
        self.assertEqual(gh._read(gh.TOKEN_FILE), self.OWN_TOKEN)

    def test_dead_everything_asks_for_one_pairing(self):
        self.linked()
        self.vault_with(access_token=self.DEAD_TOKEN)
        gh._write_secret(gh.TOKEN_FILE, self.DEAD_TOKEN)
        self.assertEqual(gh.cmd_status(None), 1)
        self.assertIn("NOT PAIRED", self.output.getvalue())

    def test_fleet_publish_command_round_trip(self):
        self.own_session(refresh=False)
        self.assertEqual(gh.cmd_fleet(argparse.Namespace(action="publish")), 0)
        self.assertEqual(self.vault_session["access_token"], self.OWN_TOKEN)
        self.assertEqual(gh.cmd_fleet(argparse.Namespace(action="status")), 0)
        self.assertIn("linked", self.output.getvalue())

    def test_revoked_user_token_recovers_via_cached_app_private_key(self):
        # When another agent authorizes via Device Flow and GitHub revokes this
        # sandbox's ghu_ token, the cached .pem key mints an installation token
        # to read the updated vault session and adopt the new shared token.
        fake_pem = "-----BEGIN RSA PRIVATE KEY-----\nMIIBOgIBAAJBALR...\n-----END RSA PRIVATE KEY-----"
        inst_token = "ghs_fake_installation_token_for_vault_recovery"
        self.linked()
        self.vault_with(access_token=self.FLEET_TOKEN, generation=4)
        self.valid.add(inst_token)
        gh._write_secret(gh.TOKEN_FILE, self.DEAD_TOKEN)
        gh._write_json(gh.FALLBACK_FILE, {"access_token": self.DEAD_TOKEN})
        gh._write_secret(gh.KEY_FILE, fake_pem)
        with mock.patch.object(gh, "_jwt", return_value="fake-jwt"), \
             mock.patch.object(gh, "_mint_installation_token", return_value=(inst_token, "2026-11-29T19:45:00Z")):
            self.assertEqual(gh.cmd_status(None), 0)
        self.assertIn("PAIRED", self.output.getvalue())
        self.assertEqual(gh._read(gh.TOKEN_FILE), self.FLEET_TOKEN)

    def test_workspace_mirror_restores_wiped_secrets_and_pending_device_code(self):
        ws_dir = tempfile.TemporaryDirectory(prefix=".ws-mirror-", dir=SRC.parent)
        self.addCleanup(ws_dir.cleanup)
        sec_dir = tempfile.TemporaryDirectory(prefix=".sec-default-", dir=SRC.parent)
        self.addCleanup(sec_dir.cleanup)
        tok_path = os.path.join(sec_dir.name, "gh_token.txt")
        dev_path = os.path.join(sec_dir.name, "device_state.json")
        with mock.patch.multiple(gh, _DEFAULT_SECRET_DIR=sec_dir.name,
                                 SECRET_DIR=sec_dir.name,
                                 WORKSPACE_SECRET_DIR=ws_dir.name,
                                 TOKEN_FILE=tok_path,
                                 DEVICE_STATE_FILE=dev_path):
            gh._write_secret(tok_path, self.FLEET_TOKEN)
            gh._write_json(dev_path, {"device_code": "dc-1", "user_code": "ABCD-1234",
                                      "issued_at": 1900.0, "expires_in": 900, "interval": 5, "next_poll_at": 0})
            os.remove(tok_path)
            os.remove(dev_path)
            self.assertEqual(gh._read(tok_path), self.FLEET_TOKEN)
            self.assertTrue(os.path.exists(tok_path))
            loaded = gh.load_device_state()
            self.assertEqual(loaded["user_code"], "ABCD-1234")

    def test_device_pair_poll_auto_joins_fleet_in_one_shot(self):
        self.vault_with(non_expiring=True, generation=5)
        gh.cmd_connect(args(show_only=True))
        self.post.side_effect = [(200, {"access_token": self.OWN_TOKEN, "token_type": "bearer"})]
        self.assertEqual(dp.poll(60), 0)
        self.assertEqual(gh._read(gh.TOKEN_FILE), self.FLEET_TOKEN)
        self.assertIsNotNone(gh._fleet_meta())
        self.assertIn("adopted the shared fleet session", self.output.getvalue())


class FastGitTests(unittest.TestCase):
    @unittest.skipUnless((SRC.parent / "fast.py").exists(), "fast.py missing")
    def setUp(self):
        self.fast_script = str(SRC.parent / "fast.py")
        self.tmp = tempfile.TemporaryDirectory(prefix=".fast-selftest-", dir=SRC.parent)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.bare = self.root / "remote.git"
        subprocess.run(["git", "init", "--bare", "-b", "main", str(self.bare)], check=True, capture_output=True)
        seed = self.root / "seed"
        subprocess.run(["git", "clone", str(self.bare), str(seed)], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(seed), "config", "user.name", "Test"], check=True)
        subprocess.run(["git", "-C", str(seed), "config", "user.email", "t@example.com"], check=True)
        (seed / "shared.txt").write_text("base\n")
        subprocess.run(["git", "-C", str(seed), "add", "shared.txt"], check=True)
        subprocess.run(["git", "-C", str(seed), "commit", "-m", "chore: init"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(seed), "push", "origin", "main"], check=True, capture_output=True)

    def run_fast(self, *cli_args):
        return subprocess.run([sys.executable, self.fast_script, *cli_args],
                              capture_output=True, text=True)

    def test_repo_clone_and_dropped_git_config_recovery(self):
        work = self.root / "work"
        r = self.run_fast("repo", "fixture", "--dir", str(work), "--remote", str(self.bare))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("READY", r.stdout)

        # Simulate Arena dropping .git/config while uncommitted edits exist
        (work / "wip.txt").write_text("unsaved\n")
        os.remove(work / ".git" / "config")
        r2 = self.run_fast("repo", "fixture", "--dir", str(work), "--remote", str(self.bare))
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertEqual((work / "wip.txt").read_text(), "unsaved\n")
        fm = subprocess.run(["git", "-C", str(work), "config", "core.fileMode"],
                            capture_output=True, text=True, check=True).stdout.strip()
        self.assertEqual(fm, "false")

    def test_parallel_workers_push_race_auto_rebases_cleanly(self):
        wa, wb = self.root / "worker_a", self.root / "worker_b"
        for w in (wa, wb):
            r = self.run_fast("repo", "fixture", "--dir", str(w), "--remote", str(self.bare))
            self.assertEqual(r.returncode, 0, r.stderr)

        (wa / "a.txt").write_text("from A\n")
        (wb / "b.txt").write_text("from B\n")
        ra = self.run_fast("push", str(wa), "-m", "feat(a): add a", "--", "a.txt")
        self.assertEqual(ra.returncode, 0, ra.stderr)
        self.assertIn("PUSHED", ra.stdout)

        # Worker B is behind origin/main; fast.py push must rebase cleanly and push
        rb = self.run_fast("push", str(wb), "-m", "feat(b): add b", "--", "b.txt")
        self.assertEqual(rb.returncode, 0, rb.stderr)
        self.assertIn("PUSHED", rb.stdout)

        tree = subprocess.run(["git", "--git-dir", str(self.bare), "ls-tree", "--name-only", "main"],
                              capture_output=True, text=True, check=True).stdout.splitlines()
        self.assertEqual(sorted(tree), ["a.txt", "b.txt", "shared.txt"])

    def test_real_conflict_aborts_cleanly_without_force_push(self):
        wa, wb = self.root / "ca", self.root / "cb"
        for w in (wa, wb):
            self.assertEqual(self.run_fast("repo", "fixture", "--dir", str(w), "--remote", str(self.bare)).returncode, 0)
        (wa / "shared.txt").write_text("worker A change\n")
        (wb / "shared.txt").write_text("worker B change\n")
        self.assertEqual(self.run_fast("push", str(wa), "-m", "fix: a", "--", "shared.txt").returncode, 0)
        rb = self.run_fast("push", str(wb), "-m", "fix: b", "--", "shared.txt")
        self.assertNotEqual(rb.returncode, 0)
        self.assertIn("CONFLICT", rb.stderr)
        self.assertFalse((wb / ".git" / "rebase-merge").exists())

    def test_secret_guard_and_preflight_gate(self):
        w = self.root / "sec"
        self.assertEqual(self.run_fast("repo", "fixture", "--dir", str(w), "--remote", str(self.bare)).returncode, 0)
        for bad in ("google-services.json", "android/upload.jks", ".env.local", "secrets/gh_token.txt"):
            p = w / bad
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("nope\n")
            res = self.run_fast("push", str(w), "-m", "oops", "--", bad)
            self.assertNotEqual(res.returncode, 0, bad)
            self.assertIn("secret", res.stderr.lower())

        # Failing tool/preflight.py blocks commit/push
        tool_dir = w / "tool"
        tool_dir.mkdir(exist_ok=True)
        (tool_dir / "preflight.py").write_text("import sys; sys.exit(1)\n")
        (w / "ok.txt").write_text("hello\n")
        res = self.run_fast("push", str(w), "-m", "feat: blocked by preflight", "--", "ok.txt")
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("preflight.py failed", res.stderr)


class CiDispatchTests(unittest.TestCase):
    @unittest.skipUnless((SRC.parent / "ci_dispatch.py").exists(), "ci_dispatch.py missing")
    def test_failed_log_shows_failing_step_and_is_bounded(self):
        ci_dispatch = load_module("ci_dispatch", SRC.parent / "ci_dispatch.py")
        lines = ["##[group]Run flutter test", "flutter test"] + \
                [f"ok line {i}" for i in range(30)] + \
                ["##[error]Process completed with exit code 1.", "test failed: home_screen_test.dart"]
        out = ci_dispatch.failed_log("Keshab1997/fixture", 42, tail=8,
                                     fetch=lambda _p: "\n".join(lines) + "\n")
        self.assertIn("##[error]Process completed with exit code 1.", out)
        self.assertIn("test failed: home_screen_test.dart", out)
        self.assertTrue(all(line.startswith("      | ") for line in out.splitlines()))

        bounded = ci_dispatch.failed_log("Keshab1997/fixture", 42, tail=3,
                                         fetch=lambda _p: "a\nb\nc\nd\ne\n")
        self.assertEqual(len(bounded.splitlines()), 3)

        def boom(_p):
            raise RuntimeError("no permission")

        self.assertIn("log unavailable", ci_dispatch.failed_log("Keshab1997/fixture", 42, fetch=boom))
        self.assertIn("empty log", ci_dispatch.failed_log("Keshab1997/fixture", 42, fetch=lambda _p: ""))


class PromptTests(unittest.TestCase):
    PROMPT_FILES = ("AGENT_PROMPT.md", "CAPTAIN_PROMPT.md", "WORKER_PROMPT.md")
    ALL_DOCS = ("README.md", "AGENT_PROMPT.md", "CAPTAIN_PROMPT.md", "WORKER_PROMPT.md")

    @unittest.skipUnless((SRC.parent / "CAPTAIN_PROMPT.md").exists(), "no local docs in standalone mode")
    def test_prompts_use_device_flow_and_fast_helpers(self):
        for name in self.PROMPT_FILES:
            text = (SRC.parent / name).read_text()
            self.assertIn("gh_app.py connect --show-only", text, name)
            self.assertIn("device_pair.py poll 60", text, name)
            self.assertIn("captain_secrets", text, name)
            self.assertIn("[ -x /var/tmp/flutter/bin/flutter ]", text, name)
            self.assertIn("fast.py repo", text, name)
            self.assertIn("fast.py push", text, name)
            self.assertIn("tool/preflight.py", text, name)
            self.assertIn("core.fileMode false", text, name)

        captain = (SRC.parent / "CAPTAIN_PROMPT.md").read_text()
        self.assertIn("ci_dispatch.py", captain)
        self.assertIn("--last --logs", captain)
        self.assertIn("Captain ready — কাজ বলো।", captain)

        worker = (SRC.parent / "WORKER_PROMPT.md").read_text()
        self.assertIn("Never** dispatch CI", worker)
        self.assertIn("Worker ready — কাজ বলো।", worker)

        agent = (SRC.parent / "AGENT_PROMPT.md").read_text()
        self.assertIn("ci_dispatch.py", agent)
        self.assertIn("Ready — কাজ বলো।", agent)

    @unittest.skipUnless((SRC.parent / "README.md").exists(), "no local docs in standalone mode")
    def test_repo_is_clean_with_no_stale_doc_references(self):
        md_files = sorted(p.relative_to(SRC.parent).as_posix() for p in SRC.parent.rglob("*.md")
                          if ".git" not in p.parts)
        self.assertEqual(md_files, sorted(self.ALL_DOCS))
        self.assertFalse((SRC.parent / "captain").exists())
        removed = (
            "CAPTAIN_START_PROMPT.md", "AGENT_START_PROMPT.md", "WORKER_START_PROMPT.md",
            "NEXT_TIME_BANGLA.md", "FASTLANE.md", "SPEED_POLICY.md", "GITHUB_BRIEFS.md",
            "HOW_TO_START_BN.md", "LEDGER.md", "WORKER_BRIEF_TEMPLATE.md",
            "task_spec.py", "ledger.py", "batch_status.py", "fastlane_selftest.py",
            "captain_up.sh", "captain/ci_dispatch.py", "fetch-brief", "Option B",
            "arena/*", "docs/agent-briefs/",
        )
        for name in self.ALL_DOCS:
            text = (SRC.parent / name).read_text()
            for needle in removed:
                self.assertNotIn(needle, text, f"{name} still references {needle}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
