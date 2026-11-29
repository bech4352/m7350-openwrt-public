#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Exercise source failover and integrity checks without a network connection."""
import hashlib
import io
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import prepare


class DownloadTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cache = Path(directory.name)
        self.name = "example.apk"
        self.url = prepare.FEED + "/" + self.name
        self.data = b"example package"
        entry = (self.url, hashlib.sha256(self.data).hexdigest())
        inputs = patch.dict(prepare.INPUTS, {self.name: entry})
        inputs.start()
        self.addCleanup(inputs.stop)

    def test_fallback_to_origin(self):
        responses = [urllib.error.URLError("timeout"), io.BytesIO(self.data)]
        with patch("urllib.request.urlopen", side_effect=responses) as fetch:
            path = prepare.get_input(self.cache, self.name, False)
        self.assertEqual(path.read_bytes(), self.data)
        self.assertEqual([call.args[0] for call in fetch.call_args_list],
                         [prepare.MIRROR + self.url[len(prepare.OPENWRT):], self.url])

    def test_reject_mismatched_download(self):
        with patch("urllib.request.urlopen", return_value=io.BytesIO(b"wrong bytes")):
            with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                prepare.get_input(self.cache, self.name, False)
        self.assertFalse((self.cache / self.name).exists())


if __name__ == "__main__":
    unittest.main()
