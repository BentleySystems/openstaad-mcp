"""
---------------------------------------------------------------------------------------------
Copyright (c) Bentley Systems, Incorporated. All rights reserved.
See LICENSE.md in the project root for license terms and full copyright notice.
---------------------------------------------------------------------------------------------

Shared path validator for file I/O operations.

Validates that a file path is safe to read from or write to, using
MCP roots as the containment boundary.  Both ``input_data_path`` and
``output_data_path`` go through :func:`validate_io_path` — one function,
not duplicated logic.

Validation order:
1. Input guards  — require allowed directories and reject raw UNC/device paths and null bytes.
2. Resolve       — canonicalise the path (collapse ``..``, follow symlinks).
3. UNC reject    — also reject network/device paths returned by resolution.
4. Containment   — resolved path must be inside at least one local allowed dir.
5. Extension     — must be ``.csv`` or ``.xlsx``.
6. Existence     — read: file must exist; write: parent dir must exist.

:func:`is_within_allowed_dirs` is the containment check shared with the sandbox, which
applies it to file paths passed to OpenSTAAD COM methods.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path
from typing import Literal
from urllib.parse import unquote, urlparse

from openstaad_mcp.file_io.const import ALLOWED_FILE_EXTENSIONS

_UNC_RE = re.compile(r"^[\\/](?:[\\/]|\?\?[\\/])", re.ASCII)
_UNC_ERROR = "Network or device paths are not allowed"


def is_network_or_device_path(path: str) -> bool:
    """Check Windows network and device prefixes without touching the filesystem."""
    return bool(_UNC_RE.match(path))


class FileIOError(Exception):
    """Structured error with a machine-readable ``code`` and human-readable ``message``."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


def parse_roots_to_dirs(roots: list) -> list[Path]:
    """Convert MCP ``Root`` objects (with ``file://`` URIs) to local ``Path`` instances.

    Non-file URIs and network or device roots are silently skipped.
    """
    dirs: list[Path] = []
    for root in roots:
        uri: str = root.uri if hasattr(root, "uri") else str(root)
        parsed = urlparse(str(uri))  # str() normalises Pydantic FileUrl / AnyUrl types
        if parsed.scheme != "file" or parsed.netloc.lower() not in ("", "localhost"):
            continue
        # RFC 8089: file:///C:/path → parsed.path = "/C:/path"
        # The leading "/" is an artifact of the URI authority; strip it
        # before the Windows drive letter so Path() resolves correctly.
        local = unquote(parsed.path)
        if local.startswith("/") and len(local) > 2 and local[2] == ":":
            local = local[1:]  # /C:/foo → C:/foo
        if is_network_or_device_path(local):
            continue
        dirs.append(Path(local))
    return dirs


def _is_within_local_root(resolved: Path, root: Path) -> bool:
    if is_network_or_device_path(str(root)):
        return False
    try:
        resolved_root = root.resolve()
    except ValueError:
        return False
    return not is_network_or_device_path(str(resolved_root)) and resolved.is_relative_to(resolved_root)


def is_within_allowed_dirs(path: str, allowed_dirs: Sequence[Path]) -> bool:
    """Return whether the absolute Windows *path* lies inside a local allowed directory."""
    if not allowed_dirs or is_network_or_device_path(path):
        return False
    resolved = Path(path).resolve(strict=False)
    if is_network_or_device_path(str(resolved)):
        return False
    return any(_is_within_local_root(resolved, root) for root in allowed_dirs)


def validate_io_path(
    raw_path: str,
    allowed_dirs: list[Path],
    *,
    mode: Literal["read", "write"],
) -> Path:
    """Validate *raw_path* for a file I/O operation and return the resolved path.

    Parameters
    ----------
    raw_path:
        The user-supplied file path (may be relative or contain ``..``).
    allowed_dirs:
        Directories the server is allowed to access (from MCP roots).
    mode:
        ``"read"`` requires the file to exist; ``"write"`` requires the
        parent directory to exist.

    Returns
    -------
    Path
        The resolved, canonical path.

    Raises
    ------
    FileIOError
        With a machine-readable ``code`` describing the failure.
    """
    # ── 1. Roots guard ───────────────────────────────────────────────
    if not allowed_dirs:
        raise FileIOError(
            "NO_ROOTS",
            "No allowed directories configured. Please instruct your user to go update their settings for that extension",
        )

    # Reject null bytes early (before Path() which may raise on some OSes).
    if "\x00" in raw_path:
        raise FileIOError("UNSUPPORTED_FORMAT", "Null bytes are not allowed in file paths")

    # On Windows, resolve() can open a network path before returning.
    if is_network_or_device_path(raw_path):
        raise FileIOError("UNC_REJECTED", _UNC_ERROR)

    # ── 2. Resolve ───────────────────────────────────────────────────
    try:
        resolved = Path(raw_path).resolve()
    except (OSError, ValueError) as exc:
        raise FileIOError("UNSUPPORTED_FORMAT", f"Invalid path: {exc}") from None

    # ── 3. UNC reject ────────────────────────────────────────────────
    if is_network_or_device_path(str(resolved)):
        raise FileIOError("UNC_REJECTED", _UNC_ERROR)

    # ── 4. Containment ───────────────────────────────────────────────
    if not any(_is_within_local_root(resolved, root) for root in allowed_dirs):
        raise FileIOError(
            "PATH_OUTSIDE_ROOTS",
            f"Path is outside all allowed directories: {resolved}",
        )

    # ── 5. Extension ─────────────────────────────────────────────────
    ext = resolved.suffix.lower()
    if ext not in ALLOWED_FILE_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_FILE_EXTENSIONS))
        raise FileIOError(
            "UNSUPPORTED_FORMAT",
            f"Extension '{ext}' is not supported. Allowed: {allowed}",
        )

    # ── 6. Existence ─────────────────────────────────────────────────
    if mode == "read":
        if not resolved.is_file():
            raise FileIOError("FILE_NOT_FOUND", f"File does not exist: {resolved}")
    else:  # write
        if not resolved.parent.is_dir():
            raise FileIOError(
                "PARENT_DIR_MISSING",
                f"Parent directory does not exist: {resolved.parent}",
            )

    return resolved
