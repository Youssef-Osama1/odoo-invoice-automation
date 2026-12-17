from fastapi import FastAPI

from app.api.routes import router
from app.core.logging import setup_logging


def create_app() -> FastAPI:
    setup_logging()
    app = FastAPI(title="Odoo Invoice Automation")
    app.include_router(router, prefix="/api")
    return app


app = create_app()
