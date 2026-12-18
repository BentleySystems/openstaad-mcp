"""
---------------------------------------------------------------------------------------------
Copyright (c) Bentley Systems, Incorporated. All rights reserved.
See LICENSE.md in the project root for license terms and full copyright notice.
---------------------------------------------------------------------------------------------

Tests for InstanceRegistry, get_active_instances, and connect_and_run.
"""

from __future__ import annotations

import asyncio
import json
import sys
import threading
from pathlib import Path
from typing import Any, ClassVar
from unittest.mock import MagicMock, patch

import pytest
from mcp.types import TextContent

from openstaad_mcp.connection import InstanceRegistry, StaadInstance, connect_and_run
from openstaad_mcp.server import create_mcp_server


def _text(result: Any) -> str:
    """Return the text of the first content block of an MCP tool result."""
    content = result.content[0]
    assert isinstance(content, TextContent)
    return content.text


# ---------------------------------------------------------------------------
# get_active_instances — ROT enumeration (mocked COM layer)
# ---------------------------------------------------------------------------


def _make_moniker(display_name: str, pid: int = 1234, version: str = "22.12") -> tuple[MagicMock, MagicMock]:
    """Build a minimal mock IMoniker that behaves like a STAAD FileMoniker."""
    staad_obj = MagicMock()
    staad_obj.GetProcessId = pid
    staad_obj.GetApplicationVersion = version

    moniker = MagicMock()
    moniker.GetDisplayName.return_value = display_name
    moniker.BindToObject.return_value = MagicMock()  # IDispatch
    return moniker, staad_obj


class TestGetActiveInstances:
    def _patch_pythoncom(self, monikers: list[tuple[str, int, str]]):
        """Return a context-manager that patches the module-level pythoncom/win32com mocks."""
        pythoncom_mock = MagicMock()
        win32com_mock = MagicMock()

        moniker_objs = []
        staad_objs = []
        for display_name, pid, version in monikers:
            m, s = _make_moniker(display_name, pid, version)
            moniker_objs.append(m)
            staad_objs.append(s)

        # IEnumMoniker.Next yields one moniker at a time then []
        calls = iter([[m] for m in moniker_objs] + [[]])
        enum = MagicMock()
        enum.Next.side_effect = lambda n: next(calls)

        rot = MagicMock()
        rot.EnumRunning.return_value = enum

        pythoncom_mock.GetRunningObjectTable.return_value = rot
        pythoncom_mock.CreateBindCtx.return_value = MagicMock()
        pythoncom_mock.IID_IDispatch = object()

        # win32com.client.Dispatch returns the matching staad object per call
        dispatch_calls = iter(staad_objs)
        win32com_mock.client.Dispatch.side_effect = lambda _: next(dispatch_calls)

        return patch.multiple(
            "openstaad_mcp.connection",
            pythoncom=pythoncom_mock,
            win32com=win32com_mock,
        )

    def test_filters_non_std_monikers(self):
        registry = InstanceRegistry()
        with (
            patch("openstaad_mcp.connection.sys") as sys_mock,
            self._patch_pythoncom(
                [
                    ("C:\\Models\\Bridge.std", 1234, "22.12"),
                    ("C:\\Notes\\readme.txt", 9999, ""),
                    ("C:\\Models\\Tower.std", 5678, "22.12"),
                ]
            ),
        ):
            sys_mock.platform = "win32"
            results = registry.get_active_instances()

        assert len(results) == 2
        paths = [r.file_path for r in results]
        assert "C:\\Models\\Bridge.std" in paths
        assert "C:\\Models\\Tower.std" in paths
        assert not any("readme" in p for p in paths)

    def test_assigns_monotonic_aliases(self):
        registry = InstanceRegistry()
        with (
            patch("openstaad_mcp.connection.sys") as sys_mock,
            self._patch_pythoncom(
                [
                    ("C:\\A.std", 100, "22.12"),
                    ("C:\\B.std", 200, "22.12"),
                ]
            ),
        ):
            sys_mock.platform = "win32"
            results = registry.get_active_instances()

        aliases = {r.pid: r.alias for r in results}
        assert aliases[100] == "staadPro1"
        assert aliases[200] == "staadPro2"
        assert registry._next_num == 3

    def test_non_windows_returns_empty(self):
        registry = InstanceRegistry()
        with patch("openstaad_mcp.connection.sys") as sys_mock:
            sys_mock.platform = "linux"
            results = registry.get_active_instances()
        assert results == []


# ---------------------------------------------------------------------------
# execute_code / get_status instance selection (mocked get_active_instances)
# ---------------------------------------------------------------------------


def _mock_get_active_instances(instances: list[StaadInstance]):
    """Return a patch that makes InstanceRegistry.get_active_instances return *instances*."""
    return patch.object(InstanceRegistry, "get_active_instances", return_value=instances)


class TestInstanceSelection:
    def test_auto_select_single_instance(self):
        """With one instance and no 'instance' param, it is selected automatically."""

        single = [StaadInstance(alias="staadPro1", pid=1234, file_path="C:\\A.std", version="22.12")]
        expected = {"success": True, "result": 42, "stdout": "", "stderr": "", "error": None, "duration_seconds": 0.1}

        with (
            _mock_get_active_instances(single),
            patch("openstaad_mcp.server.connect_and_run", return_value=expected) as mock_run,
        ):
            mcp = create_mcp_server(allowed_dirs=[])
            asyncio.run(mcp.call_tool("execute_code", {"code": "result = 42"}))
            assert mock_run.called
            called_path = mock_run.call_args[0][1]
            assert called_path == "C:\\A.std"

    def test_auto_select_errors_on_zero_instances(self):
        with _mock_get_active_instances([]):
            mcp = create_mcp_server(allowed_dirs=[])
            result = asyncio.run(mcp.call_tool("execute_code", {"code": "result = 1"}))
            text = _text(result)
            assert "No STAAD.Pro instances found" in text

    def test_auto_select_errors_on_multiple_instances(self):
        two = [
            StaadInstance(alias="staadPro1", pid=1234, file_path="C:\\A.std", version="22.12"),
            StaadInstance(alias="staadPro2", pid=5678, file_path="C:\\B.std", version="22.12"),
        ]
        with _mock_get_active_instances(two):
            mcp = create_mcp_server(allowed_dirs=[])
            result = asyncio.run(mcp.call_tool("execute_code", {"code": "result = 1"}))
            text = _text(result)
            assert "staadPro1" in text
            assert "staadPro2" in text


class TestGetStatusAllowedDirs:
    """`get_status` must report the directories currently in effect, not a stale copy."""

    _INSTANCE: ClassVar = [StaadInstance(alias="staadPro1", pid=1234, file_path="C:\\A.std", version="22.12")]
    _CONNECTED: ClassVar = {
        "connected": True,
        "staad_version": "25.0.1.293",
        "model_path": "C:\\A.std",
        "alias": "staadPro1",
        "analyzing": False,
    }

    def test_reports_configured_allowed_dirs_on_success(self):
        with (
            _mock_get_active_instances(self._INSTANCE),
            patch("openstaad_mcp.server.connect_and_run", return_value=self._CONNECTED),
        ):
            mcp = create_mcp_server(allowed_dirs=[Path("C:\\Models"), Path("C:\\Exports")])
            result = asyncio.run(mcp.call_tool("get_status", {}))

        text = _text(result)
        assert "Models" in text
        assert "Exports" in text

    def test_reports_no_allowed_dirs_when_none_configured(self):
        with (
            _mock_get_active_instances(self._INSTANCE),
            patch("openstaad_mcp.server.connect_and_run", return_value=self._CONNECTED),
        ):
            mcp = create_mcp_server(allowed_dirs=[])
            result = asyncio.run(mcp.call_tool("get_status", {}))

        assert '"allowed_dirs":[]' in _text(result)

    def test_reports_allowed_dirs_even_when_no_instance_found(self):
        with _mock_get_active_instances([]):
            mcp = create_mcp_server(allowed_dirs=[Path("C:\\Models")])
            result = asyncio.run(mcp.call_tool("get_status", {}))

        text = _text(result)
        assert "No STAAD.Pro instances found" in text
        assert "Models" in text


class _FileRoot:
    """OpenSTAAD root stand-in that records the files it is asked to open."""

    def __init__(self) -> None:
        self.opened: list[str] = []

    def OpenSTAADFile(self, file: str) -> bool:
        self.opened.append(file)
        return True


class TestExecuteCodeAllowedDirs:
    """`execute_code` must confine COM file paths to the resolved allowed dirs."""

    _INSTANCE: ClassVar = [StaadInstance(alias="staadPro1", pid=1234, file_path="C:\\A.std", version="22.12")]

    def _open(self, allowed_dirs: list[Path], path: str) -> tuple[dict[str, Any], list[str]]:
        root = _FileRoot()
        with (
            _mock_get_active_instances(self._INSTANCE),
            patch("openstaad_mcp.server.connect_and_run", side_effect=lambda run, _model: run(root)),
        ):
            mcp = create_mcp_server(allowed_dirs=allowed_dirs)
            result = asyncio.run(mcp.call_tool("execute_code", {"code": f"result = staad.OpenSTAADFile({path!r})"}))
        return json.loads(_text(result)), root.opened

    def test_path_inside_allowed_dirs_is_opened(self):
        result, opened = self._open([Path("C:\\Models")], "C:\\Models\\a.std")

        assert result["success"], result["error"]
        assert opened == ["C:\\Models\\a.std"]

    def test_path_outside_allowed_dirs_is_rejected(self):
        result, opened = self._open([Path("C:\\Models")], "C:\\Other\\a.std")

        assert not result["success"]
        assert "outside the allowed directories" in result["error"]
        assert opened == []

    def test_path_rejected_when_no_allowed_dirs(self):
        result, opened = self._open([], "C:\\Models\\a.std")

        assert not result["success"]
        assert "no allowed directories are configured" in result["error"]
        assert opened == []


# ---------------------------------------------------------------------------
# connect_and_run — timeout
# ---------------------------------------------------------------------------


class TestConnectAndRun:
    def test_timeout_raises_timeout_error(self):
        """connect_and_run raises TimeoutError when the worker doesn't finish in time."""
        barrier = threading.Event()

        def _hang(staad: Any) -> None:
            barrier.wait(timeout=30)

        mock_os = MagicMock()
        mock_os.connect.return_value = MagicMock()

        with (
            patch.dict(sys.modules, {"openstaadpy": MagicMock(), "openstaadpy.os_analytical": mock_os}),
            pytest.raises(TimeoutError),
        ):
            connect_and_run(_hang, "C:\\A.std", timeout=0.2)
        barrier.set()

    def test_non_windows_raises_import_error(self):
        """On non-Windows, openstaadpy is unavailable — ImportError propagates as exception."""

        def _fn(staad: Any) -> str:
            return "ok"

        with (
            patch.dict(sys.modules, {"openstaadpy": None, "openstaadpy.os_analytical": None}),
            pytest.raises(ImportError),
        ):
            connect_and_run(_fn, "C:\\A.std", timeout=5.0)
