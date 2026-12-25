"""Performance-focused regression tests: query budgets and asset delivery."""
from __future__ import annotations

import json
import re
from pathlib import Path

from django.conf import settings
from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from apps.core.context_processors import asset_version
from apps.shares.models import RateLimitEntry

from .base import ClipneticTestCase


class QueryBudgetTests(ClipneticTestCase):
    def test_management_info_fetches_items_once(self):
        _draft, result = self.make_active_share()
        manage_token = result["manage_url"].rstrip("/").rsplit("/", 1)[-1]
        with CaptureQueriesContext(connection) as ctx:
            res = self.client.get(f"/api/manage/{manage_token}/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(ctx.captured_queries), 2)
        item_selects = [
            q["sql"]
            for q in ctx.captured_queries
            if "shares_shareitem" in q["sql"].lower()
            and q["sql"].lstrip().upper().startswith("SELECT")
        ]
        self.assertEqual(len(item_selects), 1)

    def test_successful_retrieval_does_not_write_without_a_rate_limit_row(self):
        _draft, result = self.make_active_share()
        RateLimitEntry.objects.all().delete()
        with CaptureQueriesContext(connection) as ctx:
            res = self.retrieve(result["code"])
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(ctx.captured_queries), 3)
        sql = " ".join(q["sql"].upper() for q in ctx.captured_queries)
        self.assertNotIn("DELETE FROM", sql)

    def test_finalize_does_not_load_item_content(self):
        draft = self.start_share()
        added = self.add_text(draft["share_id"], draft["draft_token"], "x" * 5000)
        self.assertEqual(added.status_code, 201, added.content)
        with CaptureQueriesContext(connection) as ctx:
            res = self.finalize(draft["share_id"], draft["draft_token"])
        self.assertEqual(res.status_code, 200, res.content)
        item_selects = [
            q["sql"]
            for q in ctx.captured_queries
            if "shares_shareitem" in q["sql"].lower()
            and q["sql"].lstrip().upper().startswith("SELECT")
        ]
        self.assertTrue(item_selects)
        for sql in item_selects:
            self.assertNotIn('"content"', sql)


class AssetDeliveryTests(TestCase):
    def test_page_assets_are_versioned(self):
        html = self.client.get("/").content.decode("utf-8")
        for asset in ("css/app.css", "js/common.js", "js/landing.js", "js/theme.js"):
            self.assertRegex(html, r"/static/" + re.escape(asset) + r"\?v=[0-9a-f]+")

    def test_error_page_assets_are_versioned(self):
        res = self.client.get("/this-page-does-not-exist/")
        self.assertEqual(res.status_code, 404)
        html = res.content.decode("utf-8")
        self.assertRegex(html, r"/static/css/app\.css\?v=[0-9a-f]+")
        self.assertRegex(html, r"/static/js/theme-init\.js\?v=[0-9a-f]+")

    def test_asset_version_is_stable(self):
        self.assertRegex(asset_version(), r"^[0-9a-f]{12}$")
        self.assertEqual(asset_version(), asset_version())

    def test_vercel_config_keeps_region_and_long_static_cache(self):
        data = json.loads((Path(settings.BASE_DIR) / "vercel.json").read_text(encoding="utf-8"))
        self.assertEqual(data["regions"], ["hnd1"])
        static_headers = next(h for h in data["headers"] if h["source"] == "/static/(.*)")
        cache = next(x["value"] for x in static_headers["headers"] if x["key"] == "Cache-Control")
        self.assertIn("max-age=31536000", cache)
        self.assertIn("immutable", cache)
