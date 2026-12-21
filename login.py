"""Explicit GitHub sign-in button using GitHub CLI's supported OAuth flow."""

import re
import subprocess
import sys
import threading

from gh_accounts import clean_env, gh_program, saved_accounts

DEVICE_URL = "https://github.com/login/device"
CODE = re.compile(r"one-time code:\s*([A-Z0-9]{4}-[A-Z0-9]{4})\b",
                  re.IGNORECASE)


def say(text):
    print(text, flush=True)


def open_device_page(env):
    """Best effort: a remote/headless host may require opening it manually."""
    try:
        if sys.platform == "darwin":
            command = ["/usr/bin/open", DEVICE_URL]
        elif sys.platform == "win32":
            command = ["cmd", "/c", "start", "", DEVICE_URL]
        else:
            command = ["xdg-open", DEVICE_URL]
        subprocess.run(command, env=env, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        pass


def login():
    program = gh_program()
    if not program:
        say("Install GitHub CLI from https://cli.github.com/ and then try Log in again.")
        return 1
    _, previous_active = saved_accounts()
    env = clean_env()
    say("Opening GitHub device authorization. Choose the GitHub account you want to add.")
    say("If no browser opens, visit " + DEVICE_URL + " and enter the one-time code shown here.")
    # No prompt/PTY: gh initiates its official device flow, and does not
    # request Git credential setup or SSH key changes. Avoid logging raw gh
    # output because other CLI versions might include sensitive diagnostics.
    try:
        child = subprocess.Popen(
            [program, "auth", "login", "--hostname", "github.com", "--web"],
            env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8",
            errors="replace",
        )
    except OSError:
        say("Could not start GitHub CLI. Check your installation and try again.")
        return 1
    # Finish before the Flash settings button's 600-second maximum.
    timer = threading.Timer(540, child.kill)
    timer.daemon = True
    timer.start()
    seen = False
    plaintext_warning = False
    try:
        with child.stdout:
            for line in child.stdout:
                match = CODE.search(line)
                if match and not seen:
                    seen = True
                    say("One-time code: " + match.group(1).upper())
                    say(DEVICE_URL)
                    open_device_page(env)
                if "credentials saved in plain text" in line.casefold():
                    plaintext_warning = True
        status = child.wait()
    finally:
        timer.cancel()
        if child.poll() is None:
            child.kill()
            child.wait()
    if status != 0:
        say("GitHub sign-in did not finish. Check your network or expired code, then try again.")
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
