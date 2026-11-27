from __future__ import annotations

import re


def sanitize_error(error: BaseException | str) -> str:
    text = str(error) or error.__class__.__name__ if isinstance(error, BaseException) else str(error)
    text = re.sub(
        r"(?i)\b(cookie|set-cookie|authorization)\s*:\s*[^\r\n]+",
        lambda match: f"{match.group(1)}: [redacted]",
        text,
    )
    text = re.sub(
        r"(?i)\b(api[_-]?key|token|password|secret)(\s*[:=]\s*)(?:Bearer\s+)?([^\s,;]+)",
        lambda match: f"{match.group(1)}{match.group(2)}[redacted]",
        text,
    )
    return text[:2000]
