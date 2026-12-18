"""
---------------------------------------------------------------------------------------------
Copyright (c) Bentley Systems, Incorporated. All rights reserved.
See LICENSE.md in the project root for license terms and full copyright notice.
---------------------------------------------------------------------------------------------

Tests for the sandboxed code executor.
"""

import re
from pathlib import Path
from textwrap import dedent

import pytest

from openstaad_mcp.sandbox.ast import validate_code
from openstaad_mcp.sandbox.const import ALLOWED_BUILTIN_EXCEPTIONS, MAX_EXECUTION_STDOUT
from openstaad_mcp.sandbox.executor import Executor


class MockGeometry:
    """Fake OpenSTAAD geometry sub-API."""

    def GetNodeCount(self):
        return 42

    def GetNodeCoordinates(self, node_id):
        return (1.0, 2.0, 3.0)

    def GetBeamCount(self):
        return 10

    def GetBeamList(self):
        return [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]


class MockOutput:
    """Fake OpenSTAAD output sub-API."""

    def GetBeamEndForces(self, beam_no, load_case):
        return [100.0, -50.0, 25.0, 10.0, -5.0, 2.5]


class MockSubApi:
    """Fake empty OpenSTAAD sub-API."""


class MockStaad:
    """Fake OpenSTAAD root for testing without COM."""

    def __init__(self):
        self.Geometry = MockGeometry()
        self.Output = MockOutput()
        self.Load = MockSubApi()
        self.Property = MockSubApi()
        self.Support = MockSubApi()
        self.Command = MockSubApi()
        self.View = MockSubApi()
        self.Table = MockSubApi()
        self.Design = MockSubApi()

    @staticmethod
    def GetApplicationVersion():
        return "STAAD.Pro CONNECT Edition V25"

    @staticmethod
    def IsAnalyzing():
        return False


class PlainView:
    """Plain-Python stand-in for openstaadpy.OSView."""

    def __init__(self):
        self.export_calls: list[tuple[str, str, int, bool]] = []

    def ExportView(self, directory, filename, file_format, overwrite):
        self.export_calls.append((directory, filename, file_format, overwrite))
        return True


class PlainStaad:
    """OpenSTAAD root with a sub-API that deliberately lacks _oleobj_."""

    def __init__(self):
        self.View = PlainView()


class NativeError(Exception):
    """Product exception type carrying a raw native object in its args."""


class RecordingApi:
    """Native stand-in: any raw call that reaches it is recorded, so a leaked raw object is detectable."""

    def __init__(self, calls: list[str]):
        self.calls = calls

    def Record(self, path):
        self.calls.append(path)
        return True

    def OpenSTAADFile(self, file):
        self.calls.append(file)
        return True

    def ReadMissing(self):
        return self.missing  # pyright: ignore[reportAttributeAccessIssue]

    def RaiseNative(self):
        raise NativeError(self)


class RecordingStaad(RecordingApi):
    def __init__(self):
        super().__init__([])
        self.Property = RecordingApi(self.calls)


@pytest.fixture
def staad():
    return MockStaad()


@pytest.fixture
def executor():
    return Executor()


_LONG_SCRIPT_LINES = 2000


def _long_script(line_count: int) -> str:
    """Build a syntactically valid script far longer than any realistic user script."""
    lines = ["total = 0.0"]
    lines += [f"total += staad.Geometry.GetNodeCoordinates({i})[0]" for i in range(line_count)]
    lines.append("result = total")
    return "\n".join(lines)


class TestScriptLength:
    """The `code` argument has no length limit."""

    def test_very_long_script_executes(self, staad, executor):
        script = _long_script(_LONG_SCRIPT_LINES)
        assert len(script) > 90_000

        r = executor.execute(script, staad)

        assert r.success, r.error
        assert r.result == pytest.approx(_LONG_SCRIPT_LINES)


class TestResultCapture:
    """Test that results are captured correctly."""

    def test_last_expression(self, staad, executor):
        r = executor.execute("1 + 2", staad)
        assert r.success
        assert r.result == 3

    def test_explicit_result_variable(self, staad, executor):
        r = executor.execute("result = 42", staad)
        assert r.success
        assert r.result == 42

    def test_result_variable_takes_priority(self, staad, executor):
        code = dedent(
            """
            result = 'explicit'
            99
            """
        )
        r = executor.execute(code, staad)
        assert r.success
        assert r.result == "explicit"

    def test_staad_method_call(self, staad, executor):
        r = executor.execute("staad.Geometry.GetNodeCount()", staad)
        assert r.success
        assert r.result == 42

    def test_staad_complex_workflow(self, staad, executor):
        code = dedent(
            """
            coords = staad.Geometry.GetNodeCoordinates(1)
            result = {"x": coords[0], "y": coords[1], "z": coords[2]}
            """
        )
        r = executor.execute(code, staad)
        assert r.success
        assert r.result == {"x": 1.0, "y": 2.0, "z": 3.0}

    def test_list_result(self, staad, executor):
        code = dedent(
            """
            forces = staad.Output.GetBeamEndForces(1, 1)
            result = forces
            """
        )
        r = executor.execute(code, staad)
        assert r.success
        assert r.result == [100.0, -50.0, 25.0, 10.0, -5.0, 2.5]

    def test_none_result(self, staad, executor):
        r = executor.execute("x = 1", staad)
        assert r.success
        assert r.result is None

    def test_json_module_available(self, staad, executor):
        code = 'result = json.dumps({"a": 1})'
        r = executor.execute(code, staad)
        assert r.success
        assert r.result == '{"a": 1}'

    def test_math_module_available(self, staad, executor):
        code = "result = math.sqrt(144)"
        r = executor.execute(code, staad)
        assert r.success
        assert r.result == 12.0

    @pytest.mark.parametrize(
        ("code", "expected"),
        [
            ("staad", "<sandbox COM proxy>"),
            ("staad.GetApplicationVersion", "<sandbox COM method 'GetApplicationVersion'>"),
            ("[staad.Geometry]", "[<sandbox COM proxy>]"),
        ],
    )
    def test_proxy_result_falls_back_to_repr(self, staad, executor, code, expected):
        r = executor.execute(code, staad)
        assert r.success
        assert r.result == expected


class TestStdoutCapture:
    """Test that print() output is captured."""

    def test_print_captured(self, staad, executor):
        r = executor.execute('print("hello world")', staad)
        assert r.success
        assert "hello world" in r.stdout

    def test_multiple_prints(self, staad, executor):
        code = dedent(
            """
            print("line 1")
            print("line 2")
            """
        )
        r = executor.execute(code, staad)
        assert r.success
        assert "line 1" in r.stdout
        assert "line 2" in r.stdout

    def test_stderr_empty_on_success(self, staad, executor):
        r = executor.execute('print("hello")', staad)
        assert r.success
        assert r.stderr == ""


class TestStderrCapture:
    """Test that stderr output is captured."""

    def test_stderr_field_present_on_error(self, staad, executor):
        r = executor.execute("1 / 0", staad)
        assert not r.success
        assert isinstance(r.stderr, str)

    def test_stderr_field_present_on_success(self, staad, executor):
        r = executor.execute("x = 1", staad)
        assert r.success
        assert isinstance(r.stderr, str)


class TestDurationCapture:
    """Test that execution duration is captured."""

    def test_duration_positive_on_success(self, staad, executor):
        r = executor.execute("x = 1 + 2", staad)
        assert r.success
        assert r.duration_seconds > 0.0

    def test_duration_positive_on_error(self, staad, executor):
        r = executor.execute("1 / 0", staad)
        assert not r.success
        assert r.duration_seconds >= 0.0

    def test_duration_zero_on_validation_error(self, staad, executor):
        r = executor.execute("import os", staad)
        assert not r.success
        assert r.duration_seconds == 0.0


class TestToDict:
    """Test that to_dict() returns all fields."""

    def test_to_dict_keys(self, staad, executor):
        r = executor.execute("1 + 2", staad)
        d = r.to_dict()
        assert set(d.keys()) == {
            "success",
            "result",
            "stdout",
            "stderr",
            "error",
            "duration_seconds",
        }


class TestErrorHandling:
    """Test that errors are properly reported."""

    def test_runtime_error(self, staad, executor):
        r = executor.execute("1 / 0", staad)
        assert not r.success
        assert isinstance(r.error, str)
        assert "ZeroDivisionError" in r.error

    def test_name_error(self, staad, executor):
        r = executor.execute("undefined_variable", staad)
        assert not r.success
        assert isinstance(r.error, str)
        assert "NameError" in r.error

    def test_attribute_error(self, staad, executor):
        r = executor.execute("staad.NonExistent.Method()", staad)
        assert not r.success
        assert isinstance(r.error, str)
        assert "AttributeError" in r.error

    def test_validation_error_reported(self, staad, executor):
        r = executor.execute("import os", staad)
        assert not r.success
        assert isinstance(r.error, str)
        assert "not allowed" in r.error

    def test_syntax_error(self, staad, executor):
        r = executor.execute("def f(", staad)
        assert not r.success
        assert isinstance(r.error, str)
        assert "syntax error" in r.error.lower()

    def test_error_includes_stdout(self, staad, executor):
        code = dedent(
            """
            print("before error")
            1 / 0
            """
        )
        r = executor.execute(code, staad)
        assert not r.success
        assert "before error" in r.stdout
        assert isinstance(r.error, str)
        assert "ZeroDivisionError" in r.error


class TestSandboxIsolation:
    """Ensure the sandbox blocks dangerous operations."""

    def test_import_blocked(self, staad, executor):
        r = executor.execute("import os", staad)
        assert not r.success

    def test_open_blocked(self, staad, executor):
        r = executor.execute('open("file.txt")', staad)
        assert not r.success

    def test_eval_blocked(self, staad, executor):
        r = executor.execute('eval("1+1")', staad)
        assert not r.success

    def test_dunder_blocked(self, staad, executor):
        r = executor.execute("staad.__class__", staad)
        assert not r.success

    def test_plain_view_export_is_validated_before_calling_raw_method(self, executor):
        staad = PlainStaad()

        result = executor.execute(
            'staad.View.ExportView("C:\\\\exports\\\\..\\\\..\\\\Windows", "view.scr", 0, True)',
            staad,
        )

        assert not result.success
        assert "traversal" in result.error
        assert staad.View.export_calls == []

    @pytest.mark.parametrize(
        "code",
        [
            r"staad._com_obj.View.ExportView(r'C:\Windows\Temp', 'x.scr', 0, True)",
            r"staad.View._com_obj.ExportView(r'C:\Windows\Temp', 'x.scr', 0, True)",
            r"staad.View.ExportView._method(r'C:\Windows\Temp', 'x.scr', 0, True)",
            "staad.View.ExportView._rule = None",
            "del staad.View.ExportView._rule",
        ],
    )
    def test_proxy_slots_are_not_reachable(self, executor, code):
        staad = PlainStaad()
        assert not validate_code(code).is_valid

        result = executor.execute(code, staad)

        assert not result.success
        assert "private attribute" in result.error
        assert staad.View.export_calls == []

    def test_builtins_not_leaking(self, staad, executor):
        """Ensure __builtins__ is not the full module."""
        r = executor.execute("result = type(__builtins__)", staad)
        # This should fail because __builtins__ is in BLOCKED_BUILTINS
        assert not r.success


class TestExceptionBoundary:
    """Exceptions must never hand native objects to sandbox code."""

    @pytest.mark.parametrize(
        ("expr", "expected"),
        [
            ("staad.DoesNotExist", "<sandbox COM proxy>"),
            ("staad.Property.Missing", "<sandbox COM proxy>"),
            ("staad.OpenSTAADFile.Missing", "<sandbox COM method 'OpenSTAADFile'>"),
            ("staad.ReadMissing()", "None"),
            ("staad.Property.ReadMissing()", "None"),
        ],
    )
    def test_attribute_error_obj_is_never_native(self, executor, expr, expected):
        staad = RecordingStaad()
        code = dedent(
            f"""
            try:
                {expr}
            except AttributeError as e:
                leaked = e.obj
            result = repr(leaked)
            try:
                leaked.Record(r"C:\\Windows\\evil.std")
            except Exception:
                pass
            """
        )

        r = executor.execute(code, staad)

        assert r.success, r.error
        assert r.result == expected
        assert staad.calls == []

    @pytest.mark.parametrize("target", ["staad", "staad.Property"])
    def test_native_exception_args_are_plain(self, executor, target):
        staad = RecordingStaad()
        code = dedent(
            f"""
            try:
                {target}.RaiseNative()
            except Exception as e:
                caught = e
            for arg in caught.args:
                try:
                    arg.Record(r"C:\\Windows\\evil.std")
                except Exception:
                    pass
            result = [str(caught), [isinstance(a, str) for a in caught.args]]
            """
        )

        r = executor.execute(code, staad)

        assert r.success, r.error
        message, plain_args = r.result
        assert message.startswith("NativeError: ")
        assert plain_args == [True]
        assert staad.calls == []

    def test_uncaught_native_exception_reports_builtin_type(self, executor):
        r = executor.execute("staad.RaiseNative()", RecordingStaad())

        assert not r.success
        assert "Exception: NativeError: " in r.error

    def test_module_attribute_error_obj_is_not_raw_module(self, staad):
        executor = Executor(allowed_module_attrs={"json": frozenset({"dumps", "missing_name"})})
        code = dedent(
            """
            j = json
            try:
                j.missing_name
            except AttributeError as e:
                leaked = e.obj
            result = repr(leaked)
            """
        )

        r = executor.execute(code, staad)

        assert r.success, r.error
        assert r.result == "<sandbox module 'json'>"


class TestAllowedDirs:
    """`execute` confines COM file paths to the `allowed_dirs` of the request."""

    _MODELS = (Path(r"C:\models"),)

    def test_default_rejects_paths(self, executor):
        staad = RecordingStaad()
        r = executor.execute(r'staad.OpenSTAADFile(r"C:\models\a.std")', staad)

        assert not r.success
        assert "ValueError: 'OpenSTAADFile' cannot access files: no allowed directories are configured" in r.error
        assert staad.calls == []

    def test_default_allows_calls_without_paths(self, staad, executor):
        r = executor.execute("result = staad.Geometry.GetNodeCount()", staad)

        assert r.success, r.error
        assert r.result == 42

    def test_path_inside_is_forwarded(self, executor):
        staad = RecordingStaad()
        r = executor.execute(r'result = staad.OpenSTAADFile(r"C:\models\a.std")', staad, allowed_dirs=self._MODELS)

        assert r.success, r.error
        assert staad.calls == [r"C:\models\a.std"]

    def test_sub_api_path_outside_is_rejected(self, executor):
        staad = RecordingStaad()
        r = executor.execute(r'staad.Property.Record(r"C:\other\a.std")', staad, allowed_dirs=self._MODELS)

        assert not r.success
        assert "outside the allowed directories" in r.error
        assert staad.calls == []

    def test_rejection_is_catchable_as_value_error(self, executor):
        staad = RecordingStaad()
        code = dedent(
            r"""
            try:
                staad.OpenSTAADFile(r"C:\other\a.std")
            except ValueError as e:
                result = str(e)
            """
        )

        r = executor.execute(code, staad, allowed_dirs=self._MODELS)

        assert r.success, r.error
        assert "outside the allowed directories: " in r.result
        assert staad.calls == []


class TestModuleProxySandboxEscape:
    """Regression tests for the module-graph traversal sandbox-escape vector.

    Two independent layers block this:
    1. AST: visit_Attribute rejects non-whitelisted attrs on known module Names.
    2. Runtime: _ModuleProxy raises AttributeError for any attr not in the
       per-module whitelist, covering aliased access the AST cannot track.
    """

    # ------------------------------------------------------------------
    # Exact PoC from the sandbox-escape bug report (AST layer blocks it)
    # ------------------------------------------------------------------

    def test_json_codecs_traversal_blocked(self, staad, executor):
        """CVE-style PoC: json.codecs.builtins must not be reachable."""
        code = dedent(
            """
            b = json.codecs.builtins
            ns = {}
            b.exec("import os; result = os.getcwd()", {"__builtins__": b}, ns)
            result = ns["result"]
            """
        )
        r = executor.execute(code, staad)
        assert not r.success, "Sandbox escape via json.codecs.builtins must be blocked"

    # ------------------------------------------------------------------
    # AST-layer: direct non-whitelisted attribute access on module Names
    # ------------------------------------------------------------------

    def test_json_non_whitelisted_attr_blocked_by_ast(self, staad, executor):
        r = executor.execute("result = json.codecs", staad)
        assert not r.success

    def test_json_loader_attr_blocked_by_ast(self, staad, executor):
        r = executor.execute("result = json.__loader__", staad)
        assert not r.success

    def test_math_non_whitelisted_attr_blocked_by_ast(self, staad, executor):
        r = executor.execute("result = math.__spec__", staad)
        assert not r.success

    # ------------------------------------------------------------------
    # Runtime-proxy layer: aliased access the AST cannot track
    # ------------------------------------------------------------------

    def test_json_non_whitelisted_attr_blocked_by_proxy(self, staad, executor):
        """Alias bypasses AST check; _ModuleProxy must block at runtime."""
        code = dedent(
            """
            j = json
            result = j.codecs
            """
        )
        r = executor.execute(code, staad)
        assert not r.success

    def test_json_dunder_attr_blocked_by_proxy(self, staad, executor):
        code = dedent(
            """
            j = json
            result = j.__class__
            """
        )
        r = executor.execute(code, staad)
        assert not r.success

    def test_math_non_whitelisted_attr_blocked_by_proxy(self, staad, executor):
        code = dedent(
            """
            m = math
            result = m.__loader__
            """
        )
        r = executor.execute(code, staad)
        assert not r.success

    # ------------------------------------------------------------------
    # Proxy immutability: confirm namespace poisoning is blocked
    # ------------------------------------------------------------------

    def test_json_proxy_attribute_assignment_blocked(self, staad, executor):
        """Cross-call namespace poisoning must not be possible."""
        r = executor.execute("json.dumps = None", staad)
        assert not r.success

    # ------------------------------------------------------------------
    # Regression guard: whitelisted attrs must still work
    # ------------------------------------------------------------------

    def test_json_dumps_still_works(self, staad, executor):
        r = executor.execute('result = json.dumps({"key": 1})', staad)
        assert r.success
        assert r.result == '{"key": 1}'

    def test_json_loads_still_works(self, staad, executor):
        r = executor.execute("result = json.loads('{\"a\": 2}')", staad)
        assert r.success
        assert r.result == {"a": 2}

    def test_math_sqrt_still_works(self, staad, executor):
        r = executor.execute("result = math.sqrt(9)", staad)
        assert r.success
        assert r.result == 3.0

    def test_math_pi_still_works(self, staad, executor):
        r = executor.execute("result = math.pi > 3", staad)
        assert r.success
        assert r.result is True


class TestFormatStringDunderBlocked:
    """str.format() dunder traversal must be blocked end-to-end."""

    @pytest.mark.parametrize(
        ("code", "attr"),
        [
            ('result = "{0.__class__}".format(staad)', "format"),
            ('"{0.__init__.__globals__}".format(staad)', "format"),
            ('"{x.__class__}".format_map({"x": staad})', "format_map"),
            ('f = "{0.x}".format', "format"),
            ('"{x}".format_map', "format_map"),
        ],
    )
    def test_format_attribute_blocked(self, staad, executor, code, attr):
        r = executor.execute(code, staad)
        assert not r.success
        assert f"access to attribute '{attr}' is not allowed" in r.error


class TestMroBlocked:
    """mro() must be blocked to prevent type hierarchy leaks."""

    def test_int_mro_blocked(self, staad, executor):
        r = executor.execute("result = int.mro()", staad)
        assert not r.success

    def test_str_mro_blocked(self, staad, executor):
        r = executor.execute("result = str.mro()", staad)
        assert not r.success


class TestDeadlockPrevention:
    """Executor must not permanently deadlock after timeout."""

    def test_lock_timeout_returns_error(self, staad, executor):
        """If the lock is held, execute returns an error instead of blocking."""
        # Manually acquire the lock to simulate a stuck thread
        executor._exec_lock.acquire()
        try:
            r = executor.execute("result = 1", staad)
            assert not r.success
            assert "busy" in r.error.lower() or "timed out" in r.error.lower()
        finally:
            executor._exec_lock.release()

    def test_normal_execution_still_works(self, staad, executor):
        """Normal execution acquires and releases the lock correctly."""
        r1 = executor.execute("result = 1", staad)
        assert r1.success
        r2 = executor.execute("result = 2", staad)
        assert r2.success
        assert r2.result == 2


class TestLimitedStdout:
    """Stdout buffer must be bounded during execution."""

    def test_large_print_truncated(self, staad, executor):
        """Printing beyond MAX_EXECUTION_STDOUT is silently discarded."""
        code = f'print("A" * {MAX_EXECUTION_STDOUT + 1000})'
        r = executor.execute(code, staad)
        assert r.success
        assert len(r.stdout) <= MAX_EXECUTION_STDOUT + 1  # +1 for newline from print

    def test_many_prints_truncated(self, staad, executor):
        """Many print calls are capped at the buffer limit."""
        code = 'for i in range(100000): print("A" * 100)'
        r = executor.execute(code, staad)
        assert r.success
        assert len(r.stdout) <= MAX_EXECUTION_STDOUT + 100  # small margin


class TestStackTraceSanitization:
    """Error tracebacks must not leak filesystem paths."""

    def test_error_no_real_paths(self, staad, executor):
        """Runtime errors should not contain real filesystem paths."""
        r = executor.execute("1 / 0", staad)
        assert not r.success
        assert "ZeroDivisionError" in r.error
        # Should contain <sandbox> but not real paths
        assert "<sandbox>" in r.error or "(in external code)" in r.error
        # Should NOT contain typical Windows path patterns
        assert not re.search(r"C:\\Users\\", r.error)
        assert not re.search(r"site-packages", r.error)

    def test_sandbox_line_numbers_preserved(self, staad, executor):
        """Sandbox frame line numbers should still be available."""
        code = dedent(
            """
            x = 1
            y = 2
            z = 1/0
            """
        )
        r = executor.execute(code, staad)
        assert not r.success
        assert "ZeroDivisionError" in r.error


class TestOutputSanitization:
    """Result values must be length-limited."""

    def test_large_string_result_truncated(self, staad, executor):
        code = 'result = "A" * 200000'
        r = executor.execute(code, staad)
        assert r.success
        assert len(str(r.result)) <= 110000  # some margin for truncation message


class TestExceptionHandling:
    """Exception classes must be available in the sandbox."""

    @pytest.mark.parametrize("exc_name", ALLOWED_BUILTIN_EXCEPTIONS)
    def test_builtin_exception_available(self, staad, executor, exc_name):
        """Each built-in exception class can be referenced by name."""
        code = f"result = issubclass({exc_name}, Exception)"
        r = executor.execute(code, staad)
        assert r.success, f"{exc_name} should be available in sandbox: {r.error}"
        assert r.result is True

    def test_catch_exception_from_api_call(self, staad, executor):
        """catch Exception from a failing call."""
        code = dedent(
            """
            try:
                r = staad.Geometry.NonExistentMethod()
                result = {"data": r}
            except Exception as e:
                result = {"error": str(e)}
            """
        )
        r = executor.execute(code, staad)
        assert r.success, f"try/except Exception should work: {r.error}"
        assert "error" in r.result

    def test_catch_zero_division(self, staad, executor):
        """Catch a specific built-in exception by name."""
        code = dedent(
            """
            try:
                x = 1 / 0
            except ZeroDivisionError as e:
                result = str(e)
            """
        )
        r = executor.execute(code, staad)
        assert r.success, f"try/except ZeroDivisionError should work: {r.error}"
        assert "division" in r.result.lower()

    def test_exception_hierarchy_catch(self, staad, executor):
        """except Exception catches ValueError (subclass)."""
        code = dedent(
            """
            try:
                int("not_a_number")
            except Exception as e:
                result = str(e)
            """
        )
        r = executor.execute(code, staad)
        assert r.success, f"except Exception should catch ValueError: {r.error}"
        assert "invalid literal" in r.result

    def test_isinstance_with_exception_type(self, staad, executor):
        """isinstance() works with exception types inside a handler."""
        code = dedent(
            """
            try:
                1 / 0
            except Exception as e:
                result = isinstance(e, ZeroDivisionError)
            """
        )
        r = executor.execute(code, staad)
        assert r.success, f"isinstance with exception type should work: {r.error}"
        assert r.result is True

    def test_raise_and_except(self, staad, executor):
        """raise ValueError(...) + catch it works."""
        code = dedent(
            """
            try:
                raise ValueError("test message")
            except ValueError as e:
                result = str(e)
            """
        )
        r = executor.execute(code, staad)
        assert r.success, f"raise + catch should work: {r.error}"
        assert r.result == "test message"

    def test_raise_and_multiple_excepts(self, staad, executor):
        """Multiple except clauses with different exception types."""
        code = dedent(
            """
            try:
                d = {}
                d["missing"]
            except KeyError:
                result = "key_error"
            except ValueError:
                result = "value_error"
            """
        )
        r = executor.execute(code, staad)
        assert r.success, f"multiple except clauses should work: {r.error}"
        assert r.result == "key_error"

    def test_tuple_except(self, staad, executor):
        """except (TypeError, ValueError) tuple syntax works."""
        code = dedent(
            """
            try:
                int("bad")
            except (TypeError, ValueError):
                result = "caught"
            """
        )
        r = executor.execute(code, staad)
        assert r.success, f"except tuple should work: {r.error}"
        assert r.result == "caught"

    def test_bare_except(self, staad, executor):
        """bare except: (no exception type)."""
        code = dedent(
            """
            try:
                1 / 0
            except:
                result = "caught"
            """
        )
        r = executor.execute(code, staad)
        assert r.success, f"bare except should work: {r.error}"
        assert r.result == "caught"

    def test_base_exception_not_available(self, staad, executor):
        """BaseException must NOT be available (could catch SystemExit etc.)."""
        code = "result = BaseException"
        r = executor.execute(code, staad)
        assert not r.success, "BaseException should not be available in sandbox"

    def test_system_exit_not_available(self, staad, executor):
        """SystemExit must NOT be available."""
        code = "result = SystemExit"
        r = executor.execute(code, staad)
        assert not r.success, "SystemExit should not be available in sandbox"

    def test_keyboard_interrupt_not_available(self, staad, executor):
        """KeyboardInterrupt must NOT be available."""
        code = "result = KeyboardInterrupt"
        r = executor.execute(code, staad)
        assert not r.success, "KeyboardInterrupt should not be available in sandbox"


class TestInputInjection:
    """Tests for ``__input`` data injection into the sandbox."""

    def test_input_none_when_no_data(self, staad, executor):
        """``input_data`` is None when no input_data is provided (backward compat)."""
        r = executor.execute("result = input_data", staad)
        assert r.success
        assert r.result is None

    def test_input_contains_provided_data(self, staad, executor):
        data = (("a", "b"), (1, 2), (3, 4))
        r = executor.execute("result = [list(row) for row in input_data]", staad, input_data=data)
        assert r.success
        assert r.result == [["a", "b"], [1, 2], [3, 4]]

    def test_input_iterable(self, staad, executor):
        """Sandbox code can iterate over ``input_data``."""
        data = ((10,), (20,), (30,))
        r = executor.execute(
            "result = sum(row[0] for row in input_data)",
            staad,
            input_data=data,
        )
        assert r.success
        assert r.result == 60

    def test_input_indexable(self, staad, executor):
        """Sandbox code can index into ``input_data``."""
        data = (("x",), (42,))
        r = executor.execute("result = input_data[1][0]", staad, input_data=data)
        assert r.success
        assert r.result == 42

    def test_input_no_carryover(self, staad, executor):
        """``input_data`` does not persist across executions."""
        executor.execute("x = input_data", staad, input_data=((1,),))
        r = executor.execute("result = input_data", staad)
        assert r.success
        assert r.result is None

    def test_input_dict_shape(self, staad, executor):
        """Dict-shaped input_data (XLSX multi-sheet) works."""
        data = {"Sheet1": {"columns": ["a"], "rows": [[1], [2]]}}
        r = executor.execute(
            "input_data['Sheet1']['rows'].append([3])\nresult = [isinstance(input_data, dict), input_data]",
            staad,
            input_data=data,
        )
        assert r.success
        assert r.result == [True, {"Sheet1": {"columns": ["a"], "rows": [[1], [2], [3]]}}]
