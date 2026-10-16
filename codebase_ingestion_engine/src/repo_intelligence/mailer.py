from html import escape
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from fastapi import HTTPException

from .settings import get_settings


def send_verification_email(email: str, token: str) -> None:
    settings = get_settings()
    if not settings.resend_api_key or not settings.resend_from_email:
        raise HTTPException(503, 'Email verification is not configured yet. Please try again later.')
    link = settings.public_app_url.rstrip('/') + '/app/verify#token=' + token
    safe_link = escape(link, quote=True)
    body = {
        'from': settings.resend_from_email,
        'to': [email],
        'subject': 'Verify your email · Repo Intelligence',
        'text': f'Welcome to Repo Intelligence. Verify your email: {link}\n\nThis link expires in 30 minutes and can be used once. If you did not request an account, ignore this email.',
        'html': f'''<div style="background:#f5f8f2;padding:40px 20px;font-family:Arial,sans-serif;color:#243329"><div style="max-width:480px;margin:auto;padding:36px;background:#fff;border:1px solid #e0e8da;border-radius:14px"><p style="color:#17644f;font-weight:bold">Repo Intelligence.</p><h1 style="font-size:26px;letter-spacing:-1px">One more connection.</h1><p style="color:#74806c;line-height:1.8">Verify your email address to open your repository workspace.</p><a href="{safe_link}" style="display:inline-block;background:#17644f;color:white;padding:14px 22px;border-radius:8px;text-decoration:none;margin:16px 0">Verify email address →</a><p style="font-size:12px;color:#919b88;line-height:1.8">This link expires in 30 minutes and can be used once. If you didn’t request an account, you can ignore this email.</p></div></div>''',
    }
    request = Request('https://api.resend.com/emails', data=json.dumps(body).encode(),
                      headers={'Authorization': 'Bearer ' + settings.resend_api_key,
                               'Content-Type': 'application/json', 'User-Agent': 'RepoIntelligence/0.1'})
    try:
        with urlopen(request, timeout=15) as response:
            result = json.load(response)
            if not result.get('id'):
                raise HTTPException(503, 'Could not send the verification email. Please try again later.')
    except (HTTPError, URLError, TimeoutError):
        # Provider responses may contain addresses or credentials; never expose them.
        raise HTTPException(503, 'Could not send the verification email. Please try again later.') from None
