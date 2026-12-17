import logging
from collections.abc import Iterator
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import CurrentUser, DbSession, Manager
from app.clients.odoo import OdooClient, OdooError, build_odoo_client
from app.schemas.invoice import GlAccountRead
from app.services.gl_accounts import list_gl_accounts
from app.services.odoo_sync import sync_all

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/odoo", tags=["odoo"])


def get_odoo() -> Iterator[OdooClient]:
    odoo = build_odoo_client()
    try:
        yield odoo
    finally:
        odoo.close()


Odoo = Annotated[OdooClient, Depends(get_odoo)]


@router.post("/sync")
def sync(session: DbSession, odoo: Odoo, user: Manager) -> dict[str, int]:
    try:
        counts = sync_all(odoo, session)
    except httpx.HTTPError as error:
        session.rollback()
        logger.error("Odoo sync by user %s could not reach Odoo: %s", user.id, error)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Could not reach Odoo") from error
    except OdooError as error:
        session.rollback()
        logger.error("Odoo sync by user %s failed: %s", user.id, error)
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Odoo rejected the sync") from error
    session.commit()
    logger.info("Odoo sync by user %s done: %s", user.id, counts)
    return counts


@router.get("/gl-accounts")
def get_gl_accounts(session: DbSession, user: CurrentUser) -> list[GlAccountRead]:
    return [GlAccountRead.model_validate(account) for account in list_gl_accounts(session)]
