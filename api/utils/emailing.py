from django.core.mail import EmailMultiAlternatives
from smtplib import SMTPRecipientsRefused, SMTPSenderRefused, SMTPDataError, SMTPException
import logging

log = logging.getLogger(__name__)

def send_html_email(subject, to_email, html, text=None, from_email=None):
    from django.conf import settings
    from_email = from_email or getattr(settings, "DEFAULT_FROM_EMAIL", None)

    msg = EmailMultiAlternatives(
        subject=subject,
        body=text or "",
        from_email=from_email,
        to=[to_email],
    )
    if html:
        msg.attach_alternative(html, "text/html")

    try:
        msg.send(fail_silently=False)
        return True
    except (SMTPRecipientsRefused, SMTPSenderRefused, SMTPDataError, SMTPException) as e:
        log.exception("Email send failed: %s", e)
        return False
