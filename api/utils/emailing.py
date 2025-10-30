from django.core.mail import EmailMultiAlternatives
from django.conf import settings


def send_html_email(subject: str, to_email: str, html: str, text: str | None = None):
    if text is None:
        text = "Please view this message in an HTML-capable email client."
    msg = EmailMultiAlternatives(
        subject=subject,
        body=text,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[to_email],
    )
    msg.attach_alternative(html, "text/html")
    msg.send(fail_silently=False)
