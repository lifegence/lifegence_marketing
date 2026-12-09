# Copyright (c) 2026, Lifegence Corporation
# License: Apache-2.0. See license.txt

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, now_datetime

from lifegence_marketing import assets
from lifegence_marketing.marketing.doctype.marketing_asset.test_marketing_asset import make_asset

IGNORE_TEST_RECORD_DEPENDENCIES = ["Marketing Campaign", "User", "CRM Lead", "Lead"]

HAS_CRM = "crm" in frappe.get_installed_apps()


def ask(asset, email=None, **kw):
	email = email or f"buyer-{frappe.generate_hash(length=8)}@example.com"
	return assets.request_assets(
		assets=[asset.slug],
		full_name="Taro Test",
		email=email,
		company="Example Inc.",
		privacy_consent=1,
		source="example.com",
		**kw,
	)


class TestMarketingAssetRequest(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		frappe.local.response = frappe._dict()
		self.asset = make_asset()

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def test_public_list_shows_only_published_without_urls(self):
		hidden = make_asset(title="Draft", published=0, external_url=None)
		frappe.set_user("Guest")
		rows = assets.get_public_assets()
		ids = [r["id"] for r in rows]
		self.assertIn(self.asset.name, ids)
		self.assertNotIn(hidden.name, ids)
		self.assertNotIn("external_url", rows[0])
		self.assertNotIn("file", rows[0])

	def test_request_makes_request_and_link(self):
		out = ask(self.asset)
		self.assertEqual(len(out["requests"]), 1)
		req = frappe.get_doc("Marketing Asset Request", out["requests"][0]["request"])
		self.assertEqual(len(req.token), 32)
		self.assertIn(req.token, out["requests"][0]["download_url"])
		self.assertEqual(frappe.db.get_value("Marketing Asset", self.asset.name, "request_count"), 1)

	def test_unpublished_or_unknown_assets_are_refused(self):
		draft = make_asset(title="Draft", published=0, external_url=None)
		with self.assertRaises(frappe.ValidationError):
			ask(draft)

	def test_consent_and_email_required(self):
		with self.assertRaises(frappe.ValidationError):
			assets.request_assets(
				assets=[self.asset.slug], full_name="A", email="buyer@example.com", privacy_consent=0
			)
		with self.assertRaises(frappe.ValidationError):
			ask(self.asset, email="not-an-email")

	def test_plain_user_cannot_record(self):
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			ask(self.asset)

	def test_lead_once_per_email_and_utm(self):
		if not HAS_CRM:
			self.skipTest("Frappe CRM is not installed")
		first = ask(
			self.asset, utm={"utm_source": "google", "utm_campaign": "launch"}, landing_page="/resources/"
		)
		self.assertTrue(first["new_lead"])
		self.assertEqual(first["lead_doctype"], "CRM Lead")
		lead = frappe.get_doc("CRM Lead", first["lead"])
		self.assertEqual(lead.source, assets.asset_settings().lead_source)
		req = frappe.get_doc("Marketing Asset Request", first["requests"][0]["request"])
		self.assertEqual((req.utm_source, req.utm_campaign), ("google", "launch"))
		self.assertTrue(frappe.db.exists("FCRM Note", {"reference_docname": lead.name}))
		second = ask(make_asset(title="Another"), email=lead.email)
		self.assertFalse(second["new_lead"])
		self.assertEqual(second["lead"], lead.name)
		self.assertIsNone(frappe.flags.lm_attr)

	def test_download_counts_and_redirects(self):
		req = frappe.get_doc("Marketing Asset Request", ask(self.asset)["requests"][0]["request"])
		frappe.set_user("Guest")
		assets.download(req.token)
		self.assertEqual(frappe.local.response["type"], "redirect")
		self.assertEqual(frappe.local.response["location"], "https://example.com/guide")
		row = frappe.db.get_value(
			"Marketing Asset Request",
			req.name,
			["download_count", "status", "first_downloaded"],
			as_dict=True,
		)
		self.assertEqual((row.download_count, row.status), (1, "Downloaded"))
		self.assertTrue(row.first_downloaded)
		self.assertEqual(frappe.db.get_value("Marketing Asset", self.asset.name, "download_count"), 1)

	def test_download_serves_private_file(self):
		frappe.set_user("Administrator")
		asset = make_asset(title="PDF", external_url=None, published=0)
		f = frappe.get_doc(
			{
				"doctype": "File",
				"file_name": "guide.txt",
				"is_private": 1,
				"content": b"guide text",
				"attached_to_doctype": "Marketing Asset",
				"attached_to_name": asset.name,
			}
		).insert()
		asset.file = f.file_url
		asset.published = 1
		asset.save()
		req = frappe.get_doc("Marketing Asset Request", ask(asset)["requests"][0]["request"])
		frappe.set_user("Guest")
		assets.download(req.token)
		self.assertEqual(frappe.local.response.type, "download")
		self.assertEqual(frappe.local.response.filecontent, b"guide text")

	def test_bad_and_expired_tokens(self):
		with self.assertRaises(frappe.PageDoesNotExistError):
			assets.download("x" * 32)
		req = frappe.get_doc("Marketing Asset Request", ask(self.asset)["requests"][0]["request"])
		frappe.db.set_value("Marketing Asset Request", req.name, "creation", add_days(now_datetime(), -31))
		with self.assertRaises(frappe.PermissionError):
			assets.download(req.token)
