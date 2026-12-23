"""Run on the QA backend with configured test keys. No calls leave the process."""
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization
from unittest.mock import patch
from base64 import urlsafe_b64encode
from types import SimpleNamespace
from account_security import deliver
import requests, secrets
def enc(b):
    return urlsafe_b64encode(b).decode().rstrip('=')
pub = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint)
s = SimpleNamespace(endpoint='https://fcm.googleapis.com/notification-test',auth=enc(secrets.token_bytes(16)),p256dh=enc(pub))
def transport(self,request,**kwargs):
    assert request.url==s.endpoint and 'Authorization' in request.headers and request.body
    assert not kwargs.get('allow_redirects')
    response=requests.Response()
    response.status_code=201
    return response
with patch.object(requests.Session,'send',transport):
    assert deliver(s)==201
    print("PASS mock push transport")
