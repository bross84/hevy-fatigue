"""The host pages must load their scripts and styles from this server, not public CDNs (#143)."""
import re
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

import main

ROOT = Path(__file__).resolve().parent.parent
PAGES = sorted((ROOT / "static").glob("*.html"))
TAG = re.compile(r"<(?:script|link)\b[^>]*\b(?:src|href)\s*=\s*[\"']([^\"']+)[\"']", re.I)


def asset_urls(page):
    return TAG.findall(page.read_text(encoding="utf-8"))


class LocalPageAssetsTest(unittest.TestCase):
    def test_pages_exist(self):
        self.assertTrue(any(p.name == "index.html" for p in PAGES))

    def test_no_external_scripts_or_styles(self):
        for page in PAGES:
            for url in asset_urls(page):
                with self.subTest(page=page.name, url=url):
                    self.assertNotRegex(url, r"^(?:https?:)?//", "load this from the app's own server")

    def test_training_vendor_files_exist(self):
        for page in PAGES:
            for url in asset_urls(page):
                if url.startswith("/training/static/vendor/"):
                    with self.subTest(page=page.name, url=url):
                        path = ROOT / "training" / "static" / url[len("/training/static/"):].split("?")[0]
                        self.assertTrue(path.is_file(), f"{path} is missing")

    def test_tab_icon_is_served_as_a_png(self):
        # #371: the training pages use this address too.
        response = TestClient(main.app).get("/resources/favicon.png")
        self.assertEqual(200, response.status_code)
        self.assertEqual("image/png", response.headers["content-type"])
        self.assertTrue(response.content.startswith(b"\x89PNG"))

    def test_dashboard_loads_chart_and_markdown_locally(self):
        urls = asset_urls(ROOT / "static" / "index.html")
        self.assertIn("/training/static/vendor/chart-4.4.0.umd.js", urls)
        self.assertTrue(any(u.startswith("/training/static/vendor/marked-") for u in urls))

    def test_dashboard_styles_live_in_their_own_file(self):
        # #315 step 1: the dashboard's styles moved out of the page; the page links them where the block was.
        page = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("<style", page)
        self.assertIn('<link rel="stylesheet" href="/static/dashboard.css?v=6">', page.split("</head>")[0])
        self.assertTrue((ROOT / "static" / "dashboard.css").is_file())

    def test_settings_and_ai_chat_scripts_load_in_order(self):
        # #315 steps 2-3: Settings, AI Coach chat and Workouts load before the page script (their functions are page-wide);
        # the trial and Hevy backup cards load last, after the elements they look up.
        page = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
        head, body = page.split("</head>")
        for name, version in (("settings.js", 2), ("ai-chat.js", 1), ("workouts.js", 1)):
            self.assertIn(f'<script src="/static/{name}?v={version}"></script>', head)
        self.assertTrue(body.rstrip().endswith('<script src="/static/trial-backup-settings.js?v=1"></script>\n</body>\n</html>'))
        # #315 steps 4-7: Exercises sets up its listeners when it runs, so it loads after the markup; the other screens follow, just before the
        # page script.
        self.assertIn('<script src="/static/exercises.js?v=3"></script>\n<script src="/static/trends.js?v=2"></script>\n<script src="/static/dashboard-cards.js?v=2"></script>\n<script src="/static/checkin.js?v=1"></script>\n<script src="/static/hevy-sync.js?v=1"></script>\n<script src="/static/log-tab.js?v=1"></script>\n<script src="/static/movement-trend.js?v=1"></script>\n<script>\n', body)
        for name in ("settings.js", "ai-chat.js", "workouts.js", "exercises.js", "trends.js", "dashboard-cards.js", "checkin.js", "hevy-sync.js", "log-tab.js", "movement-trend.js", "trial-backup-settings.js"):
            self.assertTrue((ROOT / "static" / name).is_file())


if __name__ == "__main__":
    unittest.main()
