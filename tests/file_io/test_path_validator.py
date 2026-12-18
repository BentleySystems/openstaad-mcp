"""
Tests for the file I/O path validator.

RED phase — these tests define the expected behavior of
``validate_io_path`` before the implementation exists.
"""

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from openstaad_mcp.file_io.path_validator import (
    FileIOError,
    is_within_allowed_dirs,
    parse_roots_to_dirs,
    validate_io_path,
)

if sys.platform == "win32":
    import _winapi

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


@pytest.fixture
def model_dir(tmp_path: Path) -> Path:
    """Create a temporary 'model directory' with a sample CSV."""
    csv = tmp_path / "data.csv"
    csv.write_text("a,b\n1,2\n", encoding="utf-8")
    xlsx = tmp_path / "data.xlsx"
    xlsx.write_bytes(b"fake-xlsx")  # existence check only
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "nested.csv").write_text("x\n1\n", encoding="utf-8")
    return tmp_path


# ---------------------------------------------------------------------------
# Roots guard
# ---------------------------------------------------------------------------


class TestRootsGuard:
    """Rejects when no allowed directories are provided."""

    def test_empty_allowed_dirs_read(self):
        with pytest.raises(FileIOError) as exc_info:
            validate_io_path("anything.csv", [], mode="read")
        assert exc_info.value.code == "NO_ROOTS"

    def test_empty_allowed_dirs_write(self):
        with pytest.raises(FileIOError) as exc_info:
            validate_io_path("anything.csv", [], mode="write")
        assert exc_info.value.code == "NO_ROOTS"


# ---------------------------------------------------------------------------
# Resolution & containment
# ---------------------------------------------------------------------------


class TestResolutionAndContainment:
    """Resolve before containment check — critical ordering."""

    def test_path_traversal_rejected(self, model_dir: Path):
        """Path that starts with model_dir but resolves outside it."""
        evil = str(model_dir / ".." / ".." / "Windows" / "evil.csv")
        with pytest.raises(FileIOError) as exc_info:
            validate_io_path(evil, [model_dir], mode="read")
        assert exc_info.value.code == "PATH_OUTSIDE_ROOTS"

    def test_path_inside_root_accepted(self, model_dir: Path):
        path = str(model_dir / "data.csv")
        result = validate_io_path(path, [model_dir], mode="read")
        assert result == (model_dir / "data.csv").resolve()

    def test_subdirectory_accepted(self, model_dir: Path):
        path = str(model_dir / "sub" / "nested.csv")
        result = validate_io_path(path, [model_dir], mode="read")
        assert result == (model_dir / "sub" / "nested.csv").resolve()

    def test_multiple_roots_any_match(self, model_dir: Path, tmp_path: Path):
        """Path inside any of the provided roots passes."""
        other_root = tmp_path / "other"
        other_root.mkdir()
        (other_root / "file.csv").write_text("x\n", encoding="utf-8")

        result = validate_io_path(
            str(other_root / "file.csv"),
            [model_dir, other_root],
            mode="read",
        )
        assert result == (other_root / "file.csv").resolve()

    def test_outside_all_roots_rejected(self, model_dir: Path):
        outside = model_dir.parent / "outside_root"
        outside.mkdir(exist_ok=True)
        (outside / "bad.csv").write_text("x\n", encoding="utf-8")

        with pytest.raises(FileIOError) as exc_info:
            validate_io_path(str(outside / "bad.csv"), [model_dir], mode="read")
        assert exc_info.value.code == "PATH_OUTSIDE_ROOTS"


# ---------------------------------------------------------------------------
# UNC rejection
# ---------------------------------------------------------------------------


class TestUNCRejection:
    """Blocks network paths (UNC) to prevent NTLM relay."""

    @pytest.mark.parametrize(
        "path",
        [
            r"\\server\share\file.csv",
            "//server/share/file.csv",
            r"/\server\share\file.csv",
            r"\/server\share\file.csv",
            r"\\.\C:\file.csv",
            r"\??\C:\file.csv",
        ],
    )
    def test_rejected_before_resolution(self, model_dir: Path, path: str):
        with (
            patch.object(Path, "resolve", side_effect=AssertionError("Must not resolve a network or device path")),
            pytest.raises(FileIOError, match="Network or device paths are not allowed") as exc_info,
        ):
            validate_io_path(path, [model_dir], mode="read")
        assert exc_info.value.code == "UNC_REJECTED"

    def test_resolved_unc_also_rejected(self, model_dir: Path):
        with (
            patch.object(Path, "resolve", return_value=Path("//server/share/file.csv")),
            pytest.raises(FileIOError) as exc_info,
        ):
            validate_io_path(str(model_dir / "file.csv"), [model_dir], mode="read")
        assert exc_info.value.code == "UNC_REJECTED"

    def test_unc_root_skipped_before_resolution(self, model_dir: Path):
        local = model_dir / "data.csv"
        remote_root = Path("//server/share")
        with (
            patch.object(Path, "resolve", return_value=local) as resolve,
            pytest.raises(FileIOError) as exc_info,
        ):
            validate_io_path(str(local), [remote_root], mode="read")
        assert exc_info.value.code == "PATH_OUTSIDE_ROOTS"
        resolve.assert_called_once_with()


# ---------------------------------------------------------------------------
# Extension check
# ---------------------------------------------------------------------------


class TestExtensionCheck:
    """Only .csv and .xlsx are allowed."""

    @pytest.mark.parametrize("ext", [".xls", ".xlsm", ".tsv", ".txt", ".exe", ".py"])
    def test_unsupported_extension_rejected(self, model_dir: Path, ext: str):
        path = str(model_dir / f"file{ext}")
        with pytest.raises(FileIOError) as exc_info:
            validate_io_path(path, [model_dir], mode="read")
        assert exc_info.value.code == "UNSUPPORTED_FORMAT"

    def test_csv_allowed(self, model_dir: Path):
        result = validate_io_path(str(model_dir / "data.csv"), [model_dir], mode="read")
        assert result.suffix == ".csv"

    def test_xlsx_allowed(self, model_dir: Path):
        result = validate_io_path(str(model_dir / "data.xlsx"), [model_dir], mode="read")
        assert result.suffix == ".xlsx"

    def test_case_insensitive(self, model_dir: Path):
        upper = model_dir / "DATA.CSV"
        upper.write_text("a\n", encoding="utf-8")
        result = validate_io_path(str(upper), [model_dir], mode="read")
        assert result.suffix.lower() == ".csv"


# ---------------------------------------------------------------------------
# Existence checks
# ---------------------------------------------------------------------------


class TestExistenceChecks:
    """Read mode: file must exist.  Write mode: parent must exist."""

    def test_read_nonexistent_file(self, model_dir: Path):
        with pytest.raises(FileIOError) as exc_info:
            validate_io_path(str(model_dir / "missing.csv"), [model_dir], mode="read")
        assert exc_info.value.code == "FILE_NOT_FOUND"

    def test_write_nonexistent_parent(self, model_dir: Path):
        with pytest.raises(FileIOError) as exc_info:
            validate_io_path(
                str(model_dir / "no_such_dir" / "out.csv"),
                [model_dir],
                mode="write",
            )
        assert exc_info.value.code == "PARENT_DIR_MISSING"

    def test_write_existing_parent_ok(self, model_dir: Path):
        """Write to a file whose parent exists — should succeed."""
        result = validate_io_path(
            str(model_dir / "new_output.csv"),
            [model_dir],
            mode="write",
        )
        assert result.parent == model_dir.resolve()

    def test_write_to_subdirectory(self, model_dir: Path):
        result = validate_io_path(
            str(model_dir / "sub" / "new.xlsx"),
            [model_dir],
            mode="write",
        )
        assert result.parent == (model_dir / "sub").resolve()


# ---------------------------------------------------------------------------
# Null bytes
# ---------------------------------------------------------------------------


class TestNullBytes:
    def test_null_byte_rejected(self, model_dir: Path):
        with pytest.raises(FileIOError):
            validate_io_path(
                str(model_dir / "file\x00.csv"),
                [model_dir],
                mode="read",
            )


# ---------------------------------------------------------------------------
# FileIOError structure
# ---------------------------------------------------------------------------


class TestFileIOError:
    def test_has_code_and_message(self):
        err = FileIOError("TEST_CODE", "some detail")
        assert err.code == "TEST_CODE"
        assert err.message == "some detail"
        assert "TEST_CODE" in str(err)


# ---------------------------------------------------------------------------
# parse_roots_to_dirs
# ---------------------------------------------------------------------------


class _RootWithStrUri:
    """Minimal MCP Root stub whose .uri is a plain Python str."""

    def __init__(self, uri: str) -> None:
        self.uri = uri


class _FileUrlLike:
    """Mimics a Pydantic FileUrl / AnyUrl object: has __str__ but NO .decode().

    This is the shape returned by newer versions of the ``mcp`` Python library
    when a Claude Code client sends workspace roots.  The bug was that
    ``urlparse`` received this object directly and tried to call ``.decode()``
    on it (bytes branch), raising AttributeError.
    """

    def __init__(self, uri: str) -> None:
        self._uri = uri

    def __str__(self) -> str:
        return self._uri

    # Deliberately NO .decode() — that's the point of this test fixture.


class _RootWithFileUrlUri:
    """MCP Root whose .uri is a FileUrl-like object (not a plain str)."""

    def __init__(self, uri: str) -> None:
        self.uri = _FileUrlLike(uri)


class TestParseRootsToDirs:
    """parse_roots_to_dirs must handle every URI shape a real MCP client can send."""

    def test_empty_list_returns_empty(self):
        assert parse_roots_to_dirs([]) == []

    def test_plain_str_uri_posix(self):
        root = _RootWithStrUri("file:///home/user/models")
        result = parse_roots_to_dirs([root])
        assert result == [Path("/home/user/models")]

    def test_plain_str_uri_windows(self):
        """RFC 8089 Windows path: file:///C:/Users/... → C:/Users/..."""
        root = _RootWithStrUri("file:///C:/Users/user/models")
        result = parse_roots_to_dirs([root])
        assert len(result) == 1
        assert str(result[0]).startswith("C:")

    def test_fileurl_object_uri_does_not_raise(self, tmp_path: Path):
        """Regression: FileUrl objects must not trigger AttributeError from urlparse.

        Older code passed root.uri directly to urlparse().  urlparse treats any
        non-str input as bytes and calls .decode() on it — FileUrl has no
        .decode(), so it raised AttributeError.  The fix is str(uri) before
        urlparse.  This test would fail against the unfixed implementation.
        """
        root = _RootWithFileUrlUri(f"file:///{tmp_path.as_posix()}")
        # Must not raise — this was the bug triggered by Claude Code clients.
        result = parse_roots_to_dirs([root])
        assert len(result) == 1

    def test_fileurl_object_uri_resolves_correctly(self, tmp_path: Path):
        """FileUrl-typed URI must produce the same Path as a plain-str URI."""
        uri = f"file:///{tmp_path.as_posix()}"
        plain = parse_roots_to_dirs([_RootWithStrUri(uri)])
        typed = parse_roots_to_dirs([_RootWithFileUrlUri(uri)])
        assert plain == typed

    def test_non_file_scheme_skipped(self):
        root = _RootWithStrUri("https://example.com/models")
        assert parse_roots_to_dirs([root]) == []

    @pytest.mark.parametrize(
        "uri",
        ["file:////server/share", "file://server/share", "file:///%5Cserver/share"],
    )
    def test_unc_root_skipped(self, uri: str):
        assert parse_roots_to_dirs([_RootWithStrUri(uri)]) == []

    def test_mixed_schemes_only_file_included(self, tmp_path: Path):
        roots = [
            _RootWithStrUri("https://example.com/ignored"),
            _RootWithStrUri(f"file:///{tmp_path.as_posix()}"),
        ]
        result = parse_roots_to_dirs(roots)
        assert len(result) == 1

    def test_root_without_uri_attribute_uses_str(self, tmp_path: Path):
        """Roots that have no .uri fall back to str(root)."""

        class _BareRoot:
            def __str__(self) -> str:
                return f"file:///{tmp_path.as_posix()}"

        result = parse_roots_to_dirs([_BareRoot()])
        assert len(result) == 1

    def test_percent_encoded_path_decoded(self):
        """Spaces and special chars in paths must be unquoted."""
        root = _RootWithStrUri("file:///home/user/my%20models")
        result = parse_roots_to_dirs([root])
        assert "my models" in str(result[0])


# ---------------------------------------------------------------------------
# is_within_allowed_dirs (shared with the sandbox COM proxy)
# ---------------------------------------------------------------------------


class TestIsWithinAllowedDirs:
    _MODELS = (Path(r"C:\models"),)

    @pytest.mark.parametrize(
        "path",
        [r"C:\models\a.std", r"C:\models\sub\a.std", r"C:\models", r"c:\MODELS\a.std", "C:/models/a.std"],
    )
    def test_inside(self, path):
        assert is_within_allowed_dirs(path, self._MODELS)

    @pytest.mark.parametrize(
        "path",
        [r"C:\models2\a.std", r"C:\models.\a.std", r"C:\other\a.std", r"D:\models\a.std", "C:\\"],
    )
    def test_outside(self, path):
        assert not is_within_allowed_dirs(path, self._MODELS)

    def test_any_allowed_dir_matches(self):
        assert is_within_allowed_dirs(r"D:\exports\a.jpg", (Path(r"C:\models"), Path(r"D:\exports")))

    def test_no_allowed_dirs(self):
        assert not is_within_allowed_dirs(r"C:\models\a.std", ())

    def test_unc_rejected_without_resolution(self):
        with patch.object(Path, "resolve", side_effect=AssertionError("Must not resolve a network path")):
            assert not is_within_allowed_dirs("//server/share/file.std", self._MODELS)

    @pytest.mark.skipif(sys.platform != "win32", reason="junctions are Windows-only")
    def test_junction_escape_needs_the_resolved_check(self, tmp_path: Path, monkeypatch):
        allowed, outside = tmp_path / "allowed", tmp_path / "outside"
        allowed.mkdir()
        outside.mkdir()
        _winapi.CreateJunction(str(outside), str(allowed / "link"))
        escape = str(allowed / "link" / "a.std")

        assert is_within_allowed_dirs(str(allowed / "a.std"), [allowed])
        assert not is_within_allowed_dirs(escape, [allowed])
