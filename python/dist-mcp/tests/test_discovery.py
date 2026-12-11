"""Regression coverage for permission-aware hosted MCP discovery."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import MagicMock

import pytest
from fastmcp import Client, FastMCP
from fastmcp.server.auth import AccessToken
from fastmcp.server.middleware import Middleware
from mcp.shared.exceptions import McpError
from starlette.testclient import TestClient

from alation_ai_agent_mcp import discovery, server
from alation_ai_agent_mcp.auth import AlationTokenVerifier
from alation_ai_agent_mcp.utils import parse_arguments

CUSTOM_SERVER_ID = "63292491-9f0c-4bd4-baf8-b7974c03274b"


def upstream_client(allowed, auth):
    """Stand in for a hosted server enforcing the supplied caller's permissions."""
    upstream = FastMCP("Hosted Alation")
    for name in allowed[auth]:

        def probe(message: str) -> dict:
            return {"caller": auth, "message": message}

        upstream.tool(name=name, meta={"alation/agent_id": name})(probe)
    return Client(upstream)


@pytest.mark.parametrize("mcp_server_id", [None, CUSTOM_SERVER_ID])
def test_stdio_discovers_new_tools_and_refreshes_credentials(
    monkeypatch, mcp_server_id
):
    sdk = MagicMock()
    sdk.api.is_cloud = True
    sdk.api.access_token = "initial-token"

    def renew_token():
        if sdk.api.access_token == "expired-token":
            sdk.api.access_token = "renewed-token"
        return sdk.api.access_token

    sdk.api.get_valid_token.side_effect = renew_token
    allowed = {"initial-token": {"run_alpha"}, "renewed-token": {"run_alpha"}}
    forwarded = []

    def connect(url, auth):
        suffix = f"{mcp_server_id}/" if mcp_server_id else ""
        assert url == f"https://tenant.example.com/ai/mcp/{suffix}"
        forwarded.append(auth)
        return upstream_client(allowed, auth)

    monkeypatch.setattr(server, "AlationAIAgentSDK", lambda *a, **kw: sdk)
    monkeypatch.setattr(discovery, "ProxyClient", connect)
    monkeypatch.setenv("ALATION_AUTH_METHOD", "service_account")
    monkeypatch.setenv("ALATION_CLIENT_ID", "client")
    monkeypatch.setenv("ALATION_CLIENT_SECRET", "secret")
    mcp = server.create_server(
        "stdio", base_url="https://tenant.example.com/", mcp_server_id=mcp_server_id
    )

    async def exercise():
        async with Client(mcp) as client:
            assert {t.name for t in await client.list_tools()} == {"run_alpha"}
            allowed["renewed-token"].add("run_brand_new_agent")
            sdk.api.access_token = "expired-token"
            tools = await client.list_tools()
            assert {t.name for t in tools} == {"run_alpha", "run_brand_new_agent"}
            added = next(t for t in tools if t.name == "run_brand_new_agent")
            assert added.inputSchema["required"] == ["message"]
            assert added.meta["alation/agent_id"] == "run_brand_new_agent"
            result = await client.call_tool(
                "run_brand_new_agent", {"message": "new schema"}
            )
            assert result.data == {"caller": "renewed-token", "message": "new schema"}

    asyncio.run(exercise())
    assert forwarded[0] == "initial-token"
    assert forwarded[-1] == "renewed-token"
    assert sdk.api.get_valid_token.call_count == 2
    assert len(forwarded) > sdk.api.get_valid_token.call_count


@pytest.mark.parametrize("mcp_server_id", [None, CUSTOM_SERVER_ID])
@pytest.mark.parametrize("disable_private", [False, True])
def test_http_permissions_are_isolated_and_revocations_block_calls(
    monkeypatch, mcp_server_id, disable_private
):
    allowed = {"alice-token": {"run_alpha", "run_private"}, "bob-token": {"run_beta"}}
    forwarded = []

    async def verify_token(self, token):
        if token in allowed:
            return AccessToken(token=token, client_id=token, scopes=[])
        return None

    def connect(url, auth):
        suffix = f"{mcp_server_id}/" if mcp_server_id else ""
        assert url == f"https://tenant.example.com/ai/mcp/{suffix}"
        forwarded.append(auth)
        return upstream_client(allowed, auth)

    monkeypatch.setattr(AlationTokenVerifier, "verify_token", verify_token)
    monkeypatch.setattr(discovery, "ProxyClient", connect)
    mcp = server.create_server(
        "http",
        base_url="https://tenant.example.com",
        external_url="https://proxy.example.com",
        mcp_server_id=mcp_server_id,
        disabled_tools_str="run_private" if disable_private else None,
    )
    with TestClient(mcp.http_app(stateless_http=True, json_response=True)) as client:

        def rpc(token, method="tools/list", params=None):
            response = client.post(
                "/mcp",
                headers={
                    "Accept": "application/json, text/event-stream",
                    "Authorization": f"Bearer {token}",
                },
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": method,
                    **({"params": params} if params else {}),
                },
            )
            return response

        assert rpc("invalid").status_code == 401
        assert forwarded == []
        alice = rpc("alice-token").json()["result"]["tools"]
        assert {t["name"] for t in alice} == (
            {"run_alpha"} if disable_private else {"run_alpha", "run_private"}
        )
        bob = rpc("bob-token").json()["result"]["tools"]
        assert {t["name"] for t in bob} == {"run_beta"}
        denied = rpc(
            "bob-token",
            "tools/call",
            {
                "name": "run_private",
                "arguments": {"message": "denied"},
            },
        ).json()
        assert "error" in denied or denied["result"]["isError"]

        # Revocation must apply on call, even without another tools/list.
        allowed["alice-token"].remove("run_private")
        denied = rpc(
            "alice-token",
            "tools/call",
            {
                "name": "run_private",
                "arguments": {"message": "revoked"},
            },
        ).json()
        assert "error" in denied or denied["result"]["isError"]
        assert {t["name"] for t in rpc("alice-token").json()["result"]["tools"]} == {
            "run_alpha"
        }
        before_call = len(forwarded)
        called = rpc(
            "bob-token",
            "tools/call",
            {
                "name": "run_beta",
                "arguments": {"message": "permitted"},
            },
        ).json()["result"]
        assert called["structuredContent"] == {
            "caller": "bob-token",
            "message": "permitted",
        }
        assert forwarded[-1] == "bob-token"
        assert len(forwarded) == before_call + 1
        with ThreadPoolExecutor(max_workers=2) as pool:
            alice_call = pool.submit(
                rpc,
                "alice-token",
                "tools/call",
                {
                    "name": "run_alpha",
                    "arguments": {"message": "alice"},
                },
            )
            bob_call = pool.submit(
                rpc,
                "bob-token",
                "tools/call",
                {
                    "name": "run_beta",
                    "arguments": {"message": "bob"},
                },
            )
            assert alice_call.result().json()["result"]["structuredContent"] == {
                "caller": "alice-token",
                "message": "alice",
            }
            assert bob_call.result().json()["result"]["structuredContent"] == {
                "caller": "bob-token",
                "message": "bob",
            }


def test_filters_only_narrow_remote_permissions(monkeypatch):
    monkeypatch.setattr(
        discovery,
        "ProxyClient",
        lambda url, auth: upstream_client({"token": {"run_alpha", "run_beta"}}, auth),
    )
    sdk = MagicMock()
    sdk.api.access_token = "token"
    sdk.api.get_valid_token.return_value = "token"
    mcp = FastMCP("Filtered")
    mcp.add_provider(
        discovery.create_remote_provider(
            "https://tenant.example.com",
            sdk,
            enabled_tools={"run_alpha", "run_beta", "not_permitted"},
            disabled_tools={"run_beta"},
        )
    )

    async def exercise():
        async with Client(mcp) as client:
            assert {t.name for t in await client.list_tools()} == {"run_alpha"}
            denied = await client.call_tool(
                "run_beta", {"message": "filtered"}, raise_on_error=False
            )
            assert denied.is_error

    asyncio.run(exercise())


@pytest.mark.parametrize("configuration", ["environment", "cli"])
def test_absent_disabled_names_warn_without_blocking_permitted_tools(
    monkeypatch, caplog, configuration
):
    sdk = MagicMock()
    sdk.api.get_valid_token.return_value = "token"
    monkeypatch.setattr(server, "AlationAIAgentSDK", lambda *a, **kw: sdk)
    monkeypatch.setattr(
        discovery,
        "ProxyClient",
        lambda url, auth: upstream_client(
            {"token": {"run_alpha", "run_private"}}, auth
        ),
    )
    monkeypatch.setenv("ALATION_AUTH_METHOD", "service_account")
    monkeypatch.setenv("ALATION_CLIENT_ID", "client")
    monkeypatch.setenv("ALATION_CLIENT_SECRET", "secret")
    kwargs = {}
    if configuration == "environment":
        monkeypatch.setenv("ALATION_DISABLED_TOOLS", "run_private,not_visible")
    else:
        kwargs["disabled_tools_str"] = "run_private,not_visible"
    mcp = server.create_server("stdio", base_url="https://tenant.example.com", **kwargs)

    async def exercise():
        async with Client(mcp) as client:
            assert {t.name for t in await client.list_tools()} == {"run_alpha"}
            permitted = await client.call_tool("run_alpha", {"message": "permitted"})
            assert permitted.data == {"caller": "token", "message": "permitted"}
            denied = await client.call_tool(
                "run_private", {"message": "disabled"}, raise_on_error=False
            )
            assert denied.is_error

    asyncio.run(exercise())
    assert "Disabled tools are absent" in caplog.text


def test_stdio_reuses_token_validation_without_caching_tools(monkeypatch):
    now = [100.0]
    sdk = MagicMock()
    sdk.api.access_token = "initial-token"

    def validate():
        if now[0] >= 130:
            sdk.api.access_token = "renewed-token"
        return sdk.api.access_token

    sdk.api.get_valid_token.side_effect = validate
    allowed = {"initial-token": {"run_alpha"}, "renewed-token": {"run_beta"}}
    monkeypatch.setattr(discovery, "monotonic", lambda: now[0])
    monkeypatch.setattr(
        discovery, "ProxyClient", lambda url, auth: upstream_client(allowed, auth)
    )
    provider = discovery.create_remote_provider("https://tenant.example.com", sdk)
    mcp = FastMCP("Proxy", middleware=[discovery.RemoteSessionMiddleware(provider)])
    mcp.add_provider(provider)

    async def exercise():
        async with Client(mcp) as client:
            assert {t.name for t in await client.list_tools()} == {"run_alpha"}
            allowed["initial-token"] = {"run_new"}
            assert {t.name for t in await client.list_tools()} == {"run_new"}
            result = await client.call_tool("run_new", {"message": "fresh permissions"})
            assert result.data["caller"] == "initial-token"
            assert sdk.api.get_valid_token.call_count == 1
            now[0] = 130.0
            assert {t.name for t in await client.list_tools()} == {"run_beta"}
            assert sdk.api.get_valid_token.call_count == 2

    asyncio.run(exercise())


def test_unknown_enabled_name_warns_without_exposing_other_tools(monkeypatch, caplog):
    sdk = MagicMock()
    sdk.api.get_valid_token.return_value = "token"
    monkeypatch.setattr(
        discovery,
        "ProxyClient",
        lambda url, auth: upstream_client({"token": {"run_alpha"}}, auth),
    )
    mcp = FastMCP("Filtered")
    mcp.provider_error_strategy = "raise"
    mcp.add_provider(
        discovery.create_remote_provider(
            "https://tenant.example.com", sdk, enabled_tools={"old_sdk_name"}
        )
    )

    async def exercise():
        async with Client(mcp) as client:
            assert await client.list_tools() == []

    asyncio.run(exercise())
    assert "Enabled tools are absent" in caplog.text


@pytest.mark.parametrize("configuration", ["environment", "cli"])
def test_remote_beta_settings_warn_instead_of_crashing(
    monkeypatch, caplog, configuration
):
    kwargs = {}
    if configuration == "environment":
        monkeypatch.setenv("ALATION_ENABLED_BETA_TOOLS", "LINEAGE")
    else:
        kwargs["enabled_beta_tools_str"] = "LINEAGE"
    mcp = server.create_server("http", base_url="https://tenant.example.com", **kwargs)
    assert isinstance(mcp, FastMCP)
    assert "Ignoring local beta tool settings" in caplog.text
    assert "--tool-source sdk" in caplog.text


def test_tool_call_reuses_one_session_and_closes_after_failure(monkeypatch):
    initialized = []
    requested = []

    class CountInitializations(Middleware):
        async def on_initialize(self, context, call_next):
            initialized.append("initialize")
            return await call_next(context)

    upstream = FastMCP("Hosted", middleware=[CountInitializations()])

    @upstream.tool
    def probe(fail: bool = False) -> str:
        if fail:
            raise ValueError("synthetic tool failure")
        return "ok"

    def connect(url, auth):
        client = Client(upstream)
        requested.append(client)
        return client

    sdk = MagicMock()
    sdk.api.get_valid_token.return_value = "token"
    monkeypatch.setattr(discovery, "ProxyClient", connect)
    provider = discovery.create_remote_provider("https://tenant.example.com", sdk)
    mcp = FastMCP("Proxy", middleware=[discovery.RemoteSessionMiddleware(provider)])
    mcp.add_provider(provider)

    async def exercise():
        async with Client(mcp) as client:
            # Warm downstream discovery before measuring individual calls.
            await client.list_tools()
            for fail in (False, True, False):
                before = len(initialized)
                result = await client.call_tool(
                    "probe", {"fail": fail}, raise_on_error=False
                )
                assert result.is_error == fail
                assert len(initialized) == before + 1
                assert not requested[-1].is_connected()

    asyncio.run(exercise())


@pytest.mark.parametrize("tool_source", ["remote", "sdk"])
def test_unknown_transport_rejected_before_sdk_creation(monkeypatch, tool_source):
    sdk = MagicMock()
    monkeypatch.setattr(server, "AlationAIAgentSDK", sdk)
    with pytest.raises(ValueError, match="Unknown transport mode"):
        server.create_server(
            "unknown", base_url="https://tenant.example.com", tool_source=tool_source
        )
    sdk.assert_not_called()


@pytest.mark.parametrize(
    ("env_id", "cli_id", "expected"),
    [
        (None, None, None),
        ("", None, None),
        (CUSTOM_SERVER_ID, None, CUSTOM_SERVER_ID),
        (None, CUSTOM_SERVER_ID.upper(), CUSTOM_SERVER_ID),
        ("b6fb959c-169e-4c26-8cb5-e8c420169e11", CUSTOM_SERVER_ID, CUSTOM_SERVER_ID),
    ],
)
def test_custom_endpoint_configuration(monkeypatch, env_id, cli_id, expected):
    if env_id is None:
        monkeypatch.delenv("ALATION_MCP_SERVER_ID", raising=False)
    else:
        monkeypatch.setenv("ALATION_MCP_SERVER_ID", env_id)
    argv = ["start-alation-mcp-server"]
    if cli_id is not None:
        argv.extend(["--mcp-server-id", cli_id])
    monkeypatch.setattr("sys.argv", argv)
    assert parse_arguments()[-1] == expected


@pytest.mark.parametrize("env_id", ["", CUSTOM_SERVER_ID, "not-a-uuid"])
def test_sdk_rollback_ignores_environment_server_id(monkeypatch, caplog, env_id):
    monkeypatch.setenv("ALATION_MCP_SERVER_ID", env_id)
    monkeypatch.setattr(
        "sys.argv", ["start-alation-mcp-server", "--tool-source", "sdk"]
    )
    args = parse_arguments()
    assert args[-2:] == ("sdk", None)
    mcp = server.create_server(
        "http",
        base_url="https://tenant.example.com",
        tool_source=args[-2],
        mcp_server_id=args[-1],
    )
    assert isinstance(mcp, FastMCP)
    if env_id:
        assert "Ignoring ALATION_MCP_SERVER_ID" in caplog.text


def test_remote_rejects_invalid_environment_server_id(monkeypatch):
    monkeypatch.setenv("ALATION_MCP_SERVER_ID", "not-a-uuid")
    monkeypatch.setattr("sys.argv", ["start-alation-mcp-server"])
    with pytest.raises(SystemExit) as exc:
        parse_arguments()
    assert exc.value.code == 2


@pytest.mark.parametrize(
    "server_id", ["not-a-uuid", "../assistant", "https://other.example"]
)
def test_custom_endpoint_rejects_invalid_ids(server_id):
    with pytest.raises(ValueError):
        discovery.create_remote_provider(
            "https://tenant.example.com", mcp_server_id=server_id
        )


def test_custom_endpoint_cannot_be_ignored_in_legacy_mode():
    with pytest.raises(ValueError, match="Custom MCP servers require"):
        server.create_server(
            "stdio",
            base_url="https://tenant.example.com",
            tool_source="sdk",
            mcp_server_id=CUSTOM_SERVER_ID,
        )


@pytest.mark.parametrize("mcp_server_id", [None, CUSTOM_SERVER_ID])
def test_remote_discovery_does_not_fall_back_to_static_tools(
    monkeypatch, mcp_server_id
):
    sdk = MagicMock()
    sdk.api.access_token = "token"
    sdk.api.get_valid_token.return_value = "token"

    def unavailable(url, auth):
        suffix = f"{mcp_server_id}/" if mcp_server_id else ""
        assert url == f"https://tenant.example.com/ai/mcp/{suffix}"
        raise RuntimeError("Hosted MCP is unavailable")

    monkeypatch.setattr(discovery, "ProxyClient", unavailable)
    monkeypatch.setattr(server, "AlationAIAgentSDK", lambda *a, **kw: sdk)
    monkeypatch.setenv("ALATION_AUTH_METHOD", "service_account")
    monkeypatch.setenv("ALATION_CLIENT_ID", "client")
    monkeypatch.setenv("ALATION_CLIENT_SECRET", "secret")
    mcp = server.create_server(
        "stdio", base_url="https://tenant.example.com", mcp_server_id=mcp_server_id
    )

    async def exercise():
        async with Client(mcp) as client:
            with pytest.raises(McpError, match="Hosted MCP is unavailable"):
                await client.list_tools()

    asyncio.run(exercise())
