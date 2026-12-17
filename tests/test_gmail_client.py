import pytest

from app.clients.gmail import (
    NEW_MESSAGES_QUERY,
    PROCESSED_LABEL,
    RETRIES,
    GmailClient,
    GmailNotConfigured,
    PdfAttachment,
    decode_base64url,
    pdf_attachments,
    sender_email,
)
from app.core.config import get_settings
from tests.fake_gmail import FakeGmailService, encode, pdf_part, raw_message, text_part

PDF = b"%PDF-1.7\nVOID invoice\n%%EOF"


@pytest.fixture
def service() -> FakeGmailService:
    return FakeGmailService()


@pytest.fixture
def gmail(service) -> GmailClient:
    return GmailClient(service)


def test_new_messages_query_only_reads_unprocessed_pdf_emails():
    assert NEW_MESSAGES_QUERY == "in:inbox has:attachment filename:pdf -label:invoice-processed"


@pytest.mark.parametrize("data", [b"", b"a", b"ab", b"abc", PDF])
def test_decode_base64url_handles_missing_padding(data):
    assert decode_base64url(encode(data)) == data


def test_pdf_attachments_finds_pdf_parts():
    message = raw_message("m1", [text_part(), pdf_part("VOID-1001.pdf", "att-1")])

    assert pdf_attachments(message) == [
        PdfAttachment(filename="VOID-1001.pdf", attachment_id="att-1", inline_data=None)
    ]


def test_pdf_attachments_accepts_a_pdf_name_with_a_generic_mime_type():
    message = raw_message(
        "m1", [pdf_part("SCAN.PDF", "att-1", mime_type="application/octet-stream")]
    )

    assert [attachment.filename for attachment in pdf_attachments(message)] == ["SCAN.PDF"]


def test_pdf_attachments_ignores_other_files():
    message = raw_message(
        "m1",
        [text_part(), pdf_part("photo.jpg", "att-1", mime_type="image/jpeg")],
    )

    assert pdf_attachments(message) == []


def test_pdf_attachments_ignores_parts_without_a_filename():
    message = raw_message(
        "m1", [{"mimeType": "application/pdf", "filename": "", "body": {"attachmentId": "a"}}]
    )

    assert pdf_attachments(message) == []


def test_pdf_attachments_finds_nested_parts_in_order():
    nested = {
        "mimeType": "multipart/mixed",
        "filename": "",
        "body": {},
        "parts": [pdf_part("first.pdf", "att-1"), pdf_part("second.pdf", "att-2")],
    }
    message = raw_message("m1", [text_part(), nested])

    assert [a.attachment_id for a in pdf_attachments(message)] == ["att-1", "att-2"]


def test_pdf_attachments_reads_small_inline_files():
    part = {"mimeType": "application/pdf", "filename": "tiny.pdf", "body": {"data": encode(PDF)}}

    assert pdf_attachments(raw_message("m1", [part])) == [
        PdfAttachment(filename="tiny.pdf", attachment_id=None, inline_data=PDF)
    ]


def test_message_with_no_parts_has_no_attachments():
    assert pdf_attachments({"id": "m1", "payload": {"mimeType": "text/plain"}}) == []


@pytest.mark.parametrize(
    ("sender", "expected"),
    [
        ("VOID Billing <Billing@Void.Example>", "billing@void.example"),
        ("billing@void.example", "billing@void.example"),
        ("", None),
    ],
)
def test_sender_email(sender, expected):
    assert sender_email(raw_message("m1", [], sender=sender)) == expected


def test_sender_email_without_from_header():
    assert sender_email({"payload": {"headers": []}}) is None


def test_ensure_processed_label_creates_it_once(gmail, service):
    label_id = gmail.ensure_processed_label()

    assert gmail.processed_label_id == label_id
    assert service.calls_to("labels.create") == [
        {"userId": "me", "body": {"name": PROCESSED_LABEL}}
    ]

    GmailClient(service).ensure_processed_label()
    assert len(service.calls_to("labels.create")) == 1


def test_ensure_processed_label_reuses_an_existing_label(gmail, service):
    service.labels.append({"id": "Label_9", "name": PROCESSED_LABEL})

    assert gmail.ensure_processed_label() == "Label_9"
    assert service.calls_to("labels.create") == []


def test_list_new_message_ids_follows_pages(gmail, service):
    service.pages = {
        None: {"messages": [{"id": "m1"}, {"id": "m2"}], "nextPageToken": "p2"},
        "p2": {"messages": [{"id": "m3"}]},
    }

    assert gmail.list_new_message_ids() == ["m1", "m2", "m3"]
    assert [call["q"] for call in service.calls_to("messages.list")] == [NEW_MESSAGES_QUERY] * 2


def test_list_new_message_ids_on_empty_inbox(gmail):
    assert gmail.list_new_message_ids() == []


def test_get_message_asks_for_the_full_format(gmail, service):
    service.put_in_inbox(raw_message("m1", []))

    assert gmail.get_message("m1")["id"] == "m1"
    assert service.calls_to("messages.get") == [{"userId": "me", "id": "m1", "format": "full"}]


def test_download_fetches_the_attachment(gmail, service):
    service.attachments["att-1"] = PDF
    attachment = PdfAttachment(filename="a.pdf", attachment_id="att-1", inline_data=None)

    assert gmail.download("m1", attachment) == PDF
    assert service.calls_to("attachments.get") == [
        {"userId": "me", "messageId": "m1", "id": "att-1"}
    ]


def test_download_uses_inline_data_without_a_call(gmail, service):
    attachment = PdfAttachment(filename="a.pdf", attachment_id=None, inline_data=PDF)

    assert gmail.download("m1", attachment) == PDF
    assert service.calls_to("attachments.get") == []


def test_mark_processed_adds_the_label(gmail, service):
    gmail.mark_processed("m1")

    label_id = gmail.processed_label_id
    assert label_id is not None
    assert service.labeled == {"m1": [label_id]}


def test_requests_are_retried(gmail, service):
    gmail.list_new_message_ids()

    assert service.requests[0].num_retries == RETRIES


def test_from_settings_needs_google_credentials():
    settings = get_settings().model_copy(
        update={
            "google_client_id": None,
            "google_client_secret": None,
            "google_refresh_token": None,
        }
    )

    with pytest.raises(GmailNotConfigured, match="GOOGLE_REFRESH_TOKEN"):
        GmailClient.from_settings(settings)
