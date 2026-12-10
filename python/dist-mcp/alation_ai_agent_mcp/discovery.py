"""Discover and execute MCP tools with the caller's Alation permissions."""

from uuid import UUID

import anyio
from alation_ai_agent_sdk import AlationAIAgentSDK
from fastmcp.server.dependencies import get_access_token
from fastmcp.server.providers.proxy import ProxyClient, ProxyProvider
from fastmcp.server.transforms import Visibility


def create_remote_provider(
    base_url: str,
    sdk: AlationAIAgentSDK | None = None,
    enabled_tools: set[str] | None = None,
    disabled_tools: set[str] | None = None,
    mcp_server_id: str | None = None,
) -> ProxyProvider:
    """Proxy to hosted MCP without caching permission-specific component lists."""
    endpoint = f"{base_url.rstrip('/')}/ai/mcp/"
    if mcp_server_id is not None:
        endpoint += f"{UUID(mcp_server_id)}/"
    auth_lock = anyio.Lock()

    async def client_factory() -> ProxyClient:
        if sdk is not None:
            # Reuse the SDK's token validation and renewal, off the event loop.
            async with auth_lock:
                await anyio.to_thread.run_sync(sdk.api._with_valid_auth)
                token = sdk.api.access_token
        else:
            caller = get_access_token()
            token = caller.token if caller else None
        if not token:
            raise RuntimeError("Alation authentication is required for MCP discovery.")
        return ProxyClient(endpoint, auth=token)

    # The default cache is shared across callers, including tools/call lookups.
    # Permission-specific metadata must be fetched with the current credentials.
    provider = ProxyProvider(client_factory, cache_ttl=0)
    if enabled_tools:
        provider.add_transform(Visibility(False, components={"tool"}, match_all=True))
        provider.add_transform(
            Visibility(True, components={"tool"}, names=enabled_tools)
        )
    if disabled_tools:
        provider.add_transform(
            Visibility(False, components={"tool"}, names=disabled_tools)
        )
    return provider
