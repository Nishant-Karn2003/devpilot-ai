import base64
import smtplib
from email.message import EmailMessage

from app.config import get_settings


class EmailDeliveryError(RuntimeError):
    pass


def send_email(to: str, subject: str, html: str) -> None:
    settings = get_settings()
    if settings.email_provider == "mailjet":
        if not settings.mailjet_api_key or not settings.mailjet_secret_key:
            raise EmailDeliveryError("Mailjet email provider is not configured")
        import httpx

        from_name = settings.sender_name
        sender_email = settings.email_from
        if "<" in sender_email and ">" in sender_email:
            sender_email = sender_email.rsplit("<", 1)[1].rstrip(">")
        credentials = base64.b64encode(
            f"{settings.mailjet_api_key}:{settings.mailjet_secret_key}".encode("ascii")
        ).decode("ascii")
        response = httpx.post(
            "https://api.mailjet.com/v3.1/send",
            headers={"Authorization": f"Basic {credentials}", "Content-Type": "application/json"},
            json={
                "Messages": [{
                    "From": {"Email": sender_email, "Name": from_name},
                    "To": [{"Email": to}],
                    "Subject": subject,
                    "HTMLPart": html,
                }]
            },
            timeout=10,
        )
        if response.status_code >= 300:
            try:
                details = response.json()
                message = details.get("ErrorMessage") or details.get("error") or str(details)
            except Exception:
                message = response.text[:300]
            raise EmailDeliveryError(
                f"Mailjet rejected the email delivery request (HTTP {response.status_code}: {message})"
            )
        return
    if settings.email_provider == "resend":
        if not settings.resend_api_key:
            raise EmailDeliveryError("Email provider is not configured")
        import httpx

        response = httpx.post(
            "https://api.resend.com/emails",
            headers={"Authorization": f"Bearer {settings.resend_api_key}", "Content-Type": "application/json"},
            json={"from": settings.email_from, "to": [to], "subject": subject, "html": html},
            timeout=10,
        )
        if response.status_code >= 300:
            raise EmailDeliveryError("Resend rejected the email delivery request")
        return

    if settings.email_provider == "smtp":
        if not settings.smtp_host or not settings.smtp_user or not settings.smtp_password:
            raise EmailDeliveryError("SMTP email provider is not configured")
        message = EmailMessage()
        message["From"] = settings.email_from
        message["To"] = to
        message["Subject"] = subject
        message.set_content("DevPilot AI sent this message in HTML format.")
        message.add_alternative(html, subtype="html")
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as server:
            server.starttls()
            server.login(settings.smtp_user, settings.smtp_password)
            server.send_message(message)
        return

    raise EmailDeliveryError("Unsupported email provider")


def otp_email_template(name: str, otp: str, purpose: str) -> str:
    safe_name = name or "Developer"
    return (
        "<div style=\"font-family:Arial,sans-serif;max-width:560px;margin:auto\">"
        "<h2>DevPilot AI verification</h2>"
        f"<p>Hello {safe_name}, use this code to {purpose}:</p>"
        f"<div style=\"font-size:28px;font-weight:bold;letter-spacing:8px;margin:24px 0\">{otp}</div>"
        "<p>This code expires in five minutes and can only be used once.</p>"
        "</div>"
    )
