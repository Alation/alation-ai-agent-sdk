"""Discover and execute MCP tools with the caller's Alation permissions."""

import logging
from collections.abc import Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from contextvars import ContextVar
from time import monotonic
from uuid import UUID

import anyio
from alation_ai_agent_sdk import AlationAIAgentSDK
from fastmcp import Client
from fastmcp.server.dependencies import get_access_token
from fastmcp.server.middleware import CallNext, Middleware, MiddlewareContext
from fastmcp.server.providers.proxy import ProxyClient, ProxyProvider
from fastmcp.server.transforms import Visibility
from fastmcp.tools import Tool, ToolResult
from mcp.types import CallToolRequestParams

logger = logging.getLogger(__name__)


class RemoteMCPProvider(ProxyProvider):
    """Validate tool filters and share a connection within one tool call."""

    def __init__(
        self,
        client_factory: Callable[[], Awaitable[Client]],
        enabled_tools: set[str],
        disabled_tools: set[str],
    ):
        self._new_client = client_factory
        self._request_client: ContextVar[Client | None] = ContextVar(
            "alation_mcp_request_client", default=None
        )
        self.enabled_tools = enabled_tools
        self.disabled_tools = disabled_tools
        # Never reuse permission-specific metadata across requests or callers.
        super().__init__(self._client_for_request, cache_ttl=0)

    async def _client_for_request(self) -> Client:
        client = self._request_client.get()
        return client if client is not None else await self._new_client()

    @asynccontextmanager
    async def request_session(self):
        """Keep lookup and execution on one fresh, caller-specific session."""
        async with await self._new_client() as client:
            token = self._request_client.set(client)
            try:
                yield
            finally:
                self._request_client.reset(token)

    async def _list_tools(self) -> Sequence[Tool]:
        tools = await super()._list_tools()
        names = {tool.name for tool in tools}
        unknown_disabled = self.disabled_tools - names
        if unknown_disabled:
            logger.warning(
                "Disabled tools are absent from the caller's hosted MCP tool list: "
                "%s. They are already hidden for this caller; "
                "filters use exact hosted tool names.",
                ", ".join(sorted(unknown_disabled)),
            )
        unknown_enabled = self.enabled_tools - names
        if unknown_enabled:
            logger.warning(
                "Enabled tools are absent from the caller's hosted MCP tool list: %s. "
                "Use hosted tool names or --tool-source sdk for legacy names.",
                ", ".join(sorted(unknown_enabled)),
            )
        return tools


class RemoteSessionMiddleware(Middleware):
    """Close each upstream connection after its downstream tool call."""

    def __init__(self, provider: RemoteMCPProvider):
        self.provider = provider

    async def on_call_tool(
        self,
        context: MiddlewareContext[CallToolRequestParams],
        call_next: CallNext[CallToolRequestParams, ToolResult],
    ) -> ToolResult:
        async with self.provider.request_session():
            return await call_next(context)


def create_remote_provider(
    base_url: str,
    sdk: AlationAIAgentSDK | None = None,
    enabled_tools: set[str] | None = None,
    disabled_tools: set[str] | None = None,
    mcp_server_id: str | None = None,
) -> RemoteMCPProvider:
    """Proxy to hosted MCP without caching permission-specific component lists."""
    endpoint = f"{base_url.rstrip('/')}/ai/mcp/"
    if mcp_server_id is not None:
        endpoint += f"{UUID(mcp_server_id)}/"
    auth_lock = anyio.Lock()
    cached_token: str | None = None
    next_validation = 0.0

    async def client_factory() -> Client:
        nonlocal cached_token, next_validation
        if sdk is not None:
            # Hosted MCP validates every request. Briefly cache introspection,
            # never permissions, and notice tokens replaced by other SDK calls.
            async with auth_lock:
                if (
                    cached_token is None
                    or sdk.api.access_token != cached_token
                    or monotonic() >= next_validation
                ):
                    cached_token = await anyio.to_thread.run_sync(
                        sdk.api.get_valid_token
                    )
                    next_validation = monotonic() + 30.0
                token = cached_token
        else:
            caller = get_access_token()
            token = caller.token if caller else None
        if not token:
            raise RuntimeError("Alation authentication is required for MCP discovery.")
        return ProxyClient(endpoint, auth=token)

    provider = RemoteMCPProvider(
        client_factory, enabled_tools or set(), disabled_tools or set()
    )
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
