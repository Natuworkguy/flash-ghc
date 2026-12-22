import hashlib
import io
import tempfile
import unittest
import zipfile
from pathlib import Path

import setup_gh


class InstallTest(unittest.TestCase):
    name = "gh_2.108.0_macOS_arm64.zip"
    url = f"https://github.com/cli/cli/releases/download/v2.108.0/{name}"

    def release(self, url=None, digest=None):
        return {"tag_version": "v2.108.0", "assets": [{
            "name": self.name, "browser_download_url": url or self.url,
            "digest": digest or "sha256:" + "a" * 64,
        }]}

    def test_only_accepts_official_digest_and_platform(self):
        self.assertEqual(setup_gh.asset(self.release(), "arm64"),
                         (self.name, self.url, "a" * 64))
        for release, arch in (
            (self.release(url="https://example.com/payload"), "arm64"),
            (self.release(digest="bad"), "arm64"),
            (self.release(), "other"),
        ):
            with self.assertRaises(ValueError):
                setup_gh.asset(release, arch)

    def test_only_writes_verified_binary(self):
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "flash" / "gh"
            buff = io.BytesIO()
            with zipfile.ZipFile(buff, "w") as archive:
                archive.writestr(self.name.removesuffix(".zip") + "/bin/gh", b"fixture")
                archive.writestr("../../never/extracted", b"bad")
            data = buff.getvalue()
            with self.assertRaises(ValueError):
                setup_gh.install_bytes(data, "0" * 64, self.name, out)
            self.assertFalse(out.exists())
            setup_gh.install_bytes(data, hashlib.sha256(data).hexdigest(),
                                   self.name, out)
            self.assertEqual(out.read_bytes(), b"fixture")
            self.assertEqual([p.name for p in out.parent.iterdir()], ["gh"])
