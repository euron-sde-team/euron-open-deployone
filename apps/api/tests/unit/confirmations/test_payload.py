from __future__ import annotations

from deployone.confirmations.payload import digest_of


def test_digest_is_canonical_and_sensitive() -> None:
    a = {"image": {"digest": "sha256:1", "tag": "b1"}, "server": {"id": "s"}}
    b = {"server": {"id": "s"}, "image": {"tag": "b1", "digest": "sha256:1"}}
    assert digest_of(a) == digest_of(b) and len(digest_of(a)) == 64
    assert digest_of(a) != digest_of({**a, "server": {"id": "t"}})
