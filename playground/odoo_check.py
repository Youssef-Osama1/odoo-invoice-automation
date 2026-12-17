from app.clients.odoo import build_odoo_client

odoo = build_odoo_client()
partners = odoo.search_read("res.partner", [], ["name", "vat"], limit=5)
