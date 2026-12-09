# Copyright (c) 2026, Lifegence Corporation
# License: Apache-2.0. See license.txt

"""A document or video offered on the website in return for contact details."""

import re

import frappe
from frappe import _
from frappe.model.document import Document


def slugify(value):
	value = re.sub(r"[^\w\-]+", "-", (value or "").strip().lower(), flags=re.UNICODE)
	return re.sub(r"-{2,}", "-", value).strip("-")[:80]


class MarketingAsset(Document):
	def validate(self):
		base = slugify(self.slug or self.title) or self.name
		slug, n = base, 2
		while frappe.db.exists("Marketing Asset", {"slug": slug, "name": ("!=", self.name)}):
			slug, n = f"{base}-{n}", n + 1
		self.slug = slug
		if self.external_url and not re.match(r"^https?://", self.external_url):
			frappe.throw(_("The external URL must start with http:// or https://"))
		if self.published and not (self.file or self.external_url):
			frappe.throw(_("Attach a file or enter an external URL before publishing"))
