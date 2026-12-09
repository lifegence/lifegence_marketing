# Copyright (c) 2026, Lifegence Corporation
# License: Apache-2.0. See license.txt

import frappe
from frappe.tests import IntegrationTestCase

IGNORE_TEST_RECORD_DEPENDENCIES = ["Marketing Campaign", "User"]


def make_asset(**kw):
	return frappe.get_doc(
		{
			"doctype": "Marketing Asset",
			"title": "Getting Started Guide",
			"published": 1,
			"external_url": "https://example.com/guide",
			**kw,
		}
	).insert()


class TestMarketingAsset(IntegrationTestCase):
	def tearDown(self):
		frappe.db.rollback()

	def test_slug_from_title(self):
		self.assertEqual(make_asset(title="Cloud  Overview 2026").slug, "cloud-overview-2026")

	def test_publish_needs_file_or_url(self):
		with self.assertRaises(frappe.ValidationError):
			make_asset(external_url=None)
		self.assertFalse(make_asset(external_url=None, published=0).published)

	def test_slug_is_unique(self):
		self.assertEqual(make_asset(title="Same").slug, "same")
		self.assertEqual(make_asset(title="Same").slug, "same-2")

	def test_external_url_must_be_http(self):
		with self.assertRaises(frappe.ValidationError):
			make_asset(external_url="javascript:alert(1)")
