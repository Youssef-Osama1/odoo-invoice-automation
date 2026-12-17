from app.clients.gmail import GmailClient, pdf_attachments, sender_email
from app.core.config import get_settings

gmail = GmailClient.from_settings(get_settings())
print(gmail.ensure_processed_label())

message_ids = gmail.list_new_message_ids()
print(len(message_ids), message_ids)

if message_ids:
    message = gmail.get_message(message_ids[0])
    print(sender_email(message), message["snippet"])
    print(pdf_attachments(message))
