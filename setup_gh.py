"""Install the official macOS GitHub CLI for Flash, without shell or sudo."""

import hashlib
import io
import json
import os
import platform
import re
import shutil
import stat
import sys
import tempfile
import urllib.request
import zipfile

from gh_accounts import gh_program, managed_gh

LATEST = "https://api.github.com/repos/cli/cli/releases/latest"
RELEASE = "https://github.com/cli/cli/releases/download/"
MAX_DOWNLOAD = 50 * 1024 * 1024
MAX_BINARY = 100 * 1024 * 1024


def asset(release, machine):
    arch = {"arm64": "arm64", "x86_64": "amd64"}.get(machine)
    version = str(release.get("tag_version", ""))
    if not arch or not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("No supported GitHub CLI release for this Mac.")
    name = f"gh_{version[1:]}_macOS_{arch}.zip"
    url = f"{RELEASE}{version}/{name}"
    for item in release.get("assets", []):
        if item.get("name") == name and item.get("browser_download_url") == url:
            digest = str(item.get("digest"))
            if re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
                return name, url, digest[7:]
    raise ValueError("GitHub did not publish a verified Mac download.")


class ReleaseRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        from urllib.parse import urlsplit

        url = urlsplit(newurl)
        if (url.scheme != "https" or url.hostname not in
                {"api.github.com", "github.com", "release-assets.githubusercontent.com",
                 "objects.githubusercontent.com"} or url.username or url.password):
            raise ValueError("GitHub download redirected to an unexpected site.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, maximum):
    request = urllib.request.Request(url, headers={"User-Agent": "Flash-GHC"})
    opener = urllib.request.build_opener(ReleaseRedirect())
    with opener.open(request, timeout=25) as response:
        data = response.read(maximum + 1)
    if len(data) > maximum:
        raise ValueError("GitHub sent a larger download than expected.")
    return data


def install_bytes(data, digest, name, target):
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("GitHub CLI download failed its checksum. Nothing was installed.")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entry = archive.getinfo(name.removesuffix(".zip") + "/bin/gh")
        if not 0 < entry.file_size <= MAX_BINARY or stat.S_ISLNK(entry.external_attr >> 16):
            raise ValueError("GitHub CLI archive did not contain the expected binary.")
        if target.parent.is_symlink():
            raise ValueError("The Flash GitHub CLI folder is a symlink.")
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as temp:
            from pathlib import Path

            staged = Path(temp) / "gh"
            with archive.open(entry) as source, staged.open("xb") as sink:
                shutil.copyfileobj(source, sink)
            staged.chmod(0o700)
            os.replace(staged, target)


def main():
    if gh_program():
        print("GitHub CLI is already installed. Click Connect GitHub.")
        return 0
    if sys.platform != "darwin":
        print("Install GitHub CLI from https://cli.github.com/, then click Connect GitHub.")
        return 1
    print("Downloading GitHub CLI from its official GitHub release…", flush=True)
    try:
        release = json.loads(fetch(LATEST, 1024 * 1024))
        name, url, digest = asset(release, platform.machine())
        install_bytes(fetch(url, MAX_DOWNLOAD), digest, name, managed_gh())
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        print("Couldn’t download or verify GitHub CLI. Nothing was changed. "
              "Try again, or install it from https://cli.github.com/.")
        return 1
    print("GitHub CLI is ready. Click Connect GitHub.", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
