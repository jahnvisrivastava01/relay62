import ipaddress
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode

BLOCKED_SCHEMES = {"javascript", "data", "vbscript", "file", "ftp", "about", "blob"}
ALLOWED_SCHEMES = {"http", "https"}
BLOCKED_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1", "169.254.169.254"}


def normalize_and_validate_url(raw_url: str, allow_localhost: bool = False) -> str:
    candidate = raw_url.strip()
    if not candidate:
        raise ValueError("Destination URL cannot be empty.")

    parsed = urlparse(candidate)
    scheme = (parsed.scheme or "").lower()

    if scheme in BLOCKED_SCHEMES or scheme not in ALLOWED_SCHEMES:
        raise ValueError(f"Unsafe or unsupported URL scheme '{scheme or 'none'}'. Only http and https are permitted.")

    if not parsed.netloc or not parsed.hostname:
        raise ValueError("URL must include a valid domain host.")

    hostname = parsed.hostname.lower()
    if not allow_localhost:
        if hostname in BLOCKED_HOSTS or hostname.endswith(".local") or hostname.endswith(".internal"):
            raise ValueError("Private, loopback, or cloud-metadata hosts are blocked.")
        try:
            ip_obj = ipaddress.ip_address(hostname)
            if ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_reserved:
                raise ValueError("Private or reserved IP targets are blocked.")
        except ValueError as exc:
            if "blocked" in str(exc):
                raise

    netloc = hostname
    if parsed.port:
        if not ((scheme == "http" and parsed.port == 80) or (scheme == "https" and parsed.port == 443)):
            netloc = f"{hostname}:{parsed.port}"

    path = parsed.path or ""
    if path == "/":
        path = ""
    elif path.endswith("/") and len(path) > 1:
        path = path.rstrip("/")

    sorted_query = urlencode(sorted(parse_qsl(parsed.query, keep_blank_values=True)))
    return urlunparse((scheme, netloc, path, "", sorted_query, parsed.fragment))
