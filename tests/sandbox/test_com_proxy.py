"""
Tests for the COM object proxy.
"""

import os
import re
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from openstaad_mcp.sandbox.com_proxy import COMProxy, _maybe_wrap, validate_file_path

if sys.platform == "win32":
    import _winapi

# Only the directories these tests use. Never add a drive root: every containment check would pass.
_ALLOWED = (
    Path(r"C:\models"),
    Path(r"C:\a"),
    Path(r"C:\exports"),
    Path(r"C:\projects"),
    Path(r"C:\Users\me\models"),
)


class FakeGeometry:
    """Simulates a pywin32 geometry sub-API."""

    _oleobj_ = "geo-dispatch"

    def GetNodeCount(self):
        return 42

    def GetNodeCoordinates(self, node_id):
        return (1.0, 2.0, 3.0)


class FakeView:
    """Simulates a pywin32 view sub-API."""

    _oleobj_ = "view-dispatch"

    def ExportView(self, directory, filename, fmt, flag):
        return True


class FakeProperty:
    """Simulates a pywin32 property sub-API."""

    _oleobj_ = "property-dispatch"

    @staticmethod
    def SetStandardProfileDBFolder(folder_path):
        return True

    @staticmethod
    def GetStandardProfileDBFolder():
        return "C:\\Sections"

    @staticmethod
    def GetStandardSectionName(section_property_id):
        return "W14X90"


class FakeCOMObj:
    """Simulates a pywin32 CDispatch object for testing."""

    _oleobj_ = "raw-dispatch"
    _ApplyTypes_ = "apply-types"
    _FlagAsMethod = "flag"
    _olerepr_ = "repr"
    _mapCachedItems_ = {}  # noqa: RUF012
    _builtMethods_ = {}  # noqa: RUF012
    _enum_ = None
    _lazydata_ = None

    def __init__(self):
        self.Geometry = FakeGeometry()
        self.View = FakeView()
        self.Property = FakeProperty()

    class _PlainSubObjectImpl:
        """Mimics openstaadpy's real sub-API shape: a plain Python instance with NO
        `_oleobj_` (e.g. `OSView`/`OSGeometry`), unlike the `View`/`Geometry` fakes above.
        """

        @staticmethod
        def ExportView(FileLocation, FileName, FileFormat, Overwrite):
            return True

        @staticmethod
        def _internal():
            return "secret"

    PlainSubObject = _PlainSubObjectImpl()

    @staticmethod
    def GetApplicationVersion():
        return "STAAD.Pro V25"

    @staticmethod
    def NewSTAADFile(fileName, lengthUnit, forceUnit):
        return True

    @staticmethod
    def OpenSTAADFile(file):
        return True

    @staticmethod
    def GetAnalysisStatus(modelPath=None):
        return {"ReturnValue": 0}

    @staticmethod
    def CloseSTAADFile():
        return True

    @staticmethod
    def SaveAs(path):
        return True

    @staticmethod
    def SetShortJobInfo(text):
        return True

    @staticmethod
    def SetInputUnits(unit):
        return True

    @staticmethod
    def GetSTAADFile():
        return "C:\\model.std"


class FakePlainSubApi:
    """Simulates an openstaadpy sub-API wrapper without pywin32 internals."""


class FakePlainOSView:
    """Plain wrapper shape used by openstaadpy.OSView."""

    def __init__(self):
        self.export_calls: list[tuple[str, str, int, bool]] = []

    def ExportView(self, directory, filename, file_format, overwrite):
        self.export_calls.append((directory, filename, file_format, overwrite))
        return True


class FakeRawDesignParams:
    """Opaque object that must never leave the sandbox unwrapped."""


class FakePlainOSDesign:
    """Plain wrapper shape used by openstaadpy.OSDesign."""

    def __init__(self):
        self.raw_design_params = FakeRawDesignParams()

    def GetMemberDesignParameters(self, design_ref_id, member_no):
        return {
            "status": 0,
            "count": 1,
            "_raw": self.raw_design_params,
            "parameters": {"FYLD": [355.0, "MPa", "Yield stress", 355.0]},
        }


class FakePlainOSProperty:
    """Plain wrapper shape used by openstaadpy.OSProperty."""

    def __init__(self):
        self.directory_calls: list[str] = []

    def SetStandardProfileDBFolder(self, folder_name):
        self.directory_calls.append(folder_name)
        return True


class FakePlainOSRoot:
    """Simulates OSRoot's plain-Python sub-API attributes."""

    def __init__(self):
        self.Geometry = FakePlainSubApi()
        self.View = FakePlainOSView()
        self.Support = FakePlainSubApi()
        self.Load = FakePlainSubApi()
        self.Property = FakePlainOSProperty()
        self.Output = FakePlainSubApi()
        self.Command = FakePlainSubApi()
        self.Table = FakePlainSubApi()
        self.Design = FakePlainOSDesign()


@pytest.fixture
def proxy():
    return COMProxy(FakeCOMObj(), _ALLOWED)


class TestBlockedInternalAttrs:
    """pywin32 internal attributes must be blocked."""

    def test_oleobj_blocked(self, proxy):
        with pytest.raises(AttributeError, match="not allowed"):
            _ = proxy._oleobj_

    def test_apply_types_blocked(self, proxy):
        with pytest.raises(AttributeError, match="not allowed"):
            _ = proxy._ApplyTypes_

    def test_flag_as_method_blocked(self, proxy):
        with pytest.raises(AttributeError, match="not allowed"):
            _ = proxy._FlagAsMethod

    def test_olerepr_blocked(self, proxy):
        with pytest.raises(AttributeError, match="not allowed"):
            _ = proxy._olerepr_

    def test_builtmethods_blocked(self, proxy):
        with pytest.raises(AttributeError, match="not allowed"):
            _ = proxy._builtMethods_

    def test_enum_blocked(self, proxy):
        with pytest.raises(AttributeError, match="not allowed"):
            _ = proxy._enum_

    def test_proxy_slot_blocked(self, proxy):
        with pytest.raises(AttributeError, match="not allowed"):
            _ = proxy._com_obj
        with pytest.raises(AttributeError, match="not allowed"):
            _ = proxy._allowed_dirs

    @pytest.mark.parametrize("name", ["_method", "_name", "_rule", "_allowed_dirs", "__class__"])
    def test_method_wrapper_internals_blocked(self, proxy, name):
        with pytest.raises(AttributeError, match="not allowed"):
            getattr(proxy.OpenSTAADFile, name)


class TestBlockedDunderAttrs:
    """COM proxy must block dunder attribute access."""

    def test_dict_blocked(self, proxy):
        with pytest.raises(AttributeError, match="not allowed"):
            _ = proxy.__dict__

    def test_subclasses_blocked(self, proxy):
        with pytest.raises(AttributeError, match="not allowed"):
            _ = proxy.__subclasses__

    def test_bases_blocked(self, proxy):
        with pytest.raises(AttributeError, match="not allowed"):
            _ = proxy.__bases__


class TestBlockedDangerousMethods:
    """File-operation COM methods are now allowed with path validation."""

    # -- NewSTAADFile ----------------------------------------------------------

    def test_new_staad_file_valid_path(self, proxy):
        assert proxy.NewSTAADFile("C:\\models\\new_model.std", 1, 0) is True

    def test_new_staad_file_wrong_extension(self, proxy):
        with pytest.raises(ValueError, match="extensions"):
            proxy.NewSTAADFile("C:\\models\\evil.exe", 1, 0)

    def test_new_staad_file_unc_path(self, proxy):
        with pytest.raises(ValueError, match="UNC"):
            proxy.NewSTAADFile("\\\\server\\share\\model.std", 1, 0)

    def test_new_staad_file_relative_path(self, proxy):
        with pytest.raises(ValueError, match="absolute"):
            proxy.NewSTAADFile("relative\\model.std", 1, 0)

    def test_new_staad_file_traversal(self, proxy):
        with pytest.raises(ValueError, match="traversal"):
            proxy.NewSTAADFile("C:\\models\\..\\..\\Windows\\model.std", 1, 0)

    def test_new_staad_file_protected_dir(self, proxy):
        with pytest.raises(ValueError, match="protected"):
            proxy.NewSTAADFile("C:\\Windows\\model.std", 1, 0)

    # -- OpenSTAADFile ---------------------------------------------------------

    def test_open_staad_file_valid_path(self, proxy):
        assert proxy.OpenSTAADFile("C:\\projects\\bridge.std") is True

    def test_open_staad_file_wrong_extension(self, proxy):
        with pytest.raises(ValueError, match="extensions"):
            proxy.OpenSTAADFile("C:\\models\\data.txt")

    def test_open_staad_file_program_files(self, proxy):
        with pytest.raises(ValueError, match="protected"):
            proxy.OpenSTAADFile("C:\\Program Files\\model.std")

    # -- CloseSTAADFile (no path arg — always allowed) -------------------------

    def test_close_staad_file_allowed(self, proxy):
        assert proxy.CloseSTAADFile() is True

    # -- Optional path argument (GetAnalysisStatus) ----------------------------

    def test_analysis_status_without_path_allowed(self, proxy):
        assert proxy.GetAnalysisStatus() == {"ReturnValue": 0}

    def test_analysis_status_explicit_none_allowed(self, proxy):
        assert proxy.GetAnalysisStatus(None) == {"ReturnValue": 0}

    def test_analysis_status_valid_path_allowed(self, proxy):
        assert proxy.GetAnalysisStatus("C:\\models\\bridge.std") == {"ReturnValue": 0}

    def test_analysis_status_keyword_path_validated(self, proxy):
        with pytest.raises(ValueError, match="extensions"):
            proxy.GetAnalysisStatus(modelPath="C:\\models\\bridge.txt")

    def test_analysis_status_protected_dir(self, proxy):
        with pytest.raises(ValueError, match="protected"):
            proxy.GetAnalysisStatus("C:\\Windows\\bridge.std")

    # -- Missing / malformed rule arguments fail closed ------------------------

    def test_open_staad_file_missing_path_argument(self, proxy):
        with pytest.raises(ValueError, match="requires a file path argument"):
            proxy.OpenSTAADFile()

    def test_open_staad_file_keyword_path_validated(self, proxy):
        with pytest.raises(ValueError, match="traversal"):
            proxy.OpenSTAADFile(file="C:\\models\\..\\..\\Windows\\model.std")

    def test_export_view_non_string_path_arguments(self, proxy):
        view = proxy.View
        with pytest.raises(ValueError, match="requires string arguments"):
            view.ExportView(1, 2, 0, 0)

    # -- ExportView (composite path: directory + filename on sub-object) ------

    def test_export_view_valid_bmp(self, proxy):
        view = proxy.View
        assert view.ExportView("C:\\exports", "view.bmp", 0, 0) is True

    def test_export_view_valid_jpg(self, proxy):
        view = proxy.View
        assert view.ExportView("C:\\exports", "view.jpg", 1, 0) is True

    def test_export_view_valid_jpeg(self, proxy):
        view = proxy.View
        assert view.ExportView("C:\\exports", "view.jpeg", 1, 0) is True

    def test_export_view_valid_tga(self, proxy):
        view = proxy.View
        assert view.ExportView("C:\\exports", "view.tga", 2, 0) is True

    def test_export_view_valid_tif(self, proxy):
        view = proxy.View
        assert view.ExportView("C:\\exports", "view.tif", 3, 0) is True

    def test_export_view_valid_tiff(self, proxy):
        view = proxy.View
        assert view.ExportView("C:\\exports", "view.tiff", 3, 0) is True

    def test_export_view_bare_filename_allowed(self, proxy):
        # A bare filename (no extension) is the normal, correct usage — openstaadpy's
        # ExportView strips any caller-supplied extension anyway before calling COM.
        view = proxy.View
        assert view.ExportView("C:\\exports", "view", 1, 0) is True

    def test_export_view_extension_mismatches_format(self, proxy):
        # A .jpg filename with FileFormat=3 (tif) must be rejected as a mismatch, not
        # silently accepted just because .jpg is a generally-valid ExportView extension.
        view = proxy.View
        with pytest.raises(ValueError, match="extensions"):
            view.ExportView("C:\\exports", "view.jpg", 3, 0)

    def test_export_view_unknown_format_falls_back_to_any_allowed_extension(self, proxy):
        # An unrecognised FileFormat code falls back to the general allowed-extensions set.
        view = proxy.View
        assert view.ExportView("C:\\exports", "view.tga", 99, 0) is True

    def test_export_view_png_now_rejected(self, proxy):
        """PNG was never a real ExportView format — must be rejected, not accepted."""
        view = proxy.View
        with pytest.raises(ValueError, match="extensions"):
            view.ExportView("C:\\exports", "view.png", 1, 0)

    def test_export_view_emf_now_rejected(self, proxy):
        view = proxy.View
        with pytest.raises(ValueError, match="extensions"):
            view.ExportView("C:\\exports", "view.emf", 1, 0)

    def test_export_view_wmf_now_rejected(self, proxy):
        view = proxy.View
        with pytest.raises(ValueError, match="extensions"):
            view.ExportView("C:\\exports", "view.wmf", 1, 0)

    def test_export_view_wrong_extension(self, proxy):
        view = proxy.View
        with pytest.raises(ValueError, match="extensions"):
            view.ExportView("C:\\exports", "view.exe", 1, 0)

    def test_export_view_unc_dir(self, proxy):
        view = proxy.View
        with pytest.raises(ValueError, match="UNC"):
            view.ExportView("\\\\server\\share", "view.bmp", 0, 0)

    def test_export_view_protected_dir(self, proxy):
        view = proxy.View
        with pytest.raises(ValueError, match="protected"):
            view.ExportView("C:\\Windows", "view.bmp", 0, 0)

    def test_export_view_traversal_in_dir(self, proxy):
        view = proxy.View
        with pytest.raises(ValueError, match="traversal"):
            view.ExportView("C:\\exports\\..\\..\\Windows", "view.bmp", 0, 0)

    def test_export_view_traversal_in_filename(self, proxy):
        view = proxy.View
        with pytest.raises(ValueError, match="traversal"):
            view.ExportView("C:\\exports", "..\\..\\Windows\\view.bmp", 0, 0)

    def test_export_view_null_byte_in_filename(self, proxy):
        view = proxy.View
        with pytest.raises(ValueError, match="Null bytes"):
            view.ExportView("C:\\exports", "view.bmp\x00.exe", 1, 0)

    # -- Regression: plain (non-COM) sub-objects must ALSO be validated -------

    def test_plain_sub_object_export_view_still_validated(self, proxy):
        """openstaadpy sub-API objects (OSView, OSGeometry, ...) are plain Python
        instances with no `_oleobj_` — they must still be wrapped and validated,
        not bypass the sandbox entirely.
        """
        plain = proxy.PlainSubObject
        with pytest.raises(ValueError, match="extensions"):
            plain.ExportView("C:\\exports", "view.exe", 0, 0)
        assert plain.ExportView("C:\\exports", "view.bmp", 0, 0) is True

    def test_plain_sub_object_internal_attr_blocked(self, proxy):
        plain = proxy.PlainSubObject
        with pytest.raises(AttributeError, match="not allowed"):
            _ = plain._internal


class TestDenyByDefaultScan:
    """Security Report 2121043: methods with no explicit rule were forwarded unvalidated.

    `SaveAs` is deliberately absent from COM_METHOD_RULES here — it stands in for any
    path-accepting COM method that has not been enumerated yet.
    """

    def test_unlisted_method_rejects_traversal(self, proxy):
        with pytest.raises(ValueError, match="traversal"):
            proxy.SaveAs("C:\\Users\\victim\\models\\..\\..\\..\\Windows\\System32\\drivers\\etc")

    def test_unlisted_method_rejects_protected_dir(self, proxy):
        with pytest.raises(ValueError, match="protected"):
            proxy.SaveAs("C:\\Windows\\System32\\payload.std")

    def test_unlisted_method_rejects_unc(self, proxy):
        with pytest.raises(ValueError, match="UNC"):
            proxy.SaveAs("\\\\attacker\\share\\payload.std")

    def test_unlisted_method_rejects_env_var(self, proxy):
        with pytest.raises(ValueError, match="Environment variables"):
            proxy.SaveAs("%WINDIR%\\System32\\payload.std")

    def test_unlisted_method_rejects_short_name(self, proxy):
        with pytest.raises(ValueError, match="short names"):
            proxy.SaveAs("C:\\PROGRA~1\\payload.std")

    def test_unlisted_method_rejects_rooted_path_without_drive(self, proxy):
        with pytest.raises(ValueError, match="absolute"):
            proxy.SaveAs("\\models\\payload.std")

    def test_unlisted_method_rejects_null_byte(self, proxy):
        with pytest.raises(ValueError, match="Null bytes"):
            proxy.SaveAs("C:\\models\\payload.std\x00.exe")

    def test_unlisted_method_rejects_traversal_in_keyword_arg(self, proxy):
        with pytest.raises(ValueError, match="traversal"):
            proxy.SaveAs(path="C:\\models\\..\\..\\Windows\\payload.std")

    def test_unlisted_method_allows_ordinary_path(self, proxy):
        assert proxy.SaveAs("C:\\models\\report.pdf") is True

    def test_unlisted_method_rejects_drive_root_outside_allowed_dirs(self, proxy):
        with pytest.raises(ValueError, match="outside the allowed directories"):
            proxy.SaveAs("C:\\")

    def test_unlisted_method_allows_drive_root_when_it_is_an_allowed_dir(self):
        drive_root_proxy = COMProxy(FakeCOMObj(), (Path("C:\\"),))
        assert drive_root_proxy.SaveAs("C:\\") is True


class TestNonPathArgumentsAllowed:
    """The scan must not reject ordinary STAAD strings that merely resemble paths."""

    def test_unit_string_with_slash_allowed(self, proxy):
        assert proxy.SetInputUnits("kN/m2") is True

    def test_free_text_with_backslash_allowed(self, proxy):
        assert proxy.SetShortJobInfo("ACME\\Engineering") is True

    def test_free_text_with_percent_allowed(self, proxy):
        assert proxy.SetShortJobInfo("50% design capacity") is True

    def test_free_text_with_ellipsis_allowed(self, proxy):
        assert proxy.SetShortJobInfo("Phase 2... pending review") is True

    def test_section_name_with_tilde_digit_allowed(self, proxy):
        assert proxy.SetShortJobInfo("W14~1") is True

    def test_colon_prefixed_text_allowed(self, proxy):
        assert proxy.SetShortJobInfo("E: 29000 ksi") is True

    def test_integer_args_ignored(self, proxy):
        assert proxy.NewSTAADFile("C:\\models\\new_model.std", 1, 0) is True


class TestDeniedMethods:
    """Config-mutating COM methods with no sandbox use case are denied outright."""

    def test_set_standard_profile_db_folder_denied(self, proxy):
        prop = proxy.Property
        with pytest.raises(AttributeError, match="not allowed in the sandbox"):
            prop.SetStandardProfileDBFolder("C:\\Sections")

    def test_set_standard_profile_db_folder_denied_for_valid_looking_path(self, proxy):
        prop = proxy.Property
        with pytest.raises(AttributeError, match="not allowed in the sandbox"):
            prop.SetStandardProfileDBFolder("C:\\Users\\me\\Sections")

    def test_profile_db_getter_still_allowed(self, proxy):
        prop = proxy.Property
        assert prop.GetStandardProfileDBFolder() == "C:\\Sections"

    def test_other_property_methods_still_allowed(self, proxy):
        prop = proxy.Property
        assert prop.GetStandardSectionName(1) == "W14X90"


class RecordingApi:
    """Native stand-in whose every method call is recorded, so a forwarded call is detectable."""

    def __init__(self, calls: list[tuple[str, tuple]]):
        self.calls = calls

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)

        def method(*args, **kwargs):
            self.calls.append((name, args + tuple(kwargs.values())))
            return True

        return method


class RecordingRoot(RecordingApi):
    def __init__(self):
        super().__init__([])
        self.Geometry = RecordingApi(self.calls)
        self.View = RecordingApi(self.calls)

    def GetSubApis(self):
        return [RecordingApi(self.calls)], {"sub": RecordingApi(self.calls)}


_PROJECT = Path(r"C:\Users\me\Documents\Project")
_OTHER_CLIENT = r"C:\Users\me\Documents\OtherClient"
_STARTUP = r"C:\Users\me\AppData\Roaming\Microsoft\Windows\Start Menu\Programs\Startup"
_MODELS = (Path(r"C:\models"),)
_OUTSIDE = "outside the allowed directories"
_NO_DIRS = "no allowed directories are configured"


class TestAllowedDirsContainment:
    """File paths passed to COM methods must stay inside the allowed directories."""

    @pytest.fixture
    def root(self):
        return RecordingRoot()

    @pytest.fixture
    def models_proxy(self, root):
        return COMProxy(root, _MODELS)

    @pytest.mark.parametrize(
        "call",
        [
            lambda p: p.OpenSTAADFile(rf"{_OTHER_CLIENT}\confidential.std"),
            lambda p: p.SaveAs(rf"{_OTHER_CLIENT}\overwritten.std"),
            lambda p: p.View.ExportView(_STARTUP, "update.png", 3, 0),
        ],
        ids=["OpenSTAADFile", "SaveAs", "ExportView"],
    )
    def test_reporter_proof_of_concept_rejected(self, root, call):
        with pytest.raises(ValueError, match=_OUTSIDE):
            call(COMProxy(root, (_PROJECT,)))
        assert root.calls == []

    def test_rejection_message_names_path_and_allowed_dirs(self, root):
        with pytest.raises(ValueError) as exc_info:
            COMProxy(root, (_PROJECT,)).OpenSTAADFile(rf"{_OTHER_CLIENT}\confidential.std")
        assert str(exc_info.value) == (
            rf"'OpenSTAADFile' cannot access '{_OTHER_CLIENT}\confidential.std': "
            rf"it is outside the allowed directories: {_PROJECT}"
        )

    @pytest.mark.parametrize(
        "call",
        [
            lambda p: p.OpenSTAADFile(r"C:\models\bridge.std"),
            lambda p: p.SaveAs(r"C:\models\sub\copy.std"),
            lambda p: p.View.ExportView(r"C:\models", "a.jpg", 1, True),
            lambda p: p.OpenSTAADFile(r"c:\MODELS\a.std"),
            lambda p: p.OpenSTAADFile("C:/models/a.std"),
        ],
        ids=["inside", "nested", "allowed-dir-itself", "case-variant", "forward-slashes"],
    )
    def test_paths_inside_allowed_dirs_accepted(self, root, models_proxy, call):
        assert call(models_proxy) is True
        assert len(root.calls) == 1

    def test_any_allowed_dir_matches(self, root):
        proxy = COMProxy(root, (Path(r"C:\models"), Path(r"D:\exports")))
        assert proxy.SaveAs(r"D:\exports\a.std") is True

    @pytest.mark.parametrize(
        "call",
        [
            lambda p: p.OpenSTAADFile(r"C:\models2\a.std"),
            lambda p: p.OpenSTAADFile(r"C:\models.\a.std"),
            lambda p: p.OpenSTAADFile(r"D:\models\a.std"),
            lambda p: p.OpenSTAADFile(file=r"C:\other\a.std"),
            lambda p: p.GetAnalysisStatus(modelPath=r"C:\other\a.std"),
            lambda p: p.SaveAs(r"C:\other\a.std"),
            lambda p: p.SaveAs(path=r"C:\other\a.std"),
            lambda p: p.View.ExportView(r"C:\other", "a.jpg", 1, True),
            lambda p: p.View.ExportView(r"C:\models", r"C:\other\a.jpg", 1, True),
        ],
        ids=[
            "sibling-prefix",
            "trailing-dot",
            "other-drive",
            "keyword",
            "optional-keyword",
            "unlisted-method",
            "unlisted-method-keyword",
            "export-view-directory",
            "export-view-joined-path",
        ],
    )
    def test_paths_outside_allowed_dirs_rejected(self, root, models_proxy, call):
        with pytest.raises(ValueError, match=_OUTSIDE):
            call(models_proxy)
        assert root.calls == []

    @pytest.mark.parametrize(
        "call",
        [
            lambda p: p.OpenSTAADFile(r"C:\models\a.std"),
            lambda p: p.NewSTAADFile(r"C:\models\a.std", 1, 0),
            lambda p: p.GetAnalysisStatus(r"C:\models\a.std"),
            lambda p: p.SaveAs(r"C:\models\a.std"),
            lambda p: p.View.ExportView(r"C:\models", "a.jpg", 1, True),
        ],
        ids=["OpenSTAADFile", "NewSTAADFile", "GetAnalysisStatus", "SaveAs", "ExportView"],
    )
    def test_empty_allowed_dirs_rejects_every_path(self, root, call):
        with pytest.raises(ValueError, match=_NO_DIRS):
            call(COMProxy(root, ()))
        assert root.calls == []

    def test_empty_allowed_dirs_allows_calls_without_paths(self, root):
        proxy = COMProxy(root, ())
        assert proxy.GetSTAADFile() is True
        assert proxy.GetAnalysisStatus() is True
        assert proxy.Geometry.GetNodeCount() is True
        assert proxy.SetInputUnits("kN/m2") is True
        assert [name for name, _ in root.calls] == [
            "GetSTAADFile",
            "GetAnalysisStatus",
            "GetNodeCount",
            "SetInputUnits",
        ]

    def test_sub_api_keeps_allowed_dirs(self, root, models_proxy):
        geometry = models_proxy.Geometry
        with pytest.raises(ValueError, match=_OUTSIDE):
            geometry.X(r"C:\other\a.std")
        assert geometry.X(r"C:\models\a.std") is True
        assert root.calls == [("X", (r"C:\models\a.std",))]

    def test_items_of_returned_containers_keep_allowed_dirs(self, root, models_proxy):
        listed, mapped = models_proxy.GetSubApis()
        for sub_api in (listed[0], mapped["sub"]):
            with pytest.raises(ValueError, match=_OUTSIDE):
                sub_api.X(r"C:\other\a.std")
        assert root.calls == []

    @pytest.mark.skipif(os.name != "nt", reason="junctions are Windows-only")
    def test_junction_inside_allowed_dir_pointing_outside_rejected(self, root, tmp_path):
        allowed, outside = tmp_path / "allowed", tmp_path / "outside"
        allowed.mkdir()
        outside.mkdir()
        _winapi.CreateJunction(str(outside), str(allowed / "link"))
        proxy = COMProxy(root, (allowed,))

        assert proxy.OpenSTAADFile(str(allowed / "real.std")) is True
        with pytest.raises(ValueError, match=_OUTSIDE):
            proxy.OpenSTAADFile(str(allowed / "link" / "a.std"))
        assert root.calls == [("OpenSTAADFile", (str(allowed / "real.std"),))]

    def test_validate_file_path_requires_allowed_dirs(self):
        with pytest.raises(TypeError, match="allowed_dirs"):
            validate_file_path(r"C:\models\a.std", allowed_extensions=frozenset({".std"}), method_name="Test")  # pyright: ignore[reportCallIssue]


class TestValidateFilePathUnit:
    """Direct unit tests for the validate_file_path function."""

    def test_empty_string_rejected(self):
        with pytest.raises(ValueError, match="non-empty"):
            validate_file_path("", allowed_extensions=frozenset({".std"}), method_name="Test", allowed_dirs=_ALLOWED)

    def test_non_string_rejected(self):
        with pytest.raises(ValueError, match="non-empty"):
            validate_file_path(123, allowed_extensions=frozenset({".std"}), method_name="Test", allowed_dirs=_ALLOWED)  # pyright: ignore[reportArgumentType]

    def test_unc_rejected(self):
        with pytest.raises(ValueError, match="UNC"):
            validate_file_path(
                "\\\\host\\share\\f.std",
                allowed_extensions=frozenset({".std"}),
                method_name="Test",
                allowed_dirs=_ALLOWED,
            )

    def test_unc_forward_slash_rejected(self):
        with pytest.raises(ValueError, match="UNC"):
            validate_file_path(
                "//host/share/f.std", allowed_extensions=frozenset({".std"}), method_name="Test", allowed_dirs=_ALLOWED
            )

    def test_unc_device_path_rejected(self):
        with pytest.raises(ValueError, match="UNC"):
            validate_file_path(
                "\\\\?\\UNC\\host\\share\\f.std",
                allowed_extensions=frozenset({".std"}),
                method_name="Test",
                allowed_dirs=_ALLOWED,
            )

    def test_relative_rejected(self):
        with pytest.raises(ValueError, match="absolute"):
            validate_file_path(
                "models\\f.std", allowed_extensions=frozenset({".std"}), method_name="Test", allowed_dirs=_ALLOWED
            )

    def test_traversal_rejected(self):
        with pytest.raises(ValueError, match="traversal"):
            validate_file_path(
                "C:\\a\\..\\..\\Windows\\f.std",
                allowed_extensions=frozenset({".std"}),
                method_name="Test",
                allowed_dirs=_ALLOWED,
            )

    def test_wrong_extension_rejected(self):
        with pytest.raises(ValueError, match="extensions"):
            validate_file_path(
                "C:\\a\\f.exe", allowed_extensions=frozenset({".std"}), method_name="Test", allowed_dirs=_ALLOWED
            )

    def test_no_extension_rejected(self):
        with pytest.raises(ValueError, match="extensions"):
            validate_file_path(
                "C:\\a\\noext", allowed_extensions=frozenset({".std"}), method_name="Test", allowed_dirs=_ALLOWED
            )

    def test_protected_windows(self):
        with pytest.raises(ValueError, match="protected"):
            validate_file_path(
                "C:\\Windows\\f.std", allowed_extensions=frozenset({".std"}), method_name="Test", allowed_dirs=_ALLOWED
            )

    def test_protected_program_files(self):
        with pytest.raises(ValueError, match="protected"):
            validate_file_path(
                "C:\\Program Files\\app\\f.std",
                allowed_extensions=frozenset({".std"}),
                method_name="Test",
                allowed_dirs=_ALLOWED,
            )

    def test_protected_program_files_x86(self):
        with pytest.raises(ValueError, match="protected"):
            validate_file_path(
                "C:\\Program Files (x86)\\app\\f.std",
                allowed_extensions=frozenset({".std"}),
                method_name="Test",
                allowed_dirs=_ALLOWED,
            )

    def test_valid_path_passes(self):
        # Should not raise
        validate_file_path(
            "C:\\Users\\me\\models\\test.std",
            allowed_extensions=frozenset({".std"}),
            method_name="Test",
            allowed_dirs=_ALLOWED,
        )

    def test_case_insensitive_extension(self):
        # .STD should also pass
        validate_file_path(
            "C:\\models\\TEST.STD", allowed_extensions=frozenset({".std"}), method_name="Test", allowed_dirs=_ALLOWED
        )

    def test_case_insensitive_protected_dir(self):
        with pytest.raises(ValueError, match="protected"):
            validate_file_path(
                "C:\\WINDOWS\\f.std", allowed_extensions=frozenset({".std"}), method_name="Test", allowed_dirs=_ALLOWED
            )

    def test_null_byte_rejected(self):
        with pytest.raises(ValueError, match="Null bytes"):
            validate_file_path(
                "C:\\models\\safe.std\x00.exe",
                allowed_extensions=frozenset({".std"}),
                method_name="Test",
                allowed_dirs=_ALLOWED,
            )

    def test_forward_slash_traversal_rejected(self):
        with pytest.raises(ValueError, match="traversal"):
            validate_file_path(
                "C:/models/../../Windows/f.std",
                allowed_extensions=frozenset({".std"}),
                method_name="Test",
                allowed_dirs=_ALLOWED,
            )

    def test_trailing_spaces_in_extension(self):
        # Windows strips trailing spaces; "file.std   " becomes "file.std" — must not bypass checks
        with pytest.raises(ValueError, match="extensions"):
            validate_file_path(
                "C:\\models\\file.exe ",
                allowed_extensions=frozenset({".std"}),
                method_name="Test",
                allowed_dirs=_ALLOWED,
            )

    def test_trailing_dot_rejected(self):
        # "file.std." → os.path.splitext yields extension ".", which is not in the allowlist
        with pytest.raises(ValueError, match="extensions"):
            validate_file_path(
                "C:\\models\\file.std.",
                allowed_extensions=frozenset({".std"}),
                method_name="Test",
                allowed_dirs=_ALLOWED,
            )

    def test_mixed_case_extension_std(self):
        # .Std (mixed case) should pass
        validate_file_path(
            "C:\\models\\test.Std", allowed_extensions=frozenset({".std"}), method_name="Test", allowed_dirs=_ALLOWED
        )

    def test_trailing_dot_directory_does_not_bypass_protected_dir(self):
        # Windows trims the trailing dot, so this resolves into the real C:\Windows.
        with pytest.raises(ValueError, match="protected"):
            validate_file_path(
                "C:\\Windows.\\f.std", allowed_extensions=frozenset({".std"}), method_name="Test", allowed_dirs=_ALLOWED
            )

    def test_trailing_space_directory_does_not_bypass_protected_dir(self):
        with pytest.raises(ValueError, match="protected"):
            validate_file_path(
                "C:\\Windows \\f.std", allowed_extensions=frozenset({".std"}), method_name="Test", allowed_dirs=_ALLOWED
            )

    def test_short_name_rejected(self):
        with pytest.raises(ValueError, match="short names"):
            validate_file_path(
                "C:\\PROGRA~1\\f.std", allowed_extensions=frozenset({".std"}), method_name="Test", allowed_dirs=_ALLOWED
            )

    def test_environment_variable_rejected(self):
        with pytest.raises(ValueError, match="Environment variables"):
            validate_file_path(
                "%WINDIR%\\f.std", allowed_extensions=frozenset({".std"}), method_name="Test", allowed_dirs=_ALLOWED
            )

    def test_drive_relative_path_rejected(self):
        # "C:models\f.std" is relative to the drive's current directory, not absolute.
        with pytest.raises(ValueError, match="absolute"):
            validate_file_path(
                "C:models\\f.std", allowed_extensions=frozenset({".std"}), method_name="Test", allowed_dirs=_ALLOWED
            )

    def test_rooted_path_without_drive_rejected(self):
        with pytest.raises(ValueError, match="absolute"):
            validate_file_path(
                "\\models\\f.std", allowed_extensions=frozenset({".std"}), method_name="Test", allowed_dirs=_ALLOWED
            )

    def test_forward_slash_absolute_path_passes(self):
        validate_file_path(
            "C:/models/test.std", allowed_extensions=frozenset({".std"}), method_name="Test", allowed_dirs=_ALLOWED
        )

    def test_extension_optional_allows_bare_name(self):
        validate_file_path(
            "C:\\exports\\view",
            allowed_extensions=frozenset({".bmp"}),
            method_name="Test",
            allowed_dirs=_ALLOWED,
            extension_optional=True,
        )

    def test_whitespace_only_rejected(self):
        with pytest.raises(ValueError, match="non-empty"):
            validate_file_path("   ", allowed_extensions=frozenset({".std"}), method_name="Test", allowed_dirs=_ALLOWED)


class TestUNCPathBlocking:
    """UNC paths in method arguments must be blocked."""

    def test_unc_path_in_string_arg(self, proxy):
        _ = proxy.GetSTAADFile  # safe method
        # But if we had a method that accepts a string, UNC should be blocked
        # Let's test via a safe getter that doesn't need args
        result = proxy.GetApplicationVersion()
        assert result == "STAAD.Pro V25"

    def test_forward_slash_unc_blocked_on_validated_method(self, proxy):
        with pytest.raises(ValueError, match="UNC"):
            proxy.OpenSTAADFile("//server/share/model.std")

    def test_device_path_unc_blocked_on_validated_method(self, proxy):
        with pytest.raises(ValueError, match="UNC"):
            proxy.OpenSTAADFile("\\\\?\\UNC\\server\\share\\model.std")

    @pytest.mark.parametrize("path", [r"/\server\share\model.std", r"\/server\share\model.std"])
    def test_mixed_separator_unc_rejected_before_resolution(self, proxy, path: str):
        with (
            patch.object(Path, "resolve", side_effect=AssertionError("Must not resolve a network path")),
            pytest.raises(ValueError, match="UNC"),
        ):
            proxy.OpenSTAADFile(path)


class TestAllowedAccess:
    """Safe COM methods must still work through the proxy."""

    def test_get_version(self, proxy):
        assert proxy.GetApplicationVersion() == "STAAD.Pro V25"

    def test_get_staad_file(self, proxy):
        assert proxy.GetSTAADFile() == "C:\\model.std"

    def test_geometry_node_count(self, proxy):
        geo = proxy.Geometry
        assert geo.GetNodeCount() == 42

    def test_geometry_coordinates(self, proxy):
        geo = proxy.Geometry
        assert geo.GetNodeCoordinates(1) == (1.0, 2.0, 3.0)


class TestPlainOpenSTAADPySubApiWrapping:
    """Prevent unwrapped plain-Python openstaadpy wrappers from escaping."""

    @pytest.fixture
    def plain_root(self):
        return FakePlainOSRoot()

    @pytest.fixture
    def plain_proxy(self, plain_root):
        return COMProxy(plain_root, _ALLOWED)

    @pytest.mark.parametrize(
        "sub_api_name",
        ("Geometry", "View", "Support", "Load", "Property", "Output", "Command", "Table", "Design"),
    )
    def test_plain_sub_api_is_recursively_wrapped(self, plain_proxy, sub_api_name):
        assert isinstance(getattr(plain_proxy, sub_api_name), COMProxy)

    def test_plain_view_export_validates_before_raw_method_is_called(self, plain_root, plain_proxy):
        with pytest.raises(ValueError, match="traversal"):
            plain_proxy.View.ExportView(
                "C:\\exports\\..\\..\\Windows\\System32",
                "definitely-not-an-image.scr",
                0,
                True,
            )

        assert plain_root.View.export_calls == []

    def test_plain_design_result_wraps_nested_raw_com_object(self, plain_root, plain_proxy):
        design_params = plain_proxy.Design.GetMemberDesignParameters(1, 1)

        assert design_params["status"] == 0
        assert design_params["parameters"]["FYLD"][0] == 355.0
        assert isinstance(design_params["_raw"], COMProxy)
        assert design_params["_raw"] is not plain_root.Design.raw_design_params

    @pytest.mark.parametrize("container", [list, tuple, set, frozenset, dict.fromkeys])
    def test_opaque_items_in_returned_containers_are_wrapped(self, container):
        wrapped = _maybe_wrap(container([FakeRawDesignParams()]), _ALLOWED)

        assert all(isinstance(item, COMProxy) for item in wrapped)

    def test_plain_property_database_folder_setter_is_not_exposed(self, plain_root, plain_proxy):
        with pytest.raises(AttributeError, match="not allowed"):
            plain_proxy.Property.SetStandardProfileDBFolder("C:\\profiles")

        assert plain_root.Property.directory_calls == []


class TestImmutability:
    """Proxy must be read-only."""

    def test_setattr_blocked(self, proxy):
        with pytest.raises(AttributeError, match="cannot set"):
            proxy.evil = "payload"

    def test_delattr_blocked(self, proxy):
        with pytest.raises(AttributeError, match="cannot delete"):
            del proxy.GetSTAADFile

    def test_method_wrapper_setattr_blocked(self, proxy):
        method = proxy.OpenSTAADFile
        with pytest.raises(AttributeError, match="cannot set"):
            method._rule = None

    def test_method_wrapper_delattr_blocked(self, proxy):
        method = proxy.OpenSTAADFile
        with pytest.raises(AttributeError, match="cannot delete"):
            del method._rule


class TestRepr:
    def test_repr(self, proxy):
        assert "sandbox COM proxy" in repr(proxy)

    def test_method_repr(self, proxy):
        assert repr(proxy.OpenSTAADFile) == "<sandbox COM method 'OpenSTAADFile'>"


class com_error(Exception):
    """Stand-in for pywintypes.com_error."""


class NativeError(Exception):
    """Product exception type that must not reach sandbox code."""


class UnprintableError(Exception):
    def __str__(self):
        raise RuntimeError("no message")


class FakeNativeApi:
    """Native object whose methods fail in the ways real COM and openstaadpy code does."""

    def __init__(self):
        self.Geometry = FakeGeometry()

    def ReadMissing(self):
        return self.missing  # pyright: ignore[reportAttributeAccessIssue]

    def RaiseComError(self):
        raise com_error(-2147352567, "Exception occurred.", (0, "STAAD", "boom", None, 0, -1), None)

    def RaiseNativeWithRawArg(self):
        raise NativeError(self)

    def RaiseKeyErrorWithRawArg(self):
        raise KeyError(self)

    def RaisePlainValueError(self):
        raise ValueError("bad value", 3)

    def RaiseUnicodeDecodeError(self):
        return b"\xff".decode("utf-8")

    def RaiseUnprintable(self):
        raise UnprintableError(self)


class TestExceptionBoundary:
    """Exceptions leaving a proxy must not carry native objects or native exception types."""

    @pytest.fixture
    def native(self):
        return FakeNativeApi()

    @pytest.fixture
    def native_proxy(self, native):
        return COMProxy(native, _ALLOWED)

    @staticmethod
    def _raise(action):
        try:
            action()
        except Exception as exc:
            error = exc
        else:
            pytest.fail("expected the proxy to raise")
        assert error.__context__ is None
        assert error.__cause__ is None
        return error

    def test_missing_root_attribute_obj_is_proxy(self, native_proxy):
        error = self._raise(lambda: native_proxy.DoesNotExist)
        assert type(error) is AttributeError
        assert error.obj is native_proxy

    def test_missing_sub_api_attribute_obj_is_proxy(self, native_proxy):
        geometry = native_proxy.Geometry
        error = self._raise(lambda: geometry.Missing)
        assert type(error) is AttributeError
        assert error.obj is geometry

    def test_missing_method_wrapper_attribute_obj_is_wrapper(self, native_proxy):
        method = native_proxy.ReadMissing
        error = self._raise(lambda: method.Missing)
        assert type(error) is AttributeError
        assert error.obj is method

    def test_method_reading_missing_attribute_has_no_obj(self, native, native_proxy):
        error = self._raise(native_proxy.ReadMissing)
        assert type(error) is AttributeError
        assert error.obj is None
        assert error.obj is not native

    def test_com_error_becomes_plain_exception(self, native_proxy):
        error = self._raise(native_proxy.RaiseComError)
        assert type(error) is Exception
        assert error.args == (
            "com_error: (-2147352567, 'Exception occurred.', (0, 'STAAD', 'boom', None, 0, -1), None)",
        )

    def test_product_exception_args_become_plain_text(self, native_proxy):
        error = self._raise(native_proxy.RaiseNativeWithRawArg)
        assert type(error) is Exception
        assert len(error.args) == 1
        assert type(error.args[0]) is str
        assert error.args[0].startswith("NativeError: <")

    def test_builtin_exception_with_raw_arg_keeps_type_but_not_arg(self, native_proxy):
        error = self._raise(native_proxy.RaiseKeyErrorWithRawArg)
        assert type(error) is KeyError
        assert len(error.args) == 1
        assert type(error.args[0]) is str

    def test_builtin_exception_with_plain_args_is_copied_as_is(self, native_proxy):
        error = self._raise(native_proxy.RaisePlainValueError)
        assert type(error) is ValueError
        assert error.args == ("bad value", 3)

    def test_unicode_error_uses_base_type(self, native_proxy):
        error = self._raise(native_proxy.RaiseUnicodeDecodeError)
        assert type(error) is UnicodeError
        assert error.args[0].startswith("UnicodeDecodeError: ")

    def test_unprintable_message_is_replaced(self, native_proxy):
        error = self._raise(native_proxy.RaiseUnprintable)
        assert type(error) is Exception
        assert error.args == ("UnprintableError: <unprintable message>",)

    @pytest.mark.parametrize(
        ("call", "kind", "match"),
        [
            (lambda p: p.SaveAs("C:\\Windows\\payload.std"), ValueError, "protected system directory"),
            (lambda p: p.SaveAs("C:\\other\\payload.std"), ValueError, "outside the allowed directories"),
            (lambda p: p.OpenSTAADFile("C:\\models\\a.txt"), ValueError, "only allows files with extensions"),
            (lambda p: p.Property.SetStandardProfileDBFolder("C:\\x"), AttributeError, "not allowed in the sandbox"),
            (lambda p: p._com_obj, AttributeError, "not allowed on COM objects"),
            (lambda p: p.OpenSTAADFile._rule, AttributeError, "not allowed on COM methods"),
        ],
    )
    def test_sandbox_errors_keep_type_and_message(self, proxy, call, kind, match):
        error = self._raise(lambda: call(proxy))
        assert type(error) is kind
        assert re.search(match, str(error))
