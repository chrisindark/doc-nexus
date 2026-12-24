"""Path and filename validation helpers for tenant-scoped upload storage."""

from __future__ import annotations

import re
from pathlib import Path

_PATH_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_UNSAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_MAX_FILENAME_LENGTH = 200


def validate_path_segment(value: str, field_name: str = "value") -> str:
    """Validate a tenant/product identifier used as a storage path segment."""
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string.")
    candidate = value.strip()
    if (
        not candidate
        or candidate in {".", ".."}
        or ".." in candidate
        or not _PATH_SEGMENT_RE.match(candidate)
    ):
        raise ValueError(
            f"Invalid {field_name}: must be 1-128 characters of letters, digits, '.', '_' or '-'."
        )
    return candidate


def sanitize_filename(filename: str) -> str:
    """Return a safe basename with path separators and unsafe characters removed."""
    if not isinstance(filename, str):
        raise ValueError("filename must be a string.")
    basename = filename.replace("\\", "/").split("/")[-1].strip()
    if not basename or basename in {".", ".."} or any(ord(c) < 32 for c in basename):
        raise ValueError("Invalid upload filename.")

    cleaned = _UNSAFE_FILENAME_RE.sub("_", basename).strip("._")
    if not cleaned:
        raise ValueError("Invalid upload filename.")
    if len(cleaned) > _MAX_FILENAME_LENGTH:
        stem, dot, suffix = cleaned.rpartition(".")
        if dot and len(suffix) <= 16:
            cleaned = f"{stem[: _MAX_FILENAME_LENGTH - len(suffix) - 1]}.{suffix}"
        else:
            cleaned = cleaned[:_MAX_FILENAME_LENGTH]
    return cleaned


def ensure_within_root(path: Path, root: Path) -> Path:
    """Resolve path and ensure it stays inside root; raise ValueError otherwise."""
    resolved_root = root.resolve()
    resolved_path = path.resolve()
    if resolved_path != resolved_root and resolved_root not in resolved_path.parents:
        raise ValueError("Resolved storage path escapes the configured storage root.")
    return resolved_path
