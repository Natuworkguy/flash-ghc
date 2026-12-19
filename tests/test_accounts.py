"""Exercise the extension's JSON stdin/stdout provider interface."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

import provider

ALICE = "gho_fixture_alice"
BOB = "gho_fixture_bob"


class AccountsTest(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        temporary = stack.enter_context(tempfile.TemporaryDirectory())
        self.root = Path(temporary)
        self.env = stack.enter_context(patch.dict(os.environ, {
            "FLASH_SETTING_ACCOUNT": "bob",
            "FLASH_SETTING_API_KEY": ALICE,
            "COPILOT_GITHUB_TOKEN": ALICE,
            "GH_TOKEN": ALICE,
            "GITHUB_TOKEN": ALICE,
            "GH_ENTERPRISE_TOKEN": ALICE,
            "GITHUB_ENTERPRISE_TOKEN": ALICE,
        }, clear=True))
        stack.enter_context(patch.object(provider, "CACHE", self.root / "cache"))
        stack.enter_context(patch.object(provider, "REPLIES", self.root / "replies"))
        stack.enter_context(patch.object(provider.shutil, "which", return_value="/gh"))
        stack.enter_context(patch.object(provider.subprocess, "run", self.gh))
        stack.enter_context(patch.object(provider.urllib.request, "urlopen", self.http))
        self.gh_calls = []
        self.requests = []
        self.account_missing = False
        self.old_cli = False
        self.chat_status = 200
        self.sign_in_status = 200

    def gh(self, argv, **kwargs):
        self.gh_calls.append(argv)
        self.assertEqual(argv[:6], [
            "/gh", "auth", "token", "--hostname", "github.com", "--user",
        ])
        for key in ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN",
                    "GITHUB_ENTERPRISE_TOKEN"):
            self.assertNotIn(key, kwargs["env"])
        if self.old_cli and "--no-refresh" in argv:
            return subprocess.CompletedProcess(argv, 1, "",
                                               "unknown flag: --no-refresh")
        if self.account_missing:
            return subprocess.CompletedProcess(argv, 1, "",
                                               f"missing, secret {ALICE}")
        token = {"alice": ALICE, "bob": BOB}[argv[6]]
        return subprocess.CompletedProcess(argv, 0, token, "")

    def http(self, request, **kwargs):
        url = request.full_url
        token = request.get_header("Authorization").split(" ", 1)[1]
        body = json.loads(request.data) if request.data else None
        self.requests.append((url, token, body))
        issuer = "bob" if token == BOB else "alice"
        if url == provider.USER_URL:
            if self.sign_in_status != 200:
                self.reject(url, self.sign_in_status)
            return io.BytesIO(b"{}")
        if url.endswith("/models"):
            return io.BytesIO(json.dumps({"data": [{
                "id": f"test-{issuer}", "model_picker_enabled": True,
                "capabilities": {"type": "chat"},
            }]}).encode())
        if url.endswith("/chat/completions"):
            if self.chat_status != 200:
                self.reject(url, self.chat_status)
            event = {"choices": [{
                "delta": {"content": "Hello", "reasoning_opaque": issuer},
                "finish_reason": "stop",
            }]}
            return io.BytesIO(f"data: {json.dumps(event)}\n\n".encode())
        self.fail(f"Unexpected provider endpoint: {url}")

    @staticmethod
    def reject(url, status):
        raise urllib.error.HTTPError(url, status, "test", {},
                                     io.BytesIO(b"{}"))

    def call_provider(self, **request):
        stdout = io.StringIO()
        with patch.object(provider.sys, "stdin", io.StringIO(json.dumps(request))):
            with contextlib.redirect_stdout(stdout):
                provider.main()
        return [json.loads(line) for line in stdout.getvalue().splitlines()]

    def test_models_switch_and_reuse_independent_caches(self):
        for account in ("bob", "alice", "bob"):
            self.env["FLASH_SETTING_ACCOUNT"] = account
            result, = self.call_provider(action="models")
            self.assertEqual(result["models"][0]["name"], f"test-{account}")
        self.assertEqual([token for _, token, _ in self.requests],
                         [BOB, BOB, ALICE, ALICE])
        self.assertEqual([args[6] for args in self.gh_calls],
                         ["bob", "alice", "bob"])

    def test_chat_and_opaque_replay_stay_with_the_selected_account(self):
        for account in ("alice", "alice", "bob"):
            self.env["FLASH_SETTING_ACCOUNT"] = account
            items = self.call_provider(
                action="chat", model=f"test-{account}", stream=True,
                messages=[
                    {"role": "assistant", "content": "Hello"},
                    {"role": "user", "content": "Hi"},
                ],
            )
            self.assertEqual(items[0]["message"]["content"], "Hello")
            self.assertTrue(items[-1]["done"])
        chat = [(token, body) for _, token, body in self.requests if body]
        self.assertEqual([token for token, _ in chat], [ALICE, ALICE, BOB])
        self.assertEqual(chat[1][1]["messages"][0]["reasoning_opaque"], "alice")
        self.assertNotIn("reasoning_opaque", chat[2][1]["messages"][0])

    def test_responses_encrypted_reasoning_is_not_transferred(self):
        items = [{"type": "reasoning", "encrypted_content": "opaque-alice"}]
        provider.keep("Hello", [], "responses", items, ALICE)
        transcript = [{"role": "assistant", "content": "Hello"}]
        self.assertEqual(provider.responses_input(transcript, ALICE)[1], items)
        self.assertNotIn(items[0], provider.responses_input(transcript, BOB)[1])

    def test_missing_account_never_uses_key_or_environment(self):
        self.account_missing = True
        reply, = self.call_provider(action="models")
        self.assertEqual(reply["status"], 401)
        self.assertIn("bob", reply["error"])
        self.assertNotIn(ALICE, reply["error"])
        self.assertEqual(self.requests, [])

    def test_upstream_rejects_selected_account(self):
        self.sign_in_status = 403
        reply, = self.call_provider(action="models")
        self.assertEqual(reply["status"], 401)
        self.assertIn("Copilot", reply["error"])
        self.assertEqual([token for _, token, _ in self.requests], [BOB])

    def test_rate_limit_does_not_try_other_account(self):
        self.chat_status = 429
        reply, = self.call_provider(action="chat", model="test-bob")
        self.assertEqual(reply["status"], 429)
        self.assertIn("rate limiting", reply["error"])
        self.assertEqual({token for _, token, _ in self.requests}, {BOB})

    def test_chat_401_retries_only_selected_account(self):
        self.chat_status = 401
        reply, = self.call_provider(action="chat", model="test-bob")
        self.assertEqual(reply["status"], 401)
        self.assertIn("bob", reply["error"])
        self.assertEqual([args[6] for args in self.gh_calls], ["bob", "bob"])
        self.assertEqual({token for _, token, _ in self.requests}, {BOB})

    def test_unknown_no_refresh_flag_is_compatible_with_older_gh(self):
        self.old_cli = True
        reply, = self.call_provider(action="models")
        self.assertEqual(reply["models"][0]["name"], "test-bob")
        self.assertIn("--no-refresh", self.gh_calls[0])
        self.assertNotIn("--no-refresh", self.gh_calls[1])

    def test_blank_account_keeps_existing_key_order(self):
        self.env["FLASH_SETTING_ACCOUNT"] = ""
        reply, = self.call_provider(action="models")
        self.assertEqual(reply["models"][0]["name"], "test-alice")
        self.assertEqual(self.gh_calls, [])
        self.assertEqual([token for _, token, _ in self.requests], [ALICE, ALICE])

    def test_invalid_account_is_not_echoed_or_sent_to_gh(self):
        self.env["FLASH_SETTING_ACCOUNT"] = "some-private@email.example"
        reply, = self.call_provider(action="models")
        self.assertEqual(reply["status"], 400)
        self.assertNotIn("some-private", reply["error"])
        self.assertEqual(self.gh_calls, [])
        self.assertEqual(self.requests, [])


class RealGhTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("gh"), "GitHub CLI is not installed")
    def test_select_nonactive_user_with_environment_token_present(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "hosts.yml").write_text(
                f"github.com:\n    user: alice\n    oauth_token: {ALICE}\n"
                f"    users:\n        alice:\n            oauth_token: {ALICE}\n"
                f"        bob:\n            oauth_token: {BOB}\n", encoding="utf-8",
            )
            with patch.dict(os.environ, {
                "GH_CONFIG_DIR": directory,
                "GH_TOKEN": ALICE,
                "GITHUB_TOKEN": ALICE,
                "GH_NO_UPDATE_NOTIFIER": "1",
            }):
                self.assertEqual(provider._gh("bob"), BOB)
                self.assertIsNone(provider._gh("not-saved"))
                self.assertEqual(provider._gh("alice"), ALICE)
