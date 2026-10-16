import io
import json
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

import pytest
from fastapi import HTTPException
from repo_intelligence.mailer import send_verification_email


def test_resend_payload_uses_configured_sender_and_single_use_link():
    settings = SimpleNamespace(resend_api_key='test-key', resend_from_email='App <noreply@example.com>', public_app_url='https://app.example.com')
    with patch('repo_intelligence.mailer.get_settings', return_value=settings), patch('repo_intelligence.mailer.urlopen', return_value=io.BytesIO(b'{"id":"email-id"}')) as send:
        send_verification_email('person@example.com', 'test-token')
    request = send.call_args.args[0]
    body = json.loads(request.data)
    assert body['to'] == ['person@example.com']
    assert body['from'] == settings.resend_from_email
    assert 'https://app.example.com/app/verify#token=test-token' in body['text']
    assert request.full_url == 'https://api.resend.com/emails'


def test_delivery_errors_do_not_expose_provider_details():
    settings = SimpleNamespace(resend_api_key='test-key', resend_from_email='App <noreply@example.com>', public_app_url='https://app.example.com')
    error = HTTPError('https://api.resend.com/emails', 401, 'private-provider-details', {}, None)
    with patch('repo_intelligence.mailer.get_settings', return_value=settings), patch('repo_intelligence.mailer.urlopen', side_effect=error):
        with pytest.raises(HTTPException) as failure:
            send_verification_email('person@example.com', 'test-token')
    assert failure.value.status_code == 503
    assert 'private-provider-details' not in failure.value.detail
