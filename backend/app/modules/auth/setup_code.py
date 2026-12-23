import base64
import hashlib
import hmac


def owner_setup_code(secret: str) -> str:
    """Proves access to the server while the shop has no owner. Derived, not stored:
    every api process and the CLI show the same one."""
    digest = hmac.new(secret.encode(), b"owner-setup", hashlib.sha256).digest()
    code = base64.b32encode(digest[:10]).decode()
    return "-".join(code[i : i + 4] for i in range(0, len(code), 4))


def is_owner_setup_code(value: str, secret: str) -> bool:
    typed = "".join(char for char in value.upper() if char.isalnum())
    expected = owner_setup_code(secret).replace("-", "")
    return hmac.compare_digest(typed.encode(), expected.encode())
