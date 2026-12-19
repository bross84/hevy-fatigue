"""The dashboard page, its CSS and its scripts are always rechecked, so an update shows on the next reload."""
import re
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import main

ROOT = Path(__file__).resolve().parent.parent
LOCAL = re.compile(r"<(?:script|link)\b[^>]*\b(?:src|href)\s*=\s*[\"'](/static/[^\"'?]+)", re.I)


class StaticRevalidateTest(unittest.TestCase):
    def setUp(self):
        # Requests only read files; no startup and no database.
        self.client = TestClient(main.app)

    def test_page_and_every_local_file_say_no_cache(self):
        urls = LOCAL.findall((ROOT / "static" / "index.html").read_text(encoding="utf-8"))
        self.assertTrue(any(u.endswith(".js") for u in urls), "the page loads scripts from /static/")
        for url in ["/"] + urls:
            with self.subTest(url=url):
                r = self.client.get(url)
                self.assertEqual(r.status_code, 200)
                self.assertEqual(r.headers.get("cache-control"), "no-cache")

    def test_unchanged_file_is_a_cheap_304(self):
        url = LOCAL.findall((ROOT / "static" / "index.html").read_text(encoding="utf-8"))[0]
        first = self.client.get(url)
        again = self.client.get(url, headers={"If-None-Match": first.headers["etag"]})
        self.assertEqual(again.status_code, 304)


if __name__ == "__main__":
    unittest.main()
