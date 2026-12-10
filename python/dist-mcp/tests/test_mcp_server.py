import asyncio
import os
from unittest.mock import MagicMock, patch

import pytest
import requests
from alation_ai_agent_sdk import (
    AlationTools,
    ServiceAccountAuthParams,
)

from alation_ai_agent_mcp import server
from alation_ai_agent_mcp.utils import MCP_SERVER_VERSION


@pytest.fixture(autouse=True)
def global_network_mocks(monkeypatch):
    # Mock requests.post for token generation
    def mock_post(url, *args, **kwargs):
        if "createAPIAccessToken" in url or "oauth/v2/token" in url:
            response = MagicMock()
            response.status_code = 200
            response.json.return_value = {
                "api_access_token": "mock-access-token",
                "access_token": "mock-jwt-access-token",
                "status": "success",
            }
            return response
        return MagicMock(status_code=200, json=MagicMock(return_value={}))

    monkeypatch.setattr(requests, "post", mock_post)

    # Mock requests.get for license and version
    def mock_get(url, *args, **kwargs):
        if "/api/v1/license" in url:
            response = MagicMock()
            response.status_code = 200
            response.json.return_value = {"is_cloud": True}
            return response
        if "/full_version" in url:
            response = MagicMock()
            response.status_code = 200
            response.json.return_value = {"ALATION_RELEASE_NAME": "2025.1.2"}
            return response
        return MagicMock(status_code=200, json=MagicMock(return_value={}))

    monkeypatch.setattr(requests, "get", mock_get)


@pytest.fixture(autouse=True)
def manage_environment_variables(monkeypatch):
    """Fixture to manage environment variables for tests."""
    original_vars = {
        "ALATION_BASE_URL": os.environ.get("ALATION_BASE_URL"),
        "ALATION_AUTH_METHOD": os.environ.get("ALATION_AUTH_METHOD"),
        "ALATION_CLIENT_ID": os.environ.get("ALATION_CLIENT_ID"),
        "ALATION_CLIENT_SECRET": os.environ.get("ALATION_CLIENT_SECRET"),
    }
    monkeypatch.setenv("ALATION_BASE_URL", "https://mock-alation.com")
    monkeypatch.setenv("ALATION_AUTH_METHOD", "service_account")
    monkeypatch.setenv("ALATION_CLIENT_ID", "mock-client-id")
    monkeypatch.setenv("ALATION_CLIENT_SECRET", "mock-client-secret")
    yield
    for key, value in original_vars.items():
        if value is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)


@pytest.fixture()
def manage_disabled_tools_and_enabled_beta_tools_environment(monkeypatch):
    """
    Fixture to set environment variables for disabled tools and enabled beta tools.
    This is used to test the server creation with specific tool configurations.
    """
    monkeypatch.setenv("ALATION_DISABLED_TOOLS", AlationTools.GET_DATA_PRODUCT)
    monkeypatch.setenv("ALATION_ENABLED_BETA_TOOLS", AlationTools.LINEAGE)
    yield
    monkeypatch.delenv("ALATION_DISABLED_TOOLS", raising=False)
    monkeypatch.delenv("ALATION_ENABLED_BETA_TOOLS", raising=False)


@pytest.fixture
def mock_alation_sdk():
    """Fixture to mock the AlationAIAgentSDK within the installed package."""
    mock_sdk_instance = MagicMock()
    mock_sdk_instance.context_tool = MagicMock()
    mock_sdk_instance.context_tool.name = "mock_alation_context_tool"
    mock_sdk_instance.context_tool.description = (
        "Mock description for Alation context tool."
    )
    mock_sdk_instance.get_context.return_value = {"data": "mock context data"}

    patch_target = "alation_ai_agent_mcp.server.AlationAIAgentSDK"
    with patch(patch_target, return_value=mock_sdk_instance) as mock_sdk_class:
        yield mock_sdk_class, mock_sdk_instance


@pytest.fixture
def mock_fastmcp():
    """Fixture to mock the FastMCP server within the installed package."""
    mock_mcp_instance = MagicMock()
    mock_mcp_instance.tools = {}

    def mock_tool_decorator(name, description):
        def decorator(func):
            print("registering MCP tool name:", name)
            mock_mcp_instance.tools[name] = MagicMock(__wrapped__=func)
            mock_mcp_instance.tools[description] = MagicMock(__wrapped__=func)
            return func

        return decorator

    mock_mcp_instance.tool.side_effect = mock_tool_decorator
    patch_target = "alation_ai_agent_mcp.server.FastMCP"
    with patch(patch_target, return_value=mock_mcp_instance) as mock_mcp_class:
        yield mock_mcp_class, mock_mcp_instance


# -- tests


def test_create_server_missing_env_var(manage_environment_variables, monkeypatch):
    """
    Test that create_server raises ValueError if an environment variable is missing.
    """
    monkeypatch.delenv("ALATION_BASE_URL")
    with pytest.raises(ValueError, match="Missing Alation base URL"):
        server.create_server("stdio")


def test_create_server_success(
    manage_environment_variables, mock_alation_sdk, mock_fastmcp
):
    """
    Test successful creation of the server and SDK initialization using installed package code.
    """
    mock_sdk_class, _ = mock_alation_sdk
    mock_mcp_class, mock_mcp_instance = mock_fastmcp

    mcp_result = server.create_server("stdio", tool_source="sdk")

    mock_mcp_class.assert_called_once_with(name="Alation MCP Server")
    mock_sdk_class.assert_called_once_with(
        "https://mock-alation.com",
        "service_account",
        ServiceAccountAuthParams("mock-client-id", "mock-client-secret"),
        dist_version=f"mcp-{MCP_SERVER_VERSION}",
    )
    assert mcp_result is mock_mcp_instance


def test_create_server_disabled_tool_and_enabled_beta_tool(
    manage_environment_variables, mock_fastmcp
):
    mock_mcp_class, mock_mcp_instance = mock_fastmcp

    mock_mcp_instance.reset_mock()

    mcp_result = server.create_server(
        "stdio",
        disabled_tools_str=AlationTools.GET_DATA_PRODUCT,
        enabled_beta_tools_str=AlationTools.LINEAGE,
        tool_source="sdk",
    )

    mock_mcp_class.assert_called_once_with(name="Alation MCP Server")
    assert mcp_result is mock_mcp_instance

    # Expected tools: All default tools except alation_context (disabled), plus get_lineage (beta enabled)
    expected_tools = {
        "generate_data_product",  # GENERATE_DATA_PRODUCT
        "get_data_sources_tool",
        "get_custom_fields_definitions",  # GET_CUSTOM_FIELDS_DEFINITIONS
        "get_data_dictionary_instructions",  # GET_DATA_DICTIONARY_INSTRUCTIONS
        "catalog_context_search_agent",  # CATALOG_CONTEXT_SEARCH_AGENT
        "query_flow_agent",  # QUERY_FLOW_AGENT
        "sql_query_agent",  # SQL_QUERY_AGENT
        "get_lineage",  # LINEAGE (beta tool)
    }

    # Assert that get_data_products is NOT registered (disabled)
    assert "get_data_products" not in mock_mcp_instance.tools
    assert "data_product" not in mock_mcp_instance.tools

    # Assert all expected tools are registered
    for tool_name in expected_tools:
        assert tool_name in mock_mcp_instance.tools, (
            f"Tool '{tool_name}' should be registered"
        )

    # Assert correct number of tools are registered
    assert mock_mcp_instance.tool.call_count == len(expected_tools)


def test_create_server_disabled_tool_and_enabled_beta_tool_via_environment(
    manage_environment_variables,
    manage_disabled_tools_and_enabled_beta_tools_environment,
    mock_fastmcp,
):
    mock_mcp_class, mock_mcp_instance = mock_fastmcp

    mock_mcp_instance.reset_mock()

    # The manage fixture is the source of the disabled tools as well as the enabled beta tools
    mcp_result = server.create_server("stdio", tool_source="sdk")

    mock_mcp_class.assert_called_once_with(name="Alation MCP Server")
    assert mcp_result is mock_mcp_instance

    # Expected tools: All default tools except get_data_products (disabled), plus get_lineage (beta enabled)
    expected_tools = {
        "generate_data_product",  # GENERATE_DATA_PRODUCT
        "get_data_sources_tool",
        "get_custom_fields_definitions",  # GET_CUSTOM_FIELDS_DEFINITIONS
        "get_data_dictionary_instructions",  # GET_DATA_DICTIONARY_INSTRUCTIONS
        "catalog_context_search_agent",  # CATALOG_CONTEXT_SEARCH_AGENT
        "query_flow_agent",  # QUERY_FLOW_AGENT
        "sql_query_agent",  # SQL_QUERY_AGENT
        "get_lineage",  # LINEAGE (beta tool)
    }

    # Assert that get_data_products is NOT registered (disabled)
    assert "get_data_products" not in mock_mcp_instance.tools

    # Assert all expected tools are registered
    for tool_name in expected_tools:
        assert tool_name in mock_mcp_instance.tools, (
            f"Tool '{tool_name}' should be registered"
        )

    # Assert correct number of tools are registered
    assert mock_mcp_instance.tool.call_count == len(expected_tools)


def test_tool_registration(
    manage_environment_variables, mock_alation_sdk, mock_fastmcp
):
    """
    Test that all default tools are registered correctly on the mocked MCP.
    """
    _, mock_mcp_instance = mock_fastmcp

    server.create_server("stdio", tool_source="sdk")

    # Expected default tools (no disabled tools, no beta tools enabled)
    expected_default_tools = {
        "get_data_products",  # GET_DATA_PRODUCT
        "get_data_sources_tool",
        "generate_data_product",  # GENERATE_DATA_PRODUCT
        "get_custom_fields_definitions",  # GET_CUSTOM_FIELDS_DEFINITIONS
        "get_data_dictionary_instructions",  # GET_DATA_DICTIONARY_INSTRUCTIONS
        "catalog_context_search_agent",  # CATALOG_CONTEXT_SEARCH_AGENT
        "query_flow_agent",  # QUERY_FLOW_AGENT
        "sql_query_agent",  # SQL_QUERY_AGENT
    }

    # Assert all expected default tools are registered
    for tool_name in expected_default_tools:
        assert tool_name in mock_mcp_instance.tools, (
            f"Tool '{tool_name}' should be registered"
        )
        assert isinstance(mock_mcp_instance.tools[tool_name], MagicMock)
        assert hasattr(mock_mcp_instance.tools[tool_name], "__wrapped__")

    # Assert correct number of tools are registered
    assert mock_mcp_instance.tool.call_count == len(expected_default_tools)


@patch("alation_ai_agent_mcp.server.create_server")
def test_run_server_calls_create_and_run(mock_create_server, mock_fastmcp):
    """
    Test that run_server calls create_server and mcp.run().
    """
    _, mock_mcp_instance = mock_fastmcp
    mock_create_server.return_value = mock_mcp_instance

    server.run_server()

    mock_create_server.assert_called_once()
    mock_mcp_instance.run.assert_called_once()


def test_create_server_service_account(
    manage_environment_variables, monkeypatch, mock_alation_sdk, mock_fastmcp
):
    """
    Test successful creation of the server with service_account authentication.
    """
    # Set environment variables for service_account auth method
    monkeypatch.setenv("ALATION_AUTH_METHOD", "service_account")
    monkeypatch.setenv("ALATION_CLIENT_ID", "mock-client-id")
    monkeypatch.setenv("ALATION_CLIENT_SECRET", "mock-client-secret")

    mock_sdk_class, _ = mock_alation_sdk
    mock_mcp_class, mock_mcp_instance = mock_fastmcp

    mcp_result = server.create_server("stdio", tool_source="sdk")

    mock_mcp_class.assert_called_once_with(name="Alation MCP Server")
    mock_sdk_class.assert_called_once_with(
        "https://mock-alation.com",
        "service_account",
        ServiceAccountAuthParams("mock-client-id", "mock-client-secret"),
        dist_version=f"mcp-{MCP_SERVER_VERSION}",
    )
    assert mcp_result is mock_mcp_instance


@patch("alation_ai_agent_mcp.server.create_server")
def test_run_server_cli_no_arguments(mock_create_server):
    with patch("alation_ai_agent_mcp.server.parse_arguments") as mock_parse_args:
        mock_parse_args.return_value = (
            "stdio",
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            None,
            "remote",
            None,
        )

        server.run_server()

        mock_create_server.assert_called_once()
        mock_create_server.assert_called_with(
            "stdio", None, None, None, None, None, None, None, None, "remote", None
        )


@patch("alation_ai_agent_mcp.server.create_server")
def test_run_server_cli_with_arguments(mock_create_server):
    with patch("alation_ai_agent_mcp.server.parse_arguments") as mock_parse_args:
        mock_parse_args.return_value = (
            "stdio",
            None,
            None,
            "tool1,tool2",
            "tool3",
            None,
            None,
            None,
            None,
            "sdk",
            None,
        )

        server.run_server()

        mock_create_server.assert_called_once()
        mock_create_server.assert_called_with(
            "stdio",
            None,
            None,
            "tool1,tool2",
            "tool3",
            None,
            None,
            None,
            None,
            "sdk",
            None,
        )


def test_real_fastmcp_registers_tools_and_calls_shared_sdk(mock_alation_sdk):
    """Exercise protocol registration and serialisation without mocking FastMCP."""
    from fastmcp import Client

    _, sdk = mock_alation_sdk
    sdk.get_data_products.return_value = {"products": [{"id": "42"}]}
    enabled = ",".join(
        value
        for name, value in vars(AlationTools).items()
        if name.isupper() and isinstance(value, str)
    )
    mcp = server.create_server(
        "stdio",
        enabled_tools_str=enabled,
        enabled_beta_tools_str=enabled,
        tool_source="sdk",
    )

    async def exercise():
        async with Client(mcp) as client:
            tools = await client.list_tools()
            names = {tool.name for tool in tools}
            assert {"get_data_products", "get_lineage", "alation_context"} <= names
            result = await client.call_tool("get_data_products", {"product_id": "42"})
            assert not result.is_error
            assert result.data == {"products": [{"id": "42"}]}

    asyncio.run(exercise())
    sdk.get_data_products.assert_called_once_with("42", None)


def test_real_http_app_discovery_authentication_and_per_request_sdk(monkeypatch):
    """Keep discovery public, reject bad tokens, and forward each caller's token."""
    from fastmcp.server.auth import AccessToken
    from starlette.testclient import TestClient

    from alation_ai_agent_mcp.auth import AlationTokenVerifier

    async def verify_token(self, token):
        if token not in {"alice-token", "bob-token"}:
            return None
        return AccessToken(token=token, client_id=token, scopes=[])

    monkeypatch.setattr(AlationTokenVerifier, "verify_token", verify_token)
    sdk = MagicMock()
    sdk.get_data_products.return_value = {"products": []}
    with patch(
        "alation_ai_agent_mcp.register_tools.AlationAIAgentSDK", return_value=sdk
    ) as sdk_factory:
        mcp = server.create_server(
            "http",
            base_url="https://mock-alation.com",
            external_url="https://mcp.example.com",
            tool_source="sdk",
        )
        with TestClient(
            mcp.http_app(stateless_http=True, json_response=True)
        ) as client:
            metadata_path = "/.well-known/oauth-protected-resource/mcp"
            metadata = client.get(metadata_path)
            assert metadata.status_code == 200
            assert metadata.json()["resource"] == "https://mcp.example.com/mcp"
            assert metadata.json()["authorization_servers"] == [
                "https://mock-alation.com/"
            ]
            headers = {"Accept": "application/json, text/event-stream"}
            request = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
            for auth in ({}, {"Authorization": "Bearer invalid-token"}):
                rejected = client.post(
                    "/mcp", headers={**headers, **auth}, json=request
                )
                assert rejected.status_code == 401
                assert metadata_path in rejected.headers["www-authenticate"]
            sdk_factory.assert_not_called()

            for token in ("alice-token", "bob-token"):
                authenticated = {**headers, "Authorization": f"Bearer {token}"}
                listed = client.post("/mcp", headers=authenticated, json=request)
                assert listed.status_code == 200
                assert "get_data_products" in {
                    tool["name"] for tool in listed.json()["result"]["tools"]
                }
                called = client.post(
                    "/mcp",
                    headers=authenticated,
                    json={
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {
                            "name": "get_data_products",
                            "arguments": {"product_id": "42"},
                        },
                    },
                )
                assert called.status_code == 200
                assert not called.json()["result"].get("isError", False)
                assert sdk_factory.call_args.kwargs["auth_params"].token == token
            assert sdk_factory.call_count == 2
