import base64
from dataclasses import dataclass
from email.utils import parseaddr
from typing import Any

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import Resource, build

from app.core.config import Settings

SCOPES = ["https://www.googleapis.com/auth/gmail.modify"]
TOKEN_URI = "https://oauth2.googleapis.com/token"
PROCESSED_LABEL = "invoice-processed"
NEW_MESSAGES_QUERY = f"in:inbox has:attachment filename:pdf -label:{PROCESSED_LABEL}"
PDF_MIME_TYPE = "application/pdf"
RETRIES = 3


class GmailNotConfigured(Exception):
    pass


@dataclass(frozen=True)
class PdfAttachment:
    filename: str
    attachment_id: str | None
    inline_data: bytes | None


def decode_base64url(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def iter_parts(part: dict[str, Any]):
    yield part
    for child in part.get("parts", []):
        yield from iter_parts(child)


def is_pdf(part: dict[str, Any]) -> bool:
    filename = part.get("filename", "")
    return bool(filename) and (
        part.get("mimeType") == PDF_MIME_TYPE or filename.lower().endswith(".pdf")
    )


def pdf_attachments(message: dict[str, Any]) -> list[PdfAttachment]:
    attachments = []
    for part in iter_parts(message.get("payload", {})):
        if not is_pdf(part):
            continue
        body = part.get("body", {})
        inline = body.get("data")
        attachments.append(
            PdfAttachment(
                filename=part["filename"],
                attachment_id=body.get("attachmentId"),
                inline_data=decode_base64url(inline) if inline else None,
            )
        )
    return attachments


def sender_email(message: dict[str, Any]) -> str | None:
    headers = message.get("payload", {}).get("headers", [])
    values = {header["name"].lower(): header["value"] for header in headers}
    _, address = parseaddr(values.get("from", ""))
    return address.lower() or None


class GmailClient:
    def __init__(self, service: Resource) -> None:
        self.users = service.users()
        self.processed_label_id: str | None = None

    @classmethod
    def from_settings(cls, settings: Settings) -> "GmailClient":
        if not (
            settings.google_client_id
            and settings.google_client_secret
            and settings.google_refresh_token
        ):
            raise GmailNotConfigured(
                "Set GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET and GOOGLE_REFRESH_TOKEN"
            )
        credentials = Credentials(
            token=None,
            refresh_token=settings.google_refresh_token.get_secret_value(),
            token_uri=TOKEN_URI,
            client_id=settings.google_client_id,
            client_secret=settings.google_client_secret.get_secret_value(),
            scopes=SCOPES,
        )
        return cls(build("gmail", "v1", credentials=credentials, cache_discovery=False))

    def ensure_processed_label(self) -> str:
        response = self.users.labels().list(userId="me").execute(num_retries=RETRIES)
        for label in response.get("labels", []):
            if label["name"] == PROCESSED_LABEL:
                self.processed_label_id = label["id"]
                return label["id"]
        created = (
            self.users.labels()
            .create(userId="me", body={"name": PROCESSED_LABEL})
            .execute(num_retries=RETRIES)
        )
        self.processed_label_id = created["id"]
        return created["id"]

    def list_new_message_ids(self) -> list[str]:
        message_ids: list[str] = []
        page_token = None
        while True:
            response = (
                self.users.messages()
                .list(userId="me", q=NEW_MESSAGES_QUERY, pageToken=page_token)
                .execute(num_retries=RETRIES)
            )
            message_ids.extend(message["id"] for message in response.get("messages", []))
            page_token = response.get("nextPageToken")
            if not page_token:
                return message_ids

    def get_message(self, message_id: str) -> dict[str, Any]:
        request = self.users.messages().get(userId="me", id=message_id, format="full")
        return request.execute(num_retries=RETRIES)

    def download(self, message_id: str, attachment: PdfAttachment) -> bytes:
        if attachment.inline_data is not None:
            return attachment.inline_data
        response = (
            self.users.messages()
            .attachments()
            .get(userId="me", messageId=message_id, id=attachment.attachment_id)
            .execute(num_retries=RETRIES)
        )
        return decode_base64url(response["data"])

    def mark_processed(self, message_id: str) -> None:
        if self.processed_label_id is None:
            self.ensure_processed_label()
        self.users.messages().modify(
            userId="me", id=message_id, body={"addLabelIds": [self.processed_label_id]}
        ).execute(num_retries=RETRIES)
