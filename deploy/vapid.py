"""Generate VAPID application keys once. Redirect stdout to a protected env file."""
from base64 import urlsafe_b64encode
from cryptography.hazmat.primitives import serialization as fmt
from cryptography.hazmat.primitives.asymmetric import ec
import sys

if sys.stdout.isatty():
    raise SystemExit("Redirect output to the deployment environment file")
key = ec.generate_private_key(ec.SECP256R1())
def enc(raw):
    return urlsafe_b64encode(raw).decode().rstrip("=")
print("VAPID_PRIVATE_KEY=" + enc(key.private_numbers().private_value.to_bytes(32, "big")))
print("VAPID_PUBLIC_KEY=" + enc(key.public_key().public_bytes(fmt.Encoding.X962, fmt.PublicFormat.UncompressedPoint)))
print("VAPID_SUBJECT=" + sys.argv[1].rstrip("/"))
