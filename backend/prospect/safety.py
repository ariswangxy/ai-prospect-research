"""Only scrape public websites.

Users type in URLs, so a malicious URL could point the scraper at something
private (localhost, a cloud metadata endpoint, an office network). Every URL,
including redirect targets, must use http(s), the default ports, and resolve
to public IP addresses.
"""

import ipaddress
import re
import socket
from urllib.parse import urlparse

_URL_IN_TEXT = re.compile(r"https?://[^\s()\[\]<>\"']+")


class UnsafeURLError(ValueError):
    pass


def normalize_url(url):
    """Turn 'acme.com' or ' https://acme.com/ ' into 'https://acme.com'."""
    url = (url or "").strip().strip('"\'')
    if not url:
        return ""
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    return url.rstrip("/")


def domain_of(url):
    """'https://www.Acme.com/about' -> 'acme.com'."""
    host = urlparse(normalize_url(url)).hostname or ""
    return host.lower().removeprefix("www.")


def plain_url(value):
    """The address in a URL field a model filled. Web search cites its sources as Markdown,
    '([acme.com](https://acme.com/x?utm_source=openai))', and a model sometimes copies that
    citation into the field: this returns the URL inside it. An address without brackets
    ('https://acme.com/x', 'acme.com') is returned as is; '' when there is none."""
    value = (value or "").strip()
    found = _URL_IN_TEXT.search(value)
    if found:
        return found.group(0).rstrip(".,;:!?")
    return "" if any(ch in value for ch in "[]()<> ") else value


def _is_public_ip(value):
    ip = ipaddress.ip_address(value)
    return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
                or ip.is_reserved or ip.is_unspecified)


def check_public_url(url, resolve=socket.getaddrinfo):
    """Raise UnsafeURLError unless the URL points at a public website."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise UnsafeURLError("Only http and https websites are supported")
    if not parsed.hostname or "." not in parsed.hostname:
        raise UnsafeURLError("Not a valid website address")
    if parsed.port not in (None, 80, 443):
        raise UnsafeURLError("Only standard web ports are allowed")
    if parsed.username or parsed.password:
        raise UnsafeURLError("URLs with credentials are not allowed")
    try:
        addresses = {info[4][0] for info in resolve(parsed.hostname, None)}
    except socket.gaierror:
        raise UnsafeURLError("Domain does not exist")
    if not addresses or not all(_is_public_ip(a) for a in addresses):
        raise UnsafeURLError("Domain does not point to a public website")
    return url
