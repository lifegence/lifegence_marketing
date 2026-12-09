# Copyright (c) 2026, Lifegence Corporation
# License: Apache-2.0. See license.txt

"""Assets offered in return for contact details (white papers, guides, seminar material).

- get_public_assets (guest): the published assets for a website's list. No file or download URL.
- request_assets (POST, Marketing Intake / Marketing Manager / System Manager): one Marketing Asset Request per
  asset, a lead (Frappe CRM CRM Lead with the lead source of the settings, else ERPNext Lead; an existing lead with the same email gets a note instead),
  and personal download URLs that the caller sends to the person. UTM values given by the website are written on the
  lead and its Marketing Attribution as if the visitor had brought them here.
- download (guest): a personal download URL. Counts the download on the request and the asset, then sends the file
  (private files too) or redirects to the external URL.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cint, get_url, now_datetime

from lifegence_marketing.attribution import UTM

FIELDS = ("full_name", "company", "email", "phone", "department", "job_title")


def asset_settings():
	s = frappe.get_cached_doc("Marketing Settings")
	return frappe._dict(
		lead_source=(s.get("asset_lead_source") or "Asset Download").strip(),
		link_days=cint(s.get("asset_link_days")) or 30,
	)


def cover_url(path):
	if not path:
		return None
	return path if path.startswith("http") else get_url(path)


# Reviewed: returns only published assets' titles and descriptions, never a file or download URL
@frappe.whitelist(allow_guest=True, methods=["GET"])  # nosemgrep
def get_public_assets():
	rows = frappe.get_all(
		"Marketing Asset",
		filters={"published": 1},
		fields=[
			"name",
			"title",
			"slug",
			"category",
			"description",
			"cover_image",
			"pages_label",
			"external_url",
			"modified",
		],
		order_by="sort_order asc, modified desc",
		ignore_permissions=True,
	)
	return [
		{
			"id": r.name,
			"title": r.title,
			"slug": r.slug,
			"category": r.category,
			"description": r.description,
			"cover_image": cover_url(r.cover_image),
			"length": r.pages_label,
			"kind": "link" if r.external_url else "file",
			"updated": str(r.modified),
		}
		for r in rows
	]


def check_caller():
	if not (
		frappe.has_permission("Marketing Asset Request", "create")
		and set(frappe.get_roles()) & {"Marketing Intake", "Marketing Manager", "System Manager"}
	):
		raise frappe.PermissionError(_("Not allowed to record asset requests"))


@frappe.whitelist(methods=["POST"])
def request_assets(
	assets: list | str,
	full_name: str,
	email: str,
	company: str | None = None,
	phone: str | None = None,
	department: str | None = None,
	job_title: str | None = None,
	privacy_consent: int | str = 0,
	newsletter_opt_in: int | str = 0,
	source: str | None = None,
	landing_page: str | None = None,
	utm: dict | str | None = None,
):
	check_caller()
	assets = frappe.parse_json(assets) if isinstance(assets, str) else (assets or [])
	utm = (frappe.parse_json(utm) if isinstance(utm, str) else utm) or {}
	email = (email or "").strip()
	if not frappe.utils.validate_email_address(email):
		frappe.throw(_("A valid email address is required"))
	if not (full_name or "").strip():
		frappe.throw(_("A name is required"))
	if not cint(privacy_consent):
		frappe.throw(_("Agreement to the privacy policy is required"))
	docs = []
	for key in assets[:10]:
		name = frappe.db.get_value("Marketing Asset", {"name": key, "published": 1}) or frappe.db.get_value(
			"Marketing Asset", {"slug": key, "published": 1}
		)
		if name and name not in [d.name for d in docs]:
			docs.append(frappe.get_doc("Marketing Asset", name))
	if not docs:
		frappe.throw(_("No published asset was chosen"))

	given = {
		"full_name": full_name,
		"company": company,
		"email": email,
		"phone": phone,
		"department": department,
		"job_title": job_title,
	}
	person = {f: (given[f] or "").strip()[:140] for f in FIELDS}
	touch = {k[4:]: str(utm.get(k) or utm.get(k[4:]) or "")[:140] for k in UTM}
	touch = {k: v for k, v in touch.items() if v}
	lead_doctype, lead, new_lead = make_lead(person, docs, touch, landing_page)

	out = []
	for asset in docs:
		req = frappe.get_doc(
			{
				"doctype": "Marketing Asset Request",
				"asset": asset.name,
				"source": (source or "")[:140],
				"landing_page": (landing_page or "")[:140],
				"privacy_consent": 1,
				"newsletter_opt_in": cint(newsletter_opt_in),
				"lead_doctype": lead_doctype,
				"lead": lead,
				"new_lead": new_lead,
				**person,
				**{f"utm_{k}": v for k, v in touch.items()},
			}
		).insert(ignore_permissions=True)
		frappe.db.set_value(
			"Marketing Asset",
			asset.name,
			"request_count",
			cint(asset.request_count) + 1,
			update_modified=False,
		)
		out.append(
			{
				"asset": asset.name,
				"title": asset.title,
				"request": req.name,
				"download_url": download_url(req.token),
			}
		)
	return {"requests": out, "lead_doctype": lead_doctype, "lead": lead, "new_lead": bool(new_lead)}


def download_url(token):
	return get_url(f"/api/method/lifegence_marketing.assets.download?token={token}")


def crm_lead_source():
	name = asset_settings().lead_source
	if not frappe.db.exists("CRM Lead Source", name):
		frappe.get_doc({"doctype": "CRM Lead Source", "source_name": name}).insert(ignore_permissions=True)
	return name


def make_lead(person, assets, touch, landing_page):
	"""(doctype, name, created) of the person's lead, or (None, None, 0) when no lead app is installed."""
	installed = frappe.get_installed_apps()
	titles = "、".join(a.title for a in assets)
	if touch:
		data = {**touch, "landing": (landing_page or "")[:140], "at": int(now_datetime().timestamp())}
		frappe.flags.lm_attr = {"f": data, "l": data}
	try:
		if "crm" in installed and frappe.db.exists("DocType", "CRM Lead"):
			existing = frappe.db.get_value(
				"CRM Lead", {"email": person["email"]}, "name", order_by="creation desc"
			)
			if existing:
				note(existing, titles)
				return "CRM Lead", existing, 0
			lead = frappe.get_doc(
				{
					"doctype": "CRM Lead",
					"first_name": person["full_name"],
					"email": person["email"],
					"mobile_no": person["phone"] or None,
					"organization": person["company"] or None,
					"job_title": person["job_title"] or None,
					"source": crm_lead_source(),
				}
			).insert(ignore_permissions=True)
			note(lead.name, titles)
			return "CRM Lead", lead.name, 1
		if "erpnext" in installed:
			existing = frappe.db.get_value(
				"Lead", {"email_id": person["email"]}, "name", order_by="creation desc"
			)
			if existing:
				return "Lead", existing, 0
			lead = frappe.get_doc(
				{
					"doctype": "Lead",
					"lead_name": person["full_name"],
					"email_id": person["email"],
					"company_name": person["company"] or None,
					"job_title": person["job_title"] or None,
				}
			).insert(ignore_permissions=True)
			return "Lead", lead.name, 1
	finally:
		frappe.flags.lm_attr = None
	return None, None, 0


def note(lead, titles):
	if not frappe.db.exists("DocType", "FCRM Note"):
		return
	frappe.get_doc(
		{
			"doctype": "FCRM Note",
			"title": _("Asset request: {0}").format(titles)[:140],
			"content": _("Requested on the website: {0}").format(titles),
			"reference_doctype": "CRM Lead",
			"reference_docname": lead,
		}
	).insert(ignore_permissions=True)


# Reviewed: needs a 32-character random token from a request; counts and serves only that request's asset
@frappe.whitelist(allow_guest=True, methods=["GET"])  # nosemgrep
def download(token: str | None = None):
	token = (token or "").strip()
	req = (
		frappe.db.get_value(
			"Marketing Asset Request",
			{"token": token},
			["name", "asset", "creation", "download_count", "first_downloaded"],
			as_dict=True,
		)
		if len(token) == 32
		else None
	)
	if not req:
		raise frappe.PageDoesNotExistError
	days = asset_settings().link_days
	if now_datetime() > add_days(req.creation, days):
		frappe.throw(
			_("This download link has expired. Please request the material again."), frappe.PermissionError
		)
	asset = frappe.db.get_value(
		"Marketing Asset", req.asset, ["name", "file", "external_url", "download_count"], as_dict=True
	)
	if not asset or not (asset.file or asset.external_url):
		raise frappe.PageDoesNotExistError
	now = now_datetime()
	frappe.db.set_value(
		"Marketing Asset Request",
		req.name,
		{
			"download_count": cint(req.download_count) + 1,
			"first_downloaded": req.first_downloaded or now,
			"last_downloaded": now,
			"status": "Downloaded",
		},
		update_modified=False,
	)
	frappe.db.set_value(
		"Marketing Asset", asset.name, "download_count", cint(asset.download_count) + 1, update_modified=False
	)
	if not frappe.flags.in_test:
		# Frappe rolls back GET requests; the count must be kept
		frappe.db.commit()  # nosemgrep
	if asset.external_url and not asset.file:
		frappe.local.response["type"] = "redirect"
		frappe.local.response["location"] = asset.external_url
		return
	file = frappe.get_doc("File", {"file_url": asset.file})
	frappe.local.response.filename = file.file_name
	frappe.local.response.filecontent = file.get_content(encodings=[])  # bytes, not decoded text
	frappe.local.response.type = "download"
