"""Exercise the account picker and login button without real credentials."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import gh_accounts
import list_accounts
import login

ROOT = Path(__file__).resolve().parents[1]


class PickerTest(unittest.TestCase):
    def test_local_names_only_and_legacy_hosts(self):
        lines = """
github.com:
    user: Alice
    oauth_token: gho_actual_token_never_print
    users:
        bob:
            oauth_token: gho_other_secret_never_print
        Alice: {}
github.example.org:
    user: stranger
    users:
        stranger: {}
"""
        names, active = gh_accounts.parse_hosts(lines.splitlines())
        self.assertEqual(names, ["Alice", "bob"])
        self.assertEqual(active, "Alice")
        self.assertEqual(
            gh_accounts.parse_hosts(["github.com:", "  user: 'legacy'", "  oauth_token: hidden"]),
            (["legacy"], "legacy"),
        )

    def test_choices_command_outputs_only_names(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, "hosts.yml").write_text(
                "github.com:\n    user: alice\n    users:\n        alice: {}\n"
                "        bob:\n            oauth_token: gho_fixture_secret\n",
                encoding="utf-8",
            )
            result = subprocess.run(
                [sys.executable, str(ROOT / "list_accounts.py")],
                env={**os.environ, "GH_CONFIG_DIR": directory},
                capture_output=True, text=True, check=True,
            )
            found = json.loads(result.stdout)
            self.assertEqual([c["value"] for c in found], ["", "alice", "bob"])
            self.assertIn("active in gh", found[1]["label"])
            self.assertNotIn("gho_", result.stdout + result.stderr)
            self.assertEqual(result.stderr, "")

    def test_missing_config_is_safe_and_default_remains(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {"GH_CONFIG_DIR": directory}):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    list_accounts.main()
                self.assertEqual([c["value"] for c in json.loads(out.getvalue())], [""])

    def test_manifest_wires_commands_without_changing_saved_account_type(self):
        manifest = json.loads((ROOT / "flash-extension.json").read_text())
        account = next(s for s in manifest["settings"] if s["id"] == "account")
        action = next(s for s in manifest["settings"] if s["id"] == "login")
        self.assertEqual(account.get("type", "text"), "text")
        self.assertEqual(account["choices_run"], ["python", "./list_accounts.py"])
        self.assertEqual(action["run"], ["python", "./login.py"])
        self.assertEqual(action["type"], "button")


class LoginTest(unittest.TestCase):
    def test_login_has_no_inherited_secrets_and_restores_previous_account(self):
        class Child:
            stdout = io.BytesIO(b"! First copy your one-time code: ABCD-1234\n"
                                 b"raw gh debugging gho_fixture_token\n"
                                 b"Logged in as bob\n")
            kill = lambda self: None
            poll = lambda self: 0
            wait = lambda self, timeout=None: 0
        output = io.StringIO()
        credentials = {
            "GH_TOKEN": "secret", "GITHUB_TOKEN": "secret",
            "GH_ENTERPRISE_TOKEN": "secret", "FLASH_SETTING_API_KEY": "secret",
            "FLASH_SETTINGS": '{"api_key":"secret"}', "FLASH_WEB_TOKEN": "secret",
            "COPILOT_GITHUB_TOKEN": "secret", "GH_DEBUG": "api",
        }
        with patch.dict(os.environ, credentials):
            with patch.object(login, "gh_program", return_value="/gh"), \
                 patch.object(login, "saved_accounts", side_effect=[(["alice"], "alice"), (["alice", "bob"], "bob")]), \
                 patch.object(login.subprocess, "Popen", return_value=Child()) as spawn, \
                 patch.object(login.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run, \
                 patch.object(login, "open_device_page", return_value=True) as browser, \
                 contextlib.redirect_stdout(output):
                self.assertEqual(login.login(), 0)
        argv = spawn.call_args.args[0]
        self.assertEqual(argv, ["/gh", "auth", "login", "--hostname", "github.com", "--web"])
        self.assertEqual(spawn.call_args.kwargs["stdin"], subprocess.DEVNULL)
        env = spawn.call_args.kwargs["env"]
        self.assertFalse(credentials.keys() & env.keys())
        self.assertEqual(env["GH_PROMPT_DISABLED"], "1")
        browser.assert_called_once_with(env)
        self.assertEqual(run.call_args.args[0], [
            "/gh", "auth", "switch", "--hostname", "github.com", "--user", "alice"
        ])
        raw = output.getvalue()
        self.assertIn("ABCD-1234", raw)
        self.assertIn(login.DEVICE_URL, raw)
        self.assertIn("@bob", raw)
        self.assertNotIn("gho_", raw)

    def test_login_failure_is_reported_without_raw_tokens(self):
        class Child:
            stdout = io.BytesIO(b"Authentication failed, token gho_fixture_secret\n")
            kill = lambda self: None
            poll = lambda self: 1
            wait = lambda self, timeout=None: 1
        output = io.StringIO()
        with patch.object(login, "gh_program", return_value="/gh"), \
             patch.object(login, "saved_accounts", return_value=([], "")), \
             patch.object(login, "login_command", return_value=["/gh"]), \
             patch.object(login.subprocess, "Popen", return_value=Child()), \
             contextlib.redirect_stdout(output):
            self.assertEqual(login.login(), 1)
        self.assertIn("did not finish", output.getvalue())
        self.assertNotIn("gho_", output.getvalue())

    def test_missing_cli_is_reported(self):
        output = io.StringIO()
        with patch.object(login, "gh_program", return_value=None), \
             contextlib.redirect_stdout(output):
            self.assertEqual(login.login(), 1)
        self.assertIn("Install GitHub CLI", output.getvalue())


class RealPipeLoginTest(unittest.TestCase):
    """Run authentic child subprocesses over the same non-TTY pipes as Flash."""

    @unittest.skipIf(os.name == "nt", "the fixture is an executable Unix script")
    def test_device_code_formats_are_forwarded_before_child_can_complete(self):
        for modern in (False, True):
            with self.subTest(modern=modern), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                (root / "hosts.yml").write_text(
                    "github.com:\n    user: alice\n    users:\n        alice: {}\n")
                fake_gh = root / "gh"
                fake_gh.write_text("#!" + sys.executable + "\n" + r'''
import os, sys, time
from pathlib import Path
root = Path(os.environ["GH_CONFIG_DIR"])
modern = os.environ["TEST_MODERN"] == "1"
args = sys.argv[1:]
if args == ["auth", "login", "--help"]:
    print("--web --clipboard" if modern else "--web")
    sys.exit(0)
if args[:2] == ["auth", "switch"]:
    sys.exit(0)
expected = ["auth", "login", "--hostname", "github.com", "--web"]
if modern:
    expected.append("--clipboard=false")
assert args == expected, args
assert not sys.stdin.isatty()
assert not sys.stdout.isatty()
assert "GH_TOKEN" not in os.environ
assert "FLASH_SETTING_API_KEY" not in os.environ
# Includes the exact default-clipboard format from newer gh on macOS.
# Fragment several writes, including ANSI escapes, and omit the newline
# until the browser marker shows up: readline would deadlock.
if modern:
    pieces = [b"! One-time ", b"code (\x1b[", b"1mABCD-", b"1234\x1b[0m) copied to clipboard"]
else:
    pieces = [b"! First copy your ", b"one-time code: ABCD-", b"1234"]
for piece in pieces:
    os.write(2, piece)
    time.sleep(.02)
for _ in range(100):
    if (root / "browser-opened").exists():
        break
    time.sleep(.03)
else:
    sys.exit(7)
os.write(2, b"\nLogged in as bob; token gho_very_secret\n")
(root / "hosts.yml").write_text("github.com:\n    user: bob\n    users:\n        alice: {}\n        bob: {}\n")
''')
                fake_gh.chmod(0o700)
                def browser(env):
                    (root / "browser-opened").touch()
                    return True
                output = io.StringIO()
                with patch.dict(os.environ, {"GH_CONFIG_DIR": directory,
                                             "TEST_MODERN": "1" if modern else "0",
                                             "GH_TOKEN": "secret",
                                             "FLASH_SETTING_API_KEY": "secret"}), \
                     patch.object(login, "gh_program", return_value=str(fake_gh)), \
                     patch.object(login, "open_device_page", side_effect=browser) as opened, \
                     contextlib.redirect_stdout(output):
                    self.assertEqual(login.login(), 0, output.getvalue())
                opened.assert_called_once()
                self.assertIn("ABCD-1234", output.getvalue())
                self.assertIn("Open this sign-in link: https://github.com/login/device", output.getvalue())
                self.assertIn("@bob", output.getvalue())
                self.assertNotIn("gho_", output.getvalue())

    @unittest.skipIf(os.name == "nt", "the fixture is an executable Unix script")
    def test_missing_code_stops_child_with_actionable_message(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fake_gh = root / "gh"
            fake_gh.write_text("#!" + sys.executable + "\n" + r'''
import os, sys, time
from pathlib import Path
if "--help" in sys.argv:
    print("--web")
else:
    Path(os.environ["GH_CONFIG_DIR"], "pid").write_text(str(os.getpid()))
    time.sleep(30)
''')
            fake_gh.chmod(0o700)
            output = io.StringIO()
            import time
            started = time.monotonic()
            with patch.dict(os.environ, {"GH_CONFIG_DIR": directory}), \
                 patch.object(login, "gh_program", return_value=str(fake_gh)), \
                 patch.object(login, "START_TIMEOUT", 0.4), \
                 patch.object(login, "open_device_page") as opened, \
                 contextlib.redirect_stdout(output):
                self.assertEqual(login.login(), 1)
            self.assertLess(time.monotonic() - started, 5)
            opened.assert_not_called()
            self.assertIn("did not issue a device code", output.getvalue())
            pid = int((root / "pid").read_text())
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)

    def test_mac_uses_explicit_open_and_safe_url(self):
        with patch.object(login.sys, "platform", "darwin"), \
             patch.object(login.subprocess, "run", return_value=subprocess.CompletedProcess([], 0)) as run:
            self.assertTrue(login.open_device_page({}))
        self.assertEqual(run.call_args.args[0], ["/usr/bin/open", login.DEVICE_URL])
