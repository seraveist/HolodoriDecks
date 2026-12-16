"""Verify catalogue bytes before decrypting any official game asset."""
import hashlib


def verify_resource(raw: bytes, expected_hash: str, expected_size: int) -> None:
    # Octo also uses a historical MD5 spelling without zero padding per byte.
    digest = hashlib.md5(raw).digest()
    if expected_hash not in {digest.hex(), "".join(format(byte, "x") for byte in digest)}:
        raise ValueError("Downloaded asset MD5 mismatch")
    if type(expected_size) is not int or len(raw) != expected_size:
        raise ValueError("Downloaded asset size mismatch")
