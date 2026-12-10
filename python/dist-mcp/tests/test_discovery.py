"""Regression coverage for permission-aware hosted MCP discovery."""

import asyncio
from unittest.mock import MagicMock

import pytest
from fastmcp import Client, FastMCP
from fastmcp.server.auth import AccessToken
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

    sdk.api._with_valid_auth.side_effect = renew_token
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
    assert sdk.api._with_valid_auth.call_count == len(forwarded)


@pytest.mark.parametrize("mcp_server_id", [None, CUSTOM_SERVER_ID])
def test_http_permissions_are_isolated_and_revocations_block_calls(
    monkeypatch, mcp_server_id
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
        assert {t["name"] for t in alice} == {"run_alpha", "run_private"}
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


def test_filters_only_narrow_remote_permissions(monkeypatch):
    monkeypatch.setattr(
        discovery,
        "ProxyClient",
        lambda url, auth: upstream_client({"token": {"run_alpha", "run_beta"}}, auth),
    )
    sdk = MagicMock()
    sdk.api.access_token = "token"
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


@pytest.mark.parametrize(
    ("env_id", "cli_id", "expected"),
    [
        (None, None, None),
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
