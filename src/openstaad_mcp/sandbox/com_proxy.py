"""
---------------------------------------------------------------------------------------------
Copyright (c) Bentley Systems, Incorporated. All rights reserved.
See LICENSE.md in the project root for license terms and full copyright notice.
---------------------------------------------------------------------------------------------

COM object proxy for the sandbox.

Wraps pywin32 CDispatch objects to block access to internal attributes
(_oleobj_, _ApplyTypes_, etc.) and validates the arguments of every COM call.

A per-method rule in :data:`COM_METHOD_RULES` gives the
strict treatment (argument position, extension allowlist, or an outright deny), and
*every* string argument of *every* call additionally goes through
:func:`_scan_string_args`. Both tiers confine file paths to the configured allowed
directories, and reject every path when none are configured.

Exceptions leaving a proxy are detached (see :func:`_detach_errors`), so native objects
carried by an exception (``AttributeError.obj``, ``args``, product attributes) never reach
sandbox code.
"""

from __future__ import annotations

import builtins
import functools
import ntpath
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ParamSpec, TypeVar

from openstaad_mcp.file_io.path_validator import is_network_or_device_path, is_within_allowed_dirs
from openstaad_mcp.sandbox.const import ALLOWED_BUILTIN_EXCEPTIONS

# Strings shaped like a filesystem root: "C:\...", "C:/...", "\..." or "/...".
# Deliberately narrow, so ordinary STAAD arguments (unit strings such as "kN/m2",
# section names, free-text job info) are not mistaken for paths.
_PATH_SHAPE_RE = re.compile(r"^(?:[A-Za-z]:[\\/]|[\\/])", re.ASCII)

# Windows expands %VAR% when opening a file, which can hide a protected directory.
_ENV_VAR_RE = re.compile(r"%[A-Za-z_][A-Za-z0-9_()]*%", re.ASCII)

# 8.3 short names ("PROGRA~1") alias long directory names past the protected-prefix check.
_SHORT_NAME_RE = re.compile(r"~\d", re.ASCII)

_SEPARATOR_RE = re.compile(r"[\\/]")


# ---------------------------------------------------------------------------
# Exception boundary
# ---------------------------------------------------------------------------

_P = ParamSpec("_P")
_R = TypeVar("_R")

_PASSTHROUGH_TYPES = frozenset({str, bytes, int, float, complex, bool, type(None)})
# Their constructors need more than a message; copies use the `UnicodeError` base.
_NEEDS_EXTRA_ARGUMENTS = frozenset({"UnicodeDecodeError", "UnicodeEncodeError", "UnicodeTranslateError"})
_DETACHED_TYPES = frozenset(getattr(builtins, name) for name in ALLOWED_BUILTIN_EXCEPTIONS - _NEEDS_EXTRA_ARGUMENTS)


def _detach_errors(method: Callable[_P, _R]) -> Callable[_P, _R]:
    """Let only new builtin exceptions with plain arguments leave a proxy method."""

    @functools.wraps(method)
    def detached(*args: _P.args, **kwargs: _P.kwargs) -> _R:
        try:
            return method(*args, **kwargs)
        except Exception as exc:
            error = _detached_copy(exc)
        # Raised outside the handler, so `__context__` does not keep the native exception.
        raise error

    return detached


def _detached_copy(exc: Exception) -> Exception:
    """Return a fresh builtin exception that holds no reference to *exc* or its arguments."""
    kind = next(base for base in type(exc).__mro__ if base in _DETACHED_TYPES)
    if kind is not type(exc):
        return kind(f"{type(exc).__name__}: {_message(exc)}")
    if all(type(arg) in _PASSTHROUGH_TYPES for arg in exc.args):
        return kind(*exc.args)
    return kind(_message(exc))


def _message(exc: Exception) -> str:
    try:
        return str(exc)
    except Exception:
        return "<unprintable message>"


# ---------------------------------------------------------------------------
# Path-validation infrastructure
# ---------------------------------------------------------------------------


_MISSING = object()


@dataclass(frozen=True)
class _Arg:
    """One COM method argument, addressable either positionally or by keyword."""

    index: int
    name: str

    def resolve(self, args: tuple[Any, ...], kwargs: dict[str, Any]) -> Any:
        """Return the supplied value, or :data:`_MISSING` if the caller omitted it."""
        if self.index < len(args):
            return args[self.index]
        return kwargs.get(self.name, _MISSING)


class _NullRule:
    """Rule for methods with no declared path argument; the generic scan still applies."""

    def validate(
        self, args: tuple[Any, ...], kwargs: dict[str, Any], method_name: str, allowed_dirs: Sequence[Path]
    ) -> None:
        """Accept any arguments."""


@dataclass(frozen=True)
class _DenyRule:
    """Rule for COM methods that have no legitimate use inside the sandbox."""

    reason: str

    def validate(
        self, args: tuple[Any, ...], kwargs: dict[str, Any], method_name: str, allowed_dirs: Sequence[Path]
    ) -> None:
        """Always raise :class:`AttributeError`."""
        raise AttributeError(f"'{method_name}' is not allowed in the sandbox: {self.reason}")


@dataclass(frozen=True)
class _PathRule:
    """Declares which argument carries a file path and what extensions are legal."""

    arg: _Arg
    allowed_extensions: frozenset[str]
    optional: bool = False

    def validate(
        self, args: tuple[Any, ...], kwargs: dict[str, Any], method_name: str, allowed_dirs: Sequence[Path]
    ) -> None:
        """Extract the path argument and run :func:`validate_file_path`."""
        path = self.arg.resolve(args, kwargs)
        if self.optional and (path is _MISSING or path is None):
            return
        if path is _MISSING:
            raise ValueError(f"'{method_name}' requires a file path argument '{self.arg.name}'")
        validate_file_path(
            path, allowed_extensions=self.allowed_extensions, method_name=method_name, allowed_dirs=allowed_dirs
        )


@dataclass(frozen=True)
class _CompositePathRule:
    """Rule for methods where the path is split across two arguments (directory + filename).

    The validator joins *directory* and *filename* into a single path before running
    :func:`validate_file_path`. An extension present in the filename must match the
    extension(s) implied by *format_arg* — catching a caller passing e.g. a ".jpg" filename
    with a TIF format code. A bare filename (no extension at all) is always allowed, since the
    extension is only used to catch a *mismatch*, never to require one.
    """

    directory: _Arg
    filename: _Arg
    allowed_extensions: frozenset[str]
    format_arg: _Arg
    format_extension_map: dict[int, frozenset[str]]

    def validate(
        self, args: tuple[Any, ...], kwargs: dict[str, Any], method_name: str, allowed_dirs: Sequence[Path]
    ) -> None:
        """Join directory + filename and run :func:`validate_file_path`."""
        dir_part = self.directory.resolve(args, kwargs)
        name_part = self.filename.resolve(args, kwargs)
        if not isinstance(dir_part, str) or not isinstance(name_part, str):
            raise ValueError(
                f"'{method_name}' requires string arguments for '{self.directory.name}' and '{self.filename.name}'"
            )

        validate_file_path(
            ntpath.join(dir_part, name_part),
            allowed_extensions=self._expected_extensions(args, kwargs),
            method_name=method_name,
            allowed_dirs=allowed_dirs,
            extension_optional=True,
        )

    def _expected_extensions(self, args: tuple[Any, ...], kwargs: dict[str, Any]) -> frozenset[str]:
        """Narrow the allowlist to the format the caller asked for, if it is a known code."""
        return self.format_extension_map.get(self.format_arg.resolve(args, kwargs), self.allowed_extensions)


_MethodRule = _PathRule | _CompositePathRule | _DenyRule | _NullRule
_NULL_RULE = _NullRule()


# Defaults to the currently open model when omitted; STAAD derives the .anl log from the .std.
_ANALYSIS_MODEL_PATH_RULE = _PathRule(_Arg(0, "modelPath"), frozenset({".std"}), optional=True)

# Per-method rules applied before a COM call is forwarded.  Methods absent from this mapping
# are NOT unvalidated: they fall back to _NULL_RULE and still go through _scan_string_args.
COM_METHOD_RULES: dict[str, _MethodRule] = {
    "NewSTAADFile": _PathRule(_Arg(0, "fileName"), frozenset({".std"})),
    "OpenSTAADFile": _PathRule(_Arg(0, "file"), frozenset({".std"})),
    "GetAnalysisStatus": _ANALYSIS_MODEL_PATH_RULE,
    "GetAnalysisErrorMessages": _ANALYSIS_MODEL_PATH_RULE,
    "GetAnalysisWarningMessages": _ANALYSIS_MODEL_PATH_RULE,
    "ExportView": _CompositePathRule(
        directory=_Arg(0, "FileLocation"),
        filename=_Arg(1, "FileName"),
        # Real supported formats per openstaadpy's ExportView FileFormat codes: 0=bmp, 1=jpg, 2=tga, 3=tif.
        # STAAD.Pro always appends its own extension for FileFormat on top of whatever FileName is given,
        # so a caller-supplied extension ends up doubled on disk (e.g. "foo.tif" -> "foo.tif.tif") -- this
        # is expected/harmless. A bare filename (no extension) is also accepted here since COM itself does
        # not require one, but has been observed to behave unreliably; recommend always supplying the
        # extension matching FileFormat (arg 2) -- validated here to catch a mismatch (e.g. a ".jpg"
        # filename passed with FileFormat=3/tif) before it silently produces a confusing result.
        allowed_extensions=frozenset({".bmp", ".jpg", ".jpeg", ".tga", ".tif", ".tiff"}),
        format_arg=_Arg(2, "FileFormat"),
        format_extension_map={
            0: frozenset({".bmp"}),
            1: frozenset({".jpg", ".jpeg"}),
            2: frozenset({".tga"}),
            3: frozenset({".tif", ".tiff"}),
        },
    ),
    "SetStandardProfileDBFolder": _DenyRule(
        "it repoints the STAAD.Pro profile database at another folder, which configures the "
        "application rather than the model; change it in the STAAD.Pro UI instead"
    ),
}

# Normalised directory prefixes (after ntpath.splitdrive, lower-cased) that
# must never be written to or read from.
_PROTECTED_DIR_PREFIXES: tuple[str, ...] = (
    "\\windows\\",
    "\\program files\\",
    "\\program files (x86)\\",
    "\\programdata\\",
    "\\system volume information\\",
    "\\$recycle.bin\\",
)


def _reject_escape_primitives(value: str, method_name: str) -> None:
    """Reject the sequences that let a string escape its intended directory.

    Applied to *every* string argument of *every* COM call, because none of these is ever
    legitimate content in a STAAD.Pro argument.
    """
    if "\x00" in value:
        raise ValueError(f"Null bytes are not allowed (blocked in '{method_name}')")

    if is_network_or_device_path(value):
        raise ValueError(f"UNC or device paths are not allowed (blocked in '{method_name}')")

    segments = _SEPARATOR_RE.split(value)
    if ".." in segments:
        raise ValueError(f"Path traversal ('..') is not allowed in '{method_name}'")

    # The remaining checks only make sense once a string spans directories — a lone "50%"
    # or a section name like "W14~1" is not a path.
    if len(segments) == 1:
        return

    if _ENV_VAR_RE.search(value):
        raise ValueError(f"Environment variables are not allowed in paths (blocked in '{method_name}')")

    if any(_SHORT_NAME_RE.search(segment) for segment in segments):
        raise ValueError(f"8.3 short names are not allowed in paths (blocked in '{method_name}')")


def _reject_protected_directory(tail: str, method_name: str) -> None:
    # Windows trims trailing dots and spaces from each path segment, so "C:\Windows.\x" lands
    # in the real Windows directory and would otherwise slip past the prefix comparison.
    trimmed = ntpath.sep.join(segment.rstrip(". ") for segment in tail.lower().split(ntpath.sep))
    if not trimmed.endswith(ntpath.sep):
        trimmed += ntpath.sep
    if trimmed.startswith(_PROTECTED_DIR_PREFIXES):
        raise ValueError(f"'{method_name}' cannot access files in a protected system directory")


def _reject_outside_allowed_dirs(path: str, method_name: str, allowed_dirs: Sequence[Path]) -> None:
    if not allowed_dirs:
        raise ValueError(
            f"'{method_name}' cannot access files: no allowed directories are configured. "
            "Ask the user to configure allowed directories (MCP roots or --allowed-dirs)."
        )
    if not is_within_allowed_dirs(path, allowed_dirs):
        dirs = ", ".join(str(d) for d in allowed_dirs)
        raise ValueError(f"'{method_name}' cannot access '{path}': it is outside the allowed directories: {dirs}")


def _validate_path_core(path: str, method_name: str, allowed_dirs: Sequence[Path]) -> str:
    """Validate the shape and location of *path* and return it normalised.

    Uses ``ntpath`` rather than ``os.path`` so the rules stay identical on the Windows target
    and on whichever platform the unit tests happen to run on.

    Checks performed (in order):
    1. Must be a non-empty string.
    2. Must contain no escape primitives (null byte, UNC, ``..``, ``%VAR%``, 8.3 short name).
    3. Must be absolute, with a drive letter.
    4. Must not target a protected OS directory.
    5. Must lie inside one of *allowed_dirs* (fails closed when there are none).
    """
    if not isinstance(path, str) or not path.strip():
        raise ValueError(f"'{method_name}' requires a non-empty file path string")

    _reject_escape_primitives(path, method_name)

    try:
        normalized = ntpath.normpath(path)
    except (ValueError, OSError) as exc:
        raise ValueError(f"Invalid path passed to '{method_name}': {exc}") from None

    # A drive letter alone is not enough: "C:models\f.std" is relative to the drive's CWD.
    drive, tail = ntpath.splitdrive(normalized)
    if not drive or not tail.startswith(ntpath.sep):
        raise ValueError(f"'{method_name}' requires an absolute file path, got relative path")

    _reject_protected_directory(tail, method_name)
    _reject_outside_allowed_dirs(normalized, method_name, allowed_dirs)
    return normalized


def validate_file_path(
    path: str,
    *,
    allowed_extensions: frozenset[str],
    method_name: str,
    allowed_dirs: Sequence[Path],
    extension_optional: bool = False,
) -> None:
    """Raise :class:`ValueError` if *path* is unsafe, outside *allowed_dirs*, or has a disallowed extension.

    *extension_optional* permits a path with no extension at all, for COM methods that append
    their own.
    """
    normalized = _validate_path_core(path, method_name, allowed_dirs)

    _, ext = ntpath.splitext(normalized)
    if not (extension_optional and ext == "") and ext.lower() not in allowed_extensions:
        allowed = ", ".join(sorted(allowed_extensions))
        raise ValueError(f"'{method_name}' only allows files with extensions: {allowed}; got '{ext}'")


def _validate_untyped_arg(value: str, method_name: str, allowed_dirs: Sequence[Path]) -> None:
    """Deny-by-default check for a string argument that no explicit rule covers.

    The full path validation only runs on strings shaped like a filesystem root; the extension
    allowlist cannot be applied because the method's intent is unknown.
    """
    _reject_escape_primitives(value, method_name)
    if _PATH_SHAPE_RE.match(value):
        _validate_path_core(value, method_name, allowed_dirs)


def _scan_string_args(
    args: tuple[Any, ...], kwargs: dict[str, Any], method_name: str, allowed_dirs: Sequence[Path]
) -> None:
    """Run :func:`_validate_untyped_arg` over every string argument of a COM call."""
    for value in (*args, *kwargs.values()):
        if isinstance(value, str):
            _validate_untyped_arg(value, method_name, allowed_dirs)


class COMProxy:
    """Runtime proxy that restricts attribute access on COM dispatch objects.

    Blocks:
    - Single-underscore pywin32 internals (_oleobj_, _ApplyTypes_, etc.)
    - Dunder attributes (__class__, __init__, etc.)
    - Unsafe arguments on every COM method call (see :func:`_scan_string_args`)
    - Native objects carried by exceptions (see :func:`_detach_errors`)

    Recursively wraps returned OpenSTAAD sub-objects so that sub-APIs
    (e.g. staad.Geometry, staad.View) are also protected, with the same *allowed_dirs*.
    """

    __slots__ = ("_allowed_dirs", "_com_obj")

    def __init__(self, com_obj: Any, allowed_dirs: Sequence[Path]) -> None:
        object.__setattr__(self, "_com_obj", com_obj)
        object.__setattr__(self, "_allowed_dirs", tuple(allowed_dirs))

    @_detach_errors
    def __getattribute__(self, name: str) -> Any:
        # Intercept normal lookup too: __getattr__ cannot protect populated slots.
        if name.startswith("_"):
            raise AttributeError(f"access to '{name}' is not allowed on COM objects in the sandbox")

        obj = object.__getattribute__(self, "_com_obj")
        allowed_dirs = object.__getattribute__(self, "_allowed_dirs")
        value = getattr(obj, name)

        # Wrap callable results to intercept path arguments
        if callable(value):
            return _MethodWrapper(value, name, COM_METHOD_RULES.get(name, _NULL_RULE), allowed_dirs)

        return _maybe_wrap(value, allowed_dirs)

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("cannot set attributes on COM objects in the sandbox")

    def __delattr__(self, name: str) -> None:
        raise AttributeError("cannot delete attributes on COM objects in the sandbox")

    def __repr__(self) -> str:
        return "<sandbox COM proxy>"


class _MethodWrapper:
    """Wraps a COM method so its arguments are validated before the call is forwarded.

    The method's :data:`COM_METHOD_RULES` entry runs first (it produces the most specific
    error), followed by the deny-by-default scan of every string argument.
    """

    __slots__ = ("_allowed_dirs", "_method", "_name", "_rule")

    def __init__(self, method: Any, name: str, rule: _MethodRule, allowed_dirs: tuple[Path, ...]) -> None:
        object.__setattr__(self, "_method", method)
        object.__setattr__(self, "_name", name)
        object.__setattr__(self, "_rule", rule)
        object.__setattr__(self, "_allowed_dirs", allowed_dirs)

    @_detach_errors
    def __getattribute__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(f"access to '{name}' is not allowed on COM methods in the sandbox")
        return object.__getattribute__(self, name)

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("cannot set attributes on COM methods in the sandbox")

    def __delattr__(self, name: str) -> None:
        raise AttributeError("cannot delete attributes on COM methods in the sandbox")

    @_detach_errors
    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        name = object.__getattribute__(self, "_name")
        rule: _MethodRule = object.__getattribute__(self, "_rule")
        allowed_dirs = object.__getattribute__(self, "_allowed_dirs")

        rule.validate(args, kwargs, name, allowed_dirs)
        _scan_string_args(args, kwargs, name, allowed_dirs)

        method = object.__getattribute__(self, "_method")
        result = method(*args, **kwargs)
        return _maybe_wrap(result, allowed_dirs)

    def __repr__(self) -> str:
        name = object.__getattribute__(self, "_name")
        return f"<sandbox COM method '{name}'>"


def _maybe_wrap(value: Any, allowed_dirs: tuple[Path, ...]) -> Any:
    """Recursively proxy opaque values while preserving data returned by OpenSTAAD."""
    if isinstance(value, COMProxy):
        return value
    if value is None or isinstance(value, (bool, int, float, complex, str, bytes)):
        return value
    if isinstance(value, list):
        return [_maybe_wrap(item, allowed_dirs) for item in value]
    if isinstance(value, tuple):
        return tuple(_maybe_wrap(item, allowed_dirs) for item in value)
    if isinstance(value, dict):
        return {_maybe_wrap(key, allowed_dirs): _maybe_wrap(item, allowed_dirs) for key, item in value.items()}
    if isinstance(value, set):
        return {_maybe_wrap(item, allowed_dirs) for item in value}
    if isinstance(value, frozenset):
        return frozenset(_maybe_wrap(item, allowed_dirs) for item in value)
    return COMProxy(value, allowed_dirs)
