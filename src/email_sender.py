"""Email sending module for distributing meeting notes"""

import smtplib
import logging
from pathlib import Path
from email.mime.multipart import MIMEMultipart
from email.mime.base import MIMEBase
from email.mime.text import MIMEText
from email.utils import formatdate
from email import encoders
from src.config import Config

logger = logging.getLogger(__name__)


class EmailSender:
    """Handle sending meeting notes via email"""
    
    def __init__(self, sender_email=None, sender_password=None, smtp_server=None, smtp_port=None):
        """
        Initialize email sender with credentials
        
        Args:
            sender_email (str): Email address to send from
            sender_password (str): Email password or app password
            smtp_server (str): SMTP server address
            smtp_port (int): SMTP server port
        """
        self.sender_email = sender_email or Config.EMAIL_SENDER
        self.sender_password = sender_password or Config.EMAIL_PASSWORD
        self.smtp_server = smtp_server or Config.EMAIL_SMTP_SERVER
        self.smtp_port = smtp_port or Config.EMAIL_SMTP_PORT
    
    def send_email(self, recipient_emails, subject, body, attachments=None):
        """
        Send email with optional attachments
        
        Args:
            recipient_emails (list or str): Email address(es) to send to
            subject (str): Email subject
            body (str): Email body text
            attachments (list): List of file paths to attach
            
        Returns:
            bool: True if email sent successfully, False otherwise
        """
        if isinstance(recipient_emails, str):
            recipient_emails = [recipient_emails]
        
        try:
            # Create message
            message = MIMEMultipart()
            message['From'] = self.sender_email
            message['To'] = ", ".join(recipient_emails)
            message['Date'] = formatdate(localtime=True)
            message['Subject'] = subject
            
            # Add body
            message.attach(MIMEText(body, 'plain'))
            
            # Add attachments
            if attachments:
                for attachment_path in attachments:
                    if Path(attachment_path).exists():
                        self._attach_file(message, attachment_path)
                    else:
                        logger.warning(f"Attachment not found: {attachment_path}")
            
            # Send email
            logger.info(f"Connecting to {self.smtp_server}:{self.smtp_port}")
            with smtplib.SMTP(self.smtp_server, self.smtp_port) as server:
                server.starttls()
                server.login(self.sender_email, self.sender_password)
                server.send_message(message)
            
            logger.info(f"Email sent successfully to {', '.join(recipient_emails)}")
            return True
        
        except smtplib.SMTPAuthenticationError:
            logger.error("SMTP Authentication failed. Check email credentials.")
            return False
        except smtplib.SMTPException as e:
            logger.error(f"SMTP error occurred: {e}")
            return False
        except Exception as e:
            logger.error(f"Failed to send email: {e}")
            return False
    
    def send_meeting_notes(self, recipient_emails, meeting_title, notes_file_path=None, message_body=None):
        """
        Send meeting notes via email with optional attachment
        Args:
            recipient_emails (list): List of recipient email addresses
            meeting_title (str): Meeting title for subject
            notes_file_path (str or None): Path to notes file to attach (optional)
            message_body (str): Optional message body
        Returns:
            bool: True if sent successfully, False otherwise
        """
        import smtplib
        from email.message import EmailMessage
        from email.utils import make_msgid
        from email.mime.base import MIMEBase
        from email import encoders
        from email.mime.multipart import MIMEMultipart
        from email.mime.text import MIMEText
        from email.mime.application import MIMEApplication

        sender = Config.EMAIL_SENDER
        password = Config.EMAIL_PASSWORD
        smtp_server = Config.EMAIL_SMTP_SERVER
        smtp_port = Config.EMAIL_SMTP_PORT

        if isinstance(recipient_emails, str):
            recipient_emails = [recipient_emails]

        msg = MIMEMultipart()
        msg['From'] = sender
        msg['To'] = ', '.join(recipient_emails)
        msg['Subject'] = f"Meeting Notes: {meeting_title}"

        # Attach message body
        body = message_body or "Please find attached the meeting notes."
        msg.attach(MIMEText(body, 'plain'))

        # Attach file if provided and not None
        if notes_file_path:
            try:
                with open(notes_file_path, 'rb') as f:
                    part = MIMEApplication(f.read(), Name=Path(notes_file_path).name)
                part['Content-Disposition'] = f'attachment; filename="{Path(notes_file_path).name}"'
                msg.attach(part)
            except Exception as e:
                logger.error(f"Failed to attach file: {e}")
                return False

        try:
            with smtplib.SMTP(smtp_server, smtp_port) as server:
                server.starttls()
                server.login(sender, password)
                server.send_message(msg)
            logger.info(f"Email sent to {recipient_emails}")
            return True
        except Exception as e:
            logger.error(f"Failed to send email: {e}")
            return False
