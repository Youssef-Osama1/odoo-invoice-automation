from collections.abc import Callable
from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.services.storage import FileStorage
from app.worker.enqueue import enqueue_invoice


def get_storage(settings: Annotated[Settings, Depends(get_settings)]) -> FileStorage:
    return FileStorage(settings.storage_dir)


def get_enqueue() -> Callable[[int], bool]:
    return enqueue_invoice


DbSession = Annotated[Session, Depends(get_db)]
AppSettings = Annotated[Settings, Depends(get_settings)]
Storage = Annotated[FileStorage, Depends(get_storage)]
Enqueue = Annotated[Callable[[int], bool], Depends(get_enqueue)]
