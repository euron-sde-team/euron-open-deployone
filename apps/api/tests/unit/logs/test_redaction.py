from __future__ import annotations

from deployone.logs.redaction import MIN_SECRET_LENGTH, Redactor


def test_secret_values_are_replaced_by_their_name() -> None:
    r = Redactor({"API_KEY": "pk_live_abc123", "DB": "pk_live_abc123456", "PIN": "1234"})
    line, n = r.redact("key=pk_live_abc123456 then pk_live_abc123 and pin 1234")
    assert line == "key=[secret:DB] then [secret:API_KEY] and pin 1234" and n == 2
    assert MIN_SECRET_LENGTH == 6


def test_credential_shapes_are_redacted_whoever_printed_them() -> None:
    r = Redactor()
    assert r("token d1a_" + "a" * 30) == "token [secret:deployone-credential]"
    assert r("ghp_" + "b" * 36) == "[secret:github-token]"
    assert (
        r("clone https://x-access-token:abc123@github.com/o/r.git")
        == "clone https://[secret:url-credentials]@github.com/o/r.git"
    )
    assert r("nothing to see") == "nothing to see"


def test_extend_keeps_earlier_secrets() -> None:
    r = Redactor({"A": "alpha-value"}).extend({"B": "bravo-value"})
    assert r("alpha-value bravo-value") == "[secret:A] [secret:B]"
