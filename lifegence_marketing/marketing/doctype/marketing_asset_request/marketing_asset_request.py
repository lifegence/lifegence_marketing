# Copyright (c) 2026, Lifegence Corporation
# License: Apache-2.0. See license.txt

"""A person who asked for an asset, with a personal download link."""

import frappe
from frappe.model.document import Document


class MarketingAssetRequest(Document):
	def before_insert(self):
		self.token = frappe.generate_hash(length=32)
		self.status = "Requested"
		self.download_count = 0
