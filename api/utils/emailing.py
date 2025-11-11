import logging
import os
from django.conf import settings

log = logging.getLogger(__name__)

def send_html_email(subject, to_email, html, text=None, from_email=None):
    """
    Send email using Mailjet API (more reliable than SMTP on cloud platforms)
    Falls back to SMTP if Mailjet credentials are not configured
    """
    from_email = from_email or getattr(settings, "DEFAULT_FROM_EMAIL", None)
    
    # Try Mailjet API first
    mailjet_key = os.environ.get('MAILJET_API_KEY')
    mailjet_secret = os.environ.get('MAILJET_API_SECRET')
    
    if mailjet_key and mailjet_secret:
        try:
            from mailjet_rest import Client
            
            mailjet = Client(auth=(mailjet_key, mailjet_secret), version='v3.1')
            
            data = {
                'Messages': [
                    {
                        "From": {
                            "Email": from_email,
                            "Name": os.environ.get('EMAIL_FROM_NAME', 'Your App')
                        },
                        "To": [{"Email": to_email}],
                        "Subject": subject,
                        "TextPart": text or "",
                        "HTMLPart": html or ""
                    }
                ]
            }
            
            result = mailjet.send.create(data=data)
            
            if result.status_code == 200:
                log.info(f"Email sent successfully to {to_email} via Mailjet API")
                return True
            else:
                log.error(f"Mailjet API error: {result.status_code} - {result.json()}")
                return False
                
        except ImportError:
            log.warning("mailjet_rest not installed, falling back to SMTP")
            # Fall through to SMTP method below
        except Exception as e:
            log.exception(f"Mailjet API send failed: {e}")
            return False
    
    # Fallback to SMTP (for local development or if Mailjet not configured)
    try:
        from django.core.mail import EmailMultiAlternatives
        from smtplib import SMTPRecipientsRefused, SMTPSenderRefused, SMTPDataError, SMTPException
        
        msg = EmailMultiAlternatives(
            subject=subject,
            body=text or "",
            from_email=from_email,
            to=[to_email],
        )
        if html:
            msg.attach_alternative(html, "text/html")
        
        msg.send(fail_silently=False)
        log.info(f"Email sent successfully to {to_email} via SMTP")
        return True
        
    except (TimeoutError, SMTPRecipientsRefused, SMTPSenderRefused, 
            SMTPDataError, SMTPException, OSError) as e:
        log.exception(f"SMTP send failed: {e}")
        return False