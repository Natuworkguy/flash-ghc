"""Explicit GitHub sign-in button using GitHub CLI's supported OAuth flow."""

import codecs
import queue
import re
import subprocess
import sys
import threading
import time

from gh_accounts import clean_env, gh_program, saved_accounts

DEVICE_URL = "https://github.com/login/device"
# New gh copies the device code by default on macOS and prints it in
# parentheses; older releases print a colon. Never forward raw CLI output.
CODE = re.compile(r"\bone[- ]time code\s*(?::\s*|\(\s*)([A-Z0-9]{4}-[A-Z0-9]{4})\b",
                  re.IGNORECASE)
ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
START_TIMEOUT = 35
AUTH_TIMEOUT = 510  # comfortably before Flash's 600-second button timeout


def say(text):
    print(text, flush=True)


def login_command(program, env):
    command = [program, "auth", "login", "--hostname", "github.com", "--web"]
    try:
        help_result = subprocess.run(
            [program, "auth", "login", "--help"], env=env,
            stdin=subprocess.DEVNULL, capture_output=True,
            text=True, timeout=5, check=False,
        )
        # Supported newer CLI flag. Avoid clipboard side effects and any
        # blocked clipboard access. No persistent gh configuration changes.
        if help_result.returncode == 0 and "--clipboard" in (help_result.stdout or ""):
            command.append("--clipboard=false")
    except (OSError, subprocess.TimeoutExpired):
        pass
    return command


def open_device_page(env):
    """Best effort: a remote/headless host may require opening it manually."""
    try:
        if sys.platform == "darwin":
            command = ["/usr/bin/open", DEVICE_URL]
        elif sys.platform == "win32":
            command = ["cmd", "/c", "start", "", DEVICE_URL]
        else:
            command = ["xdg-open", DEVICE_URL]
        done = subprocess.run(command, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=5, check=False)
        return done.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def stop_child(child):
    """Bound process cleanup; never wait indefinitely on the output pipe."""
    if child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=3)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=3)


def read_output(child, events):
    """Unbuffered chunks, so codes split across writes or CRs come through."""
    try:
        while True:
            data = child.stdout.read(4096)
            if not data:
                break
            events.put(data)
    except (OSError, ValueError):
        pass
    finally:
        events.put(None)


def wait_for_login(child, env):
    events = queue.Queue(maxsize=64)
    reader = threading.Thread(target=read_output, args=(child, events),
                              daemon=True)
    reader.start()
    started = time.monotonic()
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    tail = ""
    seen = False
    plaintext_warning = False
    exited = None
    try:
        while True:
            now = time.monotonic()
            if child.poll() is not None:
                if exited is None:
                    exited = now
                elif now - exited > 0.5:
                    # A separate inherited pipe must not keep us alive
                    # after gh itself has exited.
                    break
            if now - started >= AUTH_TIMEOUT:
                say("GitHub authorization timed out. Log in again to get a fresh device code.")
                return False, plaintext_warning
            if not seen and now - started >= START_TIMEOUT:
                say("GitHub CLI did not issue a device code. Check your network and update GitHub CLI, then try Log in again.")
                say("For a diagnostic in Terminal, use: gh auth login --hostname github.com --web")
                return False, plaintext_warning
            try:
                chunk = events.get(timeout=0.1)
            except queue.Empty:
                continue
            if chunk is None:
                # Pipe ended; still wait with a bounded deadline if gh has
                # not exited yet. Usually wait() is already immediate.
                try:
                    return child.wait(timeout=3) == 0, plaintext_warning
                except subprocess.TimeoutExpired:
                    say("GitHub CLI stopped producing output before sign-in completed. Try again.")
                    return False, plaintext_warning
            tail += decoder.decode(chunk)
            safe = ANSI.sub("", tail)
            match = CODE.search(safe)
            if match and not seen:
                seen = True
                say("One-time code: " + match.group(1).upper())
                say("Open this sign-in link: " + DEVICE_URL)
                if not open_device_page(env):
                    say("The browser did not open automatically. Open the link above and enter the code.")
            if "credentials saved in plain text" in safe.casefold():
                plaintext_warning = True
            # Keep only a short suffix to recover split code/ANSI fragments.
            # Never retain or expose other lines beyond parsing them.
            tail = tail[-4096:]
        return child.poll() == 0, plaintext_warning
    finally:
        try:
            stop_child(child)
        finally:
            reader.join(timeout=0.5)
            if not reader.is_alive():
                child.stdout.close()


def login():
    program = gh_program()
    if not program:
        say("Install GitHub CLI from https://cli.github.com/ and then try Log in again.")
        return 1
    _, previous_active = saved_accounts()
    env = clean_env()
    say("Requesting a GitHub device code. Choose the GitHub account you want to add when the browser opens.")
    command = login_command(program, env)
    # Noninteractive stdout/stderr: gh starts its supported OAuth device
    # flow without prompting for changes to git or SSH configuration. We
    # display the one-time user code, not its private access token.
    try:
        child = subprocess.Popen(
            command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, bufsize=0,
        )
    except OSError:
        say("Could not start GitHub CLI. Check your installation and try again.")
        return 1
    success, plaintext_warning = wait_for_login(child, env)
    if not success:
        say("GitHub sign-in did not finish. Check your network, update GitHub CLI if necessary, and try Log in again.")
        return 1
    reachable, now_active = saved_accounts()
    if not now_active or now_active not in reachable:
        say("GitHub CLI reported success, but Flash could not find the saved username. Check gh auth status.")
        return 1
    # gh login makes its account active by default; keep the existing
    # global CLI account if there was one, so adding another to Flash does
    # not silently change the account used by other applications.
    if previous_active and previous_active.casefold() != now_active.casefold():
        try:
            switched = subprocess.run(
                [program, "auth", "switch", "--hostname", "github.com", "--user", previous_active],
                env=env, stdin=subprocess.DEVNULL, capture_output=True,
                text=True, timeout=10, check=False,
            )
            if switched.returncode:
                say("GitHub CLI's active user changed during sign-in. Check gh auth status if needed.")
        except (OSError, subprocess.TimeoutExpired):
            say("GitHub CLI's active user changed during sign-in. Check gh auth status if needed.")
    if plaintext_warning:
        say("GitHub CLI says no system credential store was available; it saved credentials in its own configuration.")
    say("Signed in as @" + now_active + ". Pick this username in Flash's Account setting when you want to use it.")
    return 0


if __name__ == "__main__":
    raise SystemExit(login())
