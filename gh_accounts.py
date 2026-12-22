"""Read only username metadata from the GitHub CLI's local configuration.

GitHub CLI stores metadata and, when no credential store is available,
tokens in hosts.yml. Never output that file or any other configuration value.
The provider itself uses the supported gh auth token --user API for credentials.
"""

import os
import re
import shutil
import sys
from pathlib import Path

USERNAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,38}\Z")
KEY = re.compile(r"""^( *)(?:([A-Za-z0-9_.-]+)|"([A-Za-z0-9_.-]+)"|'([A-Za-z0-9_.-]+)'):\s*(.*?)\s*$""")


def managed_gh():
    return Path.home() / ".flash" / "github-cli" / "gh"


def gh_program():
    return shutil.which("gh") or next(
        (str(p) for p in ("/opt/homebrew/bin/gh", "/usr/local/bin/gh",
                          "/usr/bin/gh", managed_gh())
         if Path(p).is_file() and os.access(p, os.X_OK)), None,
    )


def config_dir():
    if os.environ.get("GH_CONFIG_DIR"):
        return Path(os.environ["GH_CONFIG_DIR"])
    if os.environ.get("XDG_CONFIG_HOME"):
        return Path(os.environ["XDG_CONFIG_HOME"]) / "gh"
    if sys.platform == "win32" and os.environ.get("APPDATA"):
        return Path(os.environ["APPDATA"]) / "GitHub CLI"
    return Path.home() / ".config" / "gh"


def parse_hosts(lines):
    """Recognize the small subset of block mappings emitted by gh itself."""
    active = ""
    names = []
    github = False
    field_indent = None
    users_indent = None
    account_indent = None
    for line in lines:
        # Only mapping keys with a conservative character set, never nested
        # credential values. Comments, blanks and other YAML forms are ignored.
        match = KEY.fullmatch(line.rstrip("\r\n"))
        if not match:
            continue
        spaces, bare, double, single, value = match.groups()
        indent = len(spaces)
        key = bare or double or single
        if indent == 0:
            if github and key != "github.com":
                break
            github = key == "github.com" and not value
            field_indent = users_indent = account_indent = None
            continue
        if not github:
            continue
        if field_indent is None:
            field_indent = indent
        if indent == field_indent:
            users_indent = account_indent = None
            if key == "users" and not value:
                users_indent = indent
            elif key == "user":
                candidate = value.split(" #", 1)[0].strip().strip("'\"")
                if USERNAME.fullmatch(candidate):
                    active = candidate
            continue
        if users_indent is None or indent <= users_indent:
            continue
        if account_indent is None:
            account_indent = indent
        if indent == account_indent and USERNAME.fullmatch(key):
            # gh stores an account as a mapping or an empty mapping if its
            # token lives in the system keychain, never as a scalar value.
            if not value or value == "{}":
                names.append(key)
    if active:
        names.append(active)
    unique = {}
    for name in names:
        unique[name.casefold()] = name
    return sorted(unique.values(), key=str.casefold), active


def saved_accounts():
    path = config_dir() / "hosts.yml"
    try:
        if not path.is_file() or path.stat().st_size > 1024 * 1024:
            return [], ""
        with path.open(encoding="utf-8") as file:
            return parse_hosts(file)
    except (OSError, UnicodeError):
        return [], ""


def clean_env():
    """Sign-in must use the chosen browser user, not inherited API tokens."""
    omit = {
        "GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN",
        "GITHUB_ENTERPRISE_TOKEN", "COPILOT_GITHUB_TOKEN",
        "FLASH_SETTINGS", "GH_DEBUG", "DEBUG", "GH_FORCE_TTY",
        "GH_REFRESH_LOG_PATH", "CLICOLOR_FORCE",
    }
    env = {k: v for k, v in os.environ.items()
           if k.upper() not in omit and not k.upper().startswith("FLASH_")}
    env.update(GH_PROMPT_DISABLED="1", GH_NO_UPDATE_NOTIFIER="1",
               NO_COLOR="1", CLICOLOR="0", GH_SPINNER_DISABLED="1")
    return env
