import re
import string
from app.config import BASE62_OFFSET

ALPHABET = string.ascii_lowercase + string.ascii_uppercase + string.digits
BASE = len(ALPHABET)  # 62
ALIAS_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{3,24}$")
RESERVED_SLUGS = {"api", "static", "docs", "redoc", "openapi.json", "health", "favicon.ico", "robots.txt"}


def encode_id(num_id: int, offset: int = BASE62_OFFSET) -> str:
    if num_id < 0:
        raise ValueError("ID must be non-negative")
    value = num_id + offset
    if value == 0:
        return ALPHABET[0]
    chars = []
    while value > 0:
        value, rem = divmod(value, BASE)
        chars.append(ALPHABET[rem])
    return "".join(reversed(chars))


def decode_code(code: str, offset: int = BASE62_OFFSET) -> int:
    if not code:
        raise ValueError("Empty Base62 code")
    value = 0
    for char in code:
        idx = ALPHABET.find(char)
        if idx == -1:
            raise ValueError(f"Invalid Base62 character: {char}")
        value = value * BASE + idx
    return value - offset


def validate_custom_alias(alias: str) -> str:
    cleaned = alias.strip()
    if cleaned.lower() in RESERVED_SLUGS:
        raise ValueError(f"Alias '{cleaned}' is reserved.")
    if not ALIAS_PATTERN.match(cleaned):
        raise ValueError("Custom alias may only contain letters, numbers, hyphens, and underscores (3–24 chars).")
    return cleaned
