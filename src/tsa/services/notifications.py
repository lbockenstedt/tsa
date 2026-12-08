from __future__ import annotations
import smtplib
from email.message import EmailMessage
import logging
from tsa.config import get_settings

settings = get_settings()

logger = logging.getLogger(__name__)

def send_mail(to: str, subject: str, text: str) -> None:
    if not settings.smtp_host:
        logger.info(f"[email:dev] to={to} subject=\"{subject}\"")
        return

    try:
        if settings.smtp_port == 465:
            server = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port)
        else:
            server = smtplib.SMTP(settings.smtp_host, settings.smtp_port)
            server.starttls()

        if settings.smtp_user:
            server.login(settings.smtp_user, settings.smtp_pass)

        msg = EmailMessage()
        msg.set_content(text)
        msg['Subject'] = subject
        msg['From'] = settings.smtp_from
        msg['To'] = to

        server.send_message(msg)
        server.quit()
    except Exception as e:
        logger.error(f"Failed to send email to {to}: {e}")

def send_signup_confirmation(email: str, name: str, event_name: str, role: str) -> None:
    subject = f"Welcome to {event_name}!"
    text = f"Hello {name},\n\nYou have successfully signed up as a {role} for {event_name}.\n\nBest regards,\nThe TSA Team"
    send_mail(email, subject, text)

def send_assignment_notification(email: str, name: str, event_name: str, details: str) -> None:
    subject = f"Assignment for {event_name}"
    text = f"Hello {name},\n\nYou have been assigned to {event_name} with the following details:\n{details}\n\nBest regards,\nThe TSA Team"
    send_mail(email, subject, text)

def send_judge_approval_request(admin_emails: list[str], applicant_name: str, applicant_email: str, event_name: str | None = None) -> None:
    unique_emails = set(filter(None, admin_emails))
    subject = f"Judge Approval Request for {applicant_name}"
    text = f"Dear Admin,\n\nAn applicant named {applicant_name} ({applicant_email}) has requested to become a judge. Please review their application.\n\nEvent: {event_name if event_name else 'N/A'}\n\nBest regards,\nThe TSA Team"

    for email in unique_emails:
        send_mail(email, subject, text)

def send_judge_authorization_decision(email: str, name: str, approved: bool, event_name: str | None = None) -> None:
    subject = f"Judge Authorization Decision"
    text = f"Hello {name},\n\nYour request to become a judge for {event_name if event_name else 'the event'} has been {'approved' if approved else 'denied'}.\n\nBest regards,\nThe TSA Team"
    send_mail(email, subject, text)
