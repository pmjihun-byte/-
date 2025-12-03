import re
from typing import Optional

import markdown2


def generate_slug(source: str) -> str:
    """Create a URL-friendly slug that still supports Hangul characters."""
    text = source.strip()
    # Replace whitespace with hyphens for readability
    text = re.sub(r"\s+", "-", text)
    # Allow Hangul, ASCII letters/numbers, and a few separators
    text = re.sub(r"[^0-9A-Za-z가-힣\-_/]", "", text)
    # Remove duplicated separators
    text = re.sub(r"-{2,}", "-", text)
    return text.strip("-/").lower()


def ensure_slug_unique(slug: str, existing_checker) -> str:
    """Append a numeric suffix until the slug is unique."""
    base = slug or "page"
    candidate = base
    counter = 1
    while existing_checker(candidate):
        candidate = f"{base}-{counter}"
        counter += 1
    return candidate


def render_markdown(content: Optional[str]) -> str:
    if not content:
        return ""
    return markdown2.markdown(
        content,
        extras=[
            "fenced-code-blocks",
            "tables",
            "strike",
            "task_list",
            "code-friendly",
        ],
    )
