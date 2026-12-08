import hmac
import logging
import secrets
import string
import threading

from django.conf import settings
from django.core.cache import cache
from django.core.mail import send_mail
from django.db.models import F
from django.utils import timezone

logger = logging.getLogger(__name__)


def generate_otp(length=6):
    """Cryptographically secure numeric OTP."""
    return ''.join(secrets.choice(string.digits) for _ in range(length))


def _send(subject, message, recipient):
    try:
        send_mail(subject, message, settings.DEFAULT_FROM_EMAIL, [recipient])
    except Exception:                       # never lose a delivery failure silently
        logger.exception('Failed to send OTP email to %s', recipient)


def send_otp_email(user, otp_code, purpose):
    """Send the OTP by e-mail (background thread unless OTP_EMAIL_ASYNC is False)."""
    subject = {
        'signup': 'SmartChat — Verify your account',
        'login':  'SmartChat — Your login OTP',
    }.get(purpose, 'SmartChat — OTP')
    minutes = getattr(settings, 'OTP_EXPIRY_SECONDS', 300) // 60
    message = (
        f'Hi {user.full_name},\n\n'
        f'Your SmartChat OTP is:\n\n  {otp_code}\n\n'
        f'This code expires in {minutes} minutes.\n'
        'Do not share it with anyone.\n\n— SmartChat Team\n'
    )
    if getattr(settings, 'OTP_EMAIL_ASYNC', True):
        threading.Thread(target=_send, args=(subject, message, user.email), daemon=True).start()
    else:
        _send(subject, message, user.email)


def create_otp(user, purpose):
    """Invalidate older OTPs for user+purpose, create and send a fresh one."""
    from accounts.models import OTP

    OTP.objects.filter(user=user, purpose=purpose, is_used=False).update(is_used=True)
    code = generate_otp()
    otp = OTP.objects.create(user=user, code=code, purpose=purpose)
    send_otp_email(user, code, purpose)
    return otp


def verify_otp(user, code, purpose):
    """
    Returns (True, None) on success, (False, message) on failure.

    Wrong guesses are counted on the OTP row itself (OTP_MAX_ATTEMPTS), so clearing
    cookies / opening a new session cannot reset the brute-force counter.
    """
    from accounts.models import OTP

    max_attempts = getattr(settings, 'OTP_MAX_ATTEMPTS', 5)
    otp = (OTP.objects.filter(user=user, purpose=purpose, is_used=False)
           .order_by('-created_at').first())
    if otp is None:
        return False, 'Invalid OTP. Please request a new one.'

    age = (timezone.now() - otp.created_at).total_seconds()
    if age > getattr(settings, 'OTP_EXPIRY_SECONDS', 300):
        OTP.objects.filter(pk=otp.pk).update(is_used=True)
        return False, 'OTP has expired. Please request a new one.'

    if not hmac.compare_digest(otp.code, str(code)):
        OTP.objects.filter(pk=otp.pk).update(attempts=F('attempts') + 1)
        otp.refresh_from_db(fields=['attempts'])
        if otp.attempts >= max_attempts:
            OTP.objects.filter(pk=otp.pk).update(is_used=True)
            return False, 'Too many wrong attempts. Please request a new OTP.'
        return False, 'Invalid OTP. Please try again.'

    # Atomic "claim": of two concurrent requests with the right code only one wins.
    if OTP.objects.filter(pk=otp.pk, is_used=False).update(is_used=True) != 1:
        return False, 'Invalid OTP. Please try again.'
    return True, None


# ── tiny cache-based rate limiter (shared across workers when Redis is configured) ──
def is_rate_limited(key, limit, window):
    """Count one hit on `key`; True once more than `limit` hits happened within `window` secs."""
    cache.add(key, 0, window)
    try:
        hits = cache.incr(key)
    except ValueError:
        cache.set(key, 1, window)
        hits = 1
    return hits > limit


def client_ip(request):
    return request.META.get('REMOTE_ADDR', '')
