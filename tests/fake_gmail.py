import base64
from typing import Any


def encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def pdf_part(filename: str, attachment_id: str, mime_type: str = "application/pdf") -> dict:
    return {
        "mimeType": mime_type,
        "filename": filename,
        "body": {"attachmentId": attachment_id, "size": 100},
    }


def text_part(text: str = "Please find the invoice attached.") -> dict:
    return {"mimeType": "text/plain", "filename": "", "body": {"data": encode(text.encode())}}


def raw_message(message_id: str, parts: list[dict], sender: str = "billing@void.example") -> dict:
    return {
        "id": message_id,
        "threadId": f"thread-{message_id}",
        "snippet": "Invoice attached",
        "payload": {
            "mimeType": "multipart/mixed",
            "headers": [
                {"name": "From", "value": sender},
                {"name": "Subject", "value": f"Invoice {message_id}"},
            ],
            "parts": parts,
        },
    }


class FakeRequest:
    def __init__(self, result: Any = None, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.num_retries: int | None = None

    def execute(self, num_retries: int = 0) -> Any:
        self.num_retries = num_retries
        if self.error is not None:
            raise self.error
        return self.result


class FakeLabels:
    def __init__(self, service: "FakeGmailService") -> None:
        self.service = service

    def list(self, userId: str) -> FakeRequest:
        self.service.calls.append(("labels.list", {"userId": userId}))
        return FakeRequest({"labels": list(self.service.labels)})

    def create(self, userId: str, body: dict[str, Any]) -> FakeRequest:
        self.service.calls.append(("labels.create", {"userId": userId, "body": body}))
        label = {"id": f"Label_{len(self.service.labels) + 1}", "name": body["name"]}
        self.service.labels.append(label)
        return FakeRequest(label)


class FakeAttachments:
    def __init__(self, service: "FakeGmailService") -> None:
        self.service = service

    def get(self, userId: str, messageId: str, id: str) -> FakeRequest:
        self.service.calls.append(
            ("attachments.get", {"userId": userId, "messageId": messageId, "id": id})
        )
        return FakeRequest({"data": encode(self.service.attachments[id]), "size": 100})


class FakeMessages:
    def __init__(self, service: "FakeGmailService") -> None:
        self.service = service

    def list(self, userId: str, q: str, pageToken: str | None = None) -> FakeRequest:
        self.service.calls.append(
            ("messages.list", {"userId": userId, "q": q, "pageToken": pageToken})
        )
        request = FakeRequest(self.service.pages[pageToken])
        self.service.requests.append(request)
        return request

    def get(self, userId: str, id: str, format: str) -> FakeRequest:
        self.service.calls.append(("messages.get", {"userId": userId, "id": id, "format": format}))
        if id in self.service.broken_messages:
            return FakeRequest(error=RuntimeError(f"Gmail failed on {id}"))
        return FakeRequest(self.service.messages[id])

    def modify(self, userId: str, id: str, body: dict[str, Any]) -> FakeRequest:
        self.service.calls.append(("messages.modify", {"userId": userId, "id": id, "body": body}))
        self.service.labeled.setdefault(id, []).extend(body.get("addLabelIds", []))
        return FakeRequest({"id": id})

    def attachments(self) -> FakeAttachments:
        return FakeAttachments(self.service)


class FakeUsers:
    def __init__(self, service: "FakeGmailService") -> None:
        self.service = service

    def labels(self) -> FakeLabels:
        return FakeLabels(self.service)

    def messages(self) -> FakeMessages:
        return FakeMessages(self.service)


class FakeGmailService:
    def __init__(self) -> None:
        self.labels: list[dict[str, str]] = [
            {"id": "INBOX", "name": "INBOX"},
            {"id": "SENT", "name": "SENT"},
        ]
        self.pages: dict[str | None, dict[str, Any]] = {None: {}}
        self.messages: dict[str, dict[str, Any]] = {}
        self.attachments: dict[str, bytes] = {}
        self.broken_messages: set[str] = set()
        self.labeled: dict[str, list[str]] = {}
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.requests: list[FakeRequest] = []

    def users(self) -> FakeUsers:
        return FakeUsers(self)

    def calls_to(self, name: str) -> list[dict[str, Any]]:
        return [kwargs for call, kwargs in self.calls if call == name]

    def put_in_inbox(self, *messages: dict) -> None:
        self.pages = {None: {"messages": [{"id": message["id"]} for message in messages]}}
        self.messages.update({message["id"]: message for message in messages})
