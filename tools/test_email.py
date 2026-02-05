from src.email_sender import EmailSender
from src.config import Config

if not Config.EMAIL_SENDER or not Config.EMAIL_PASSWORD:
    print("EMAIL_SENDER or EMAIL_PASSWORD not set in .env")
    exit(1)

sender = EmailSender()
ok = sender.send_meeting_notes(
    recipient_emails=[Config.EMAIL_SENDER],  # send to yourself
    meeting_title="Test Email",
    notes_file_path=None,  # No attachment
    message_body="This is a test email from your meeting notes app."
)
if ok:
    print("Email sent successfully!")
else:
    print("Failed to send email.")
