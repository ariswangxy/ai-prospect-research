import pytest

from prospect.safety import UnsafeURLError, check_public_url, domain_of, normalize_url


def fake_dns(ip):
    return lambda host, port: [(None, None, None, None, (ip, 0))]


def test_normalize_and_domain():
    assert normalize_url(" acme.com/ ") == "https://acme.com"
    assert domain_of("https://www.Acme.com/about") == "acme.com"


def test_public_url_allowed():
    assert check_public_url("https://acme.com", resolve=fake_dns("93.184.216.34")) == "https://acme.com"


@pytest.mark.parametrize("url, ip", [
    ("https://internal.acme.com", "10.0.0.5"),
    ("https://acme.com", "127.0.0.1"),
    ("http://metadata.example.com", "169.254.169.254"),
])
def test_private_addresses_blocked(url, ip):
    with pytest.raises(UnsafeURLError):
        check_public_url(url, resolve=fake_dns(ip))


@pytest.mark.parametrize("url", ["ftp://acme.com", "https://acme.com:8080", "https://user:pw@acme.com", "https://localhost"])
def test_bad_shapes_blocked(url):
    with pytest.raises(UnsafeURLError):
        check_public_url(url, resolve=fake_dns("93.184.216.34"))
