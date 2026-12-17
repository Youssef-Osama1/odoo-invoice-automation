import httpx

from app.core.config import get_settings

settings = get_settings()

response = httpx.post(
    f"{settings.odoo_url}/json/2/res.partner/search_read",
    headers={
        "Authorization": f"bearer {settings.odoo_api_key.get_secret_value()}",
        "X-Odoo-Database": settings.odoo_db,
    },
    json={"domain": [], "fields": ["name", "vat"], "limit": 5},
)
response.raise_for_status()
partners = response.json()
