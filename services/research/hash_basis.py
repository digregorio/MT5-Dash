"""Classify physical source line endings without normalizing source bytes."""
from typing import Literal


HashBasis = Literal["lf", "crlf", "mixed", "none"]


def classify_file_hash_basis(data: bytes) -> HashBasis:
    """Return the file's line-ending mode, excluding CR bytes outside CRLF."""
    has_crlf = b"\r\n" in data
    has_lf = b"\n" in data.replace(b"\r\n", b"")
    if has_crlf and has_lf:
        return "mixed"
    if has_crlf:
        return "crlf"
    if has_lf:
        return "lf"
    return "none"


def detect_hash_basis(items: dict[str, bytes]) -> HashBasis:
    """Aggregate file modes, ignoring neutral files unless all are neutral."""
    modes = {classify_file_hash_basis(data) for data in items.values()}
    modes.discard("none")
    if not modes:
        return "none"
    if len(modes) > 1:
        return "mixed"
    return modes.pop()
