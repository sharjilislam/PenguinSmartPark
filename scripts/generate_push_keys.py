"""Print VAPID settings for the browser and Web Push worker."""
import argparse
import base64

from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat


def encode(value):
    return base64.urlsafe_b64encode(value).decode().rstrip("=")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("contact", help="Contact email address")
    key = ec.generate_private_key(ec.SECP256R1())
    print("VAPID_PUBLIC_KEY=" + encode(key.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)))
    print("VAPID_PRIVATE_KEY=" + encode(key.private_numbers().private_value.to_bytes(32, "big")))
    print("VAPID_SUBJECT=mailto:" + parser.parse_args().contact)
