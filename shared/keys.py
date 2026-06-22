"""Shared key/normalization helpers.

CRITICAL: the partitioner, the gateway router, and the shard index must ALL
normalize and bucket text the EXACT same way. If they disagree even slightly,
a query could be routed to a shard that doesn't own its data. That is why this
lives in one shared module that everyone imports.
"""

BUCKET_LEN = 3  # matches the UI rule: suggestions only shown after 3 characters


def normalize(text: str) -> str:
    """Canonical form used for matching and bucketing.

    Lowercase + strip. Keep it intentionally simple so it is easy to reason
    about and reproduce. (If you later add unicode folding, do it HERE so all
    three services stay in sync.)
    """
    return text.strip().lower()


def bucket_of(text: str, n: int = BUCKET_LEN) -> str:
    """The shard/cache key for a piece of text = first `n` chars of its
    normalized form. Because every /suggest query is >= 3 chars, the first 3
    chars fully determine the owning shard -> no scatter-gather."""
    return normalize(text)[:n]
