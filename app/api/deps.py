from collections.abc import Callable
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.security import read_access_token
from app.models import User
from app.models.enums import UserRole
from app.services.storage import FileStorage
from app.worker.enqueue import enqueue_invoice, enqueue_posting

bearer = HTTPBearer(auto_error=False)


def get_storage(settings: Annotated[Settings, Depends(get_settings)]) -> FileStorage:
    return FileStorage(settings.storage_dir)


def get_enqueue() -> Callable[[int], bool]:
    return enqueue_invoice


def get_enqueue_posting() -> Callable[[int], bool]:
    return enqueue_posting


DbSession = Annotated[Session, Depends(get_db)]
AppSettings = Annotated[Settings, Depends(get_settings)]
Storage = Annotated[FileStorage, Depends(get_storage)]
Enqueue = Annotated[Callable[[int], bool], Depends(get_enqueue)]
EnqueuePosting = Annotated[Callable[[int], bool], Depends(get_enqueue_posting)]


def unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status.HTTP_401_UNAUTHORIZED, detail, headers={"WWW-Authenticate": "Bearer"}
    )


def get_current_user(
    session: DbSession,
    settings: AppSettings,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> User:
    if credentials is None:
        raise unauthorized("Not logged in")
    user_id = read_access_token(credentials.credentials, settings.jwt_secret.get_secret_value())
    user = session.get(User, user_id) if user_id is not None else None
    if user is None or not user.is_active:
        raise unauthorized("Session is not valid, log in again")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_manager(user: CurrentUser) -> User:
    if user.role is not UserRole.MANAGER:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only a manager can do this")
    return user


Manager = Annotated[User, Depends(require_manager)]
