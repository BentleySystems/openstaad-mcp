"""
---------------------------------------------------------------------------------------------
Copyright (c) Bentley Systems, Incorporated. All rights reserved.
See LICENSE.md in the project root for license terms and full copyright notice.
---------------------------------------------------------------------------------------------

Tests for MCP server construction options.
"""

from __future__ import annotations

from openstaad_mcp.server import create_mcp_server

_SKILL_TOOLS = {"discover_api", "read_skills"}
_CORE_TOOLS = {"list_instances", "get_status", "execute_code"}


class TestSkillTools:
    async def test_skill_tools_exposed_by_default(self):
        mcp = create_mcp_server(allowed_dirs=[])

        assert {tool.name for tool in await mcp.list_tools()} == _SKILL_TOOLS | _CORE_TOOLS
        assert "discover_api" in (mcp.instructions or "")

    async def test_skill_tools_hidden_when_disabled(self):
        mcp = create_mcp_server(allowed_dirs=[], include_skill_tools=False)
        instructions = mcp.instructions or ""

        assert {tool.name for tool in await mcp.list_tools()} == _CORE_TOOLS
        assert "discover_api" not in instructions
        assert "read_skills" not in instructions
        assert "staad-core" in instructions
