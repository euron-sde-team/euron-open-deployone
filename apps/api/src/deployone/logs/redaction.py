"""Secret redaction for every log line DeployOne stores or streams (acceptance criterion A8).

A ``Redactor`` is built from the plaintext secret values that could appear in one stream
(the environment's secrets, the GitHub token used for the clone, registry credentials) and
replaces each occurrence with ``[secret:NAME]``. Credential shapes DeployOne itself issues
or handles (agent secrets, enrollment tokens, GitHub tokens, credentials embedded in a
URL) are redacted by pattern as well, whoever printed them.

Matching is literal: an application that prints a secret transformed (base64, reversed,
split across lines) is not caught. That limit is documented in docs/architecture/security.md.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

# Values shorter than this cannot be redacted reliably (they occur in ordinary text), so
# the API refuses secrets shorter than this.
MIN_SECRET_LENGTH = 6

_PATTERNS = [
    (re.compile(r"\bd1[ae]_[A-Za-z0-9_-]{20,}"), "[secret:deployone-credential]"),
    (re.compile(r"\b(gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"), "[secret:github-token]"),
    (re.compile(r"(https?://)[^/\s:@]+:[^/\s@]+@"), r"\1[secret:url-credentials]@"),
]


class Redactor:
    def __init__(self, secrets: Mapping[str, str] | None = None) -> None:
        pairs = [
            (value, name)
            for name, value in (secrets or {}).items()
            if value and len(value) >= MIN_SECRET_LENGTH
        ]
        # Longest first, so a secret that contains another is replaced whole.
        pairs.sort(key=lambda p: len(p[0]), reverse=True)
        self._pairs = pairs
        self._literal = (
            re.compile("|".join(re.escape(v) for v, _ in pairs)) if pairs else None
        )
        self._names = {v: n for v, n in pairs}

    def __call__(self, line: str) -> str:
        return self.redact(line)[0]

    def redact(self, line: str) -> tuple[str, int]:
        """The redacted line and how many replacements were made."""
        count = 0
        if self._literal is not None:
            line, n = self._literal.subn(lambda m: f"[secret:{self._names[m.group(0)]}]", line)
            count += n
        for pattern, replacement in _PATTERNS:
            line, n = pattern.subn(replacement, line)
            count += n
        return line, count

    def extend(self, secrets: Mapping[str, str]) -> Redactor:
        merged = {n: v for v, n in self._pairs}
        merged.update(secrets)
        return Redactor(merged)
