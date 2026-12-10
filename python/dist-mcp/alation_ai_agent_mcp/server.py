"""
Core server functionality for Alation MCP Server.

This module provides the main entry point and server creation logic for the Alation MCP Server.
It supports two transport modes:

- STDIO Mode: For direct MCP client connections using stdin/stdout (like Claude Desktop)
- HTTP Mode: For web-based access with OAuth authentication

Architecture:
- STDIO mode creates a shared SDK instance with pre-configured authentication
- HTTP mode uses per-request authentication via FastMCP's dependency injection
- Hosted MCP supplies the caller's permitted tools and executes their calls
- Explicit SDK mode retains legacy tool names for existing integrations
"""

import logging
from functools import partial

import uvicorn
from alation_ai_agent_sdk import AlationAIAgentSDK
from fastmcp import FastMCP
from fastmcp.server.auth import RemoteAuthProvider
from pydantic import AnyHttpUrl

from .auth import AlationTokenVerifier, get_stdio_auth_params
from .discovery import RemoteSessionMiddleware, create_remote_provider
from .register_tools import (
    register_tools,
)
from .utils import (
    MCP_SERVER_VERSION,
    log_initialization_info,
    parse_arguments,
    prepare_server_config,
    setup_logging,
    validate_cloud_instance,
)

logger = logging.getLogger(__name__)


def create_fastmcp_server(
    base_url: str,
    transport_mode: str = "stdio",
    token_verification: str = "opaque",
    host: str = "localhost",
    port: int = 8000,
    external_url: str | None = None,
) -> FastMCP:
    """
    Create a FastMCP server instance based on transport mode.

    This function handles only the FastMCP server creation with transport-specific
    configuration. Use create_server() for full server setup including tools.

    Args:
        base_url: Alation instance base URL
        transport_mode: Either "stdio" or "http"
        jwt_enabled: Whether JWT token verification is enabled by the server (only for HTTP mode)
        host: Host for HTTP server (only used in HTTP mode)
        port: Port for HTTP server (only used in HTTP mode)
        external_url: External URL for OAuth resource_server_url (use for production hosted MCP server)

    Returns:
        FastMCP server instance configured for the specified transport
    """
    if transport_mode == "stdio":
        # STDIO mode: Simple server without authentication
        return FastMCP(name="Alation MCP Server")

    elif transport_mode == "http":
        # HTTP mode: Server with OAuth authentication
        # Determine the resource server URL (external URL vs internal binding)
        # DESIGN DECISION: Default resource_server_url uses HTTP scheme.
        # This is intentional for local development. Production deployments should:
        # 1. Use the --external-url flag to specify HTTPS URLs, or
        # 2. Deploy behind a reverse proxy/load balancer that handles TLS termination
        resource_server_url = external_url if external_url else f"http://{host}:{port}"

        auth_provider = RemoteAuthProvider(
            token_verifier=AlationTokenVerifier(
                base_url, token_verification=token_verification
            ),
            authorization_servers=[AnyHttpUrl(base_url)],
            base_url=resource_server_url,
        )
        return FastMCP(
            name="Alation MCP Server",
            auth=auth_provider,
        )

    else:
        raise ValueError(f"Unknown transport mode: {transport_mode}")


def create_server(
    transport: str,
    base_url: str | None = None,
    enabled_tools_str: str | None = None,
    disabled_tools_str: str | None = None,
    enabled_beta_tools_str: str | None = None,
    host: str = "localhost",
    port: int = 8000,
    external_url: str | None = None,
    token_verification: str | None = "opaque",
    tool_source: str = "remote",
    mcp_server_id: str | None = None,
) -> FastMCP:
    """
    Create and configure an MCP server for the specified transport mode.

    Args:
        transport: Transport mode ("stdio" or "http")
        base_url: Optional Alation instance base URL (overrides environment variable)
        disabled_tools_str: Optional comma-separated string of disabled tools
        enabled_beta_tools_str: Optional comma-separated string of enabled beta tools
        host: Host for HTTP server (only used in HTTP mode)
        port: Port for HTTP server (only used in HTTP mode)
        external_url: External URL for OAuth resource_server_url (only used in HTTP mode)
        tool_source: Permission-aware "remote" discovery or legacy "sdk" tools.
        mcp_server_id: Optional custom MCP filter config UUID on this instance.

    Returns:
        Configured FastMCP server instance
    """
    if tool_source not in {"remote", "sdk"}:
        raise ValueError("tool_source must be 'remote' or 'sdk'")
    if mcp_server_id is not None and tool_source != "remote":
        raise ValueError("Custom MCP servers require --tool-source remote")

    # Prepare common configuration
    base_url, tools_enabled, tools_disabled, beta_tools_enabled = prepare_server_config(
        base_url, enabled_tools_str, disabled_tools_str, enabled_beta_tools_str
    )
    if tool_source == "remote" and beta_tools_enabled:
        logger.warning(
            "Ignoring local beta tool settings in remote mode. "
            "Hosted MCP controls tool availability; use --tool-source sdk "
            "to retain legacy beta tool settings."
        )

    # Create FastMCP server based on transport mode
    mcp = create_fastmcp_server(
        base_url, transport, token_verification, host, port, external_url
    )

    alation_sdk = None
    if transport == "stdio":
        # STDIO mode: Create shared SDK instance with environment-based auth
        # This SDK is reused for all tool calls to avoid repeated authentication
        auth_method, auth_params = get_stdio_auth_params()

        alation_sdk = AlationAIAgentSDK(
            base_url,
            auth_method,
            auth_params,
            dist_version=f"mcp-{MCP_SERVER_VERSION}",
        )

        validate_cloud_instance(alation_sdk)
        log_initialization_info(alation_sdk, MCP_SERVER_VERSION)

    if tool_source == "remote":
        mcp.provider_error_strategy = "raise"
        provider = create_remote_provider(
            base_url,
            sdk=alation_sdk,
            enabled_tools=set(tools_enabled),
            disabled_tools=set(tools_disabled),
            mcp_server_id=mcp_server_id,
        )
        mcp.add_provider(provider)
        mcp.add_middleware(RemoteSessionMiddleware(provider))
    else:
        register_tools(
            mcp,
            alation_sdk=alation_sdk,
            base_url=base_url,
            enabled_tools=set(tools_enabled),
            disabled_tools=set(tools_disabled),
            enabled_beta_tools=set(beta_tools_enabled),
        )

    return mcp


def run_server() -> None:
    """Entry point for running the MCP server."""
    setup_logging()

    (
        transport,
        base_url,
        enabled_tools_str,
        disabled_tools_str,
        enabled_beta_tools_str,
        host,
        port,
        external_url,
        token_verification,
        tool_source,
        mcp_server_id,
    ) = parse_arguments()

    mcp = create_server(
        transport,
        base_url,
        enabled_tools_str,
        disabled_tools_str,
        enabled_beta_tools_str,
        host,
        port,
        external_url,
        token_verification,
        tool_source,
        mcp_server_id,
    )

    if transport == "stdio":
        logger.info("Starting Alation MCP STDIO Server")
        mcp.run()
    elif transport == "http":
        logger.info(f"Starting Alation MCP HTTP Server on {host}:{port}")
        logger.info(f"OAuth authentication enabled for {base_url}")
        uvicorn.run(partial(mcp.http_app, stateless_http=True), host=host, port=port)
    else:
        raise ValueError(f"Unknown transport mode: {transport}")


if __name__ == "__main__":
    run_server()
