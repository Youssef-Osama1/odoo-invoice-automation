from app.clients.gmail import GmailClient
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.services.storage import FileStorage
from app.worker.poller import poll_once

settings = get_settings()
gmail = GmailClient.from_settings(settings)
gmail.ensure_processed_label()
storage = FileStorage(settings.storage_dir)

with SessionLocal() as session:
    new_ids = poll_once(gmail, session, storage, settings.max_invoice_bytes)
print(new_ids)
