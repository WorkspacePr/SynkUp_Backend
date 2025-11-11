import logging
import os
from django.conf import settings

log = logging.getLogger(__name__)

def send_html_email(subject, to_email, html, text=None, from_email=None):
    """
    Send email using Mailjet API (recommended) with SMTP fallback
    """
    from_email = from_email or getattr(settings, "DEFAULT_FROM_EMAIL", None)
    
    if not from_email:
        log.error("DEFAULT_FROM_EMAIL is not configured")
        return False
    
    # Check for Mailjet API credentials
    mailjet_key = os.environ.get('MAILJET_API_KEY')
    mailjet_secret = os.environ.get('MAILJET_API_SECRET')
    
    log.info(f"🔍 Mailjet API Key present: {bool(mailjet_key)}")
    log.info(f"🔍 Mailjet API Secret present: {bool(mailjet_secret)}")
    
    if mailjet_key and mailjet_secret:
        try:
            log.info("📧 Attempting to send via Mailjet API...")
            from mailjet_rest import Client
            
            mailjet = Client(auth=(mailjet_key, mailjet_secret), version='v3.1')
            
            # Prepare email data
            data = {
                'Messages': [
                    {
                        "From": {
                            "Email": from_email,
                            "Name": os.environ.get('EMAIL_FROM_NAME', 'Your App')
                        },
                        "To": [
                            {
                                "Email": to_email
                            }
                        ],
                        "Subject": subject,
                        "TextPart": text or "Please view this email in HTML",
                        "HTMLPart": html
                    }
                ]
            }
            
            # Send via Mailjet API
            result = mailjet.send.create(data=data)
            
            if result.status_code == 200:
                log.info(f"✅ Email sent successfully to {to_email} via Mailjet API")
                return True
            else:
                error_info = result.json() if hasattr(result, 'json') else str(result)
                log.error(f"❌ Mailjet API error {result.status_code}: {error_info}")
                return False
                
        except ImportError as e:
            log.error(f"⚠️ mailjet_rest not installed: {e}. Install with: pip install mailjet-rest")
            # Will fall through to SMTP method below
            pass
        except Exception as e:
            log.exception(f"❌ Mailjet API failed: {e}")
            return False
    else:
        log.warning("⚠️ Mailjet API credentials not found in environment variables")
    
    # Fallback to SMTP (requires verified sender in Mailjet)
    log.info("📧 Falling back to SMTP...")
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
        log.info(f"✅ Email sent successfully to {to_email} via SMTP")
        return True
        
    except SMTPRecipientsRefused as e:
        log.error(f"❌ SMTP Relay denied - Sender email '{from_email}' is not verified in Mailjet")
        log.error(f"   Go to https://app.mailjet.com/account/sender to verify '{from_email}'")
        return False
    except (TimeoutError, SMTPSenderRefused, SMTPDataError, SMTPException, OSError) as e:
        log.exception(f"❌ SMTP send failed: {e}")
        return False