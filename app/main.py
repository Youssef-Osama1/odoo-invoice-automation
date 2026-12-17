from fastapi import FastAPI

from app.api import auth, invoices, odoo, vendors
from app.api.routes import router
from app.core.logging import setup_logging


def create_app() -> FastAPI:
    setup_logging()
    app = FastAPI(title="Odoo Invoice Automation")
    app.include_router(router, prefix="/api")
    app.include_router(auth.router, prefix="/api")
    app.include_router(invoices.router, prefix="/api")
    app.include_router(odoo.router, prefix="/api")
    app.include_router(vendors.router, prefix="/api")
    return app


app = create_app()
