"""
Utility functions for Alation MCP Server.

This module provides common utilities used across the MCP server:

- Argument parsing and configuration management
- Logging setup and server validation
- Tool configuration parsing (disabled/enabled tools)
- Environment variable handling

The utilities are designed to be transport-agnostic and work for both
STDIO and HTTP modes of the MCP server.
"""

import argparse
import logging
import os
from importlib.metadata import PackageNotFoundError, version
from uuid import UUID

from alation_ai_agent_sdk import (
    AlationAIAgentSDK,
    csv_str_to_tool_list,
)

logger = logging.getLogger("alation.mcp.server")


MCP_SERVER_VERSION = "UNKNOWN"
try:
    MCP_SERVER_VERSION = version("alation_ai_agent_mcp")
except PackageNotFoundError:
    pass


def setup_logging() -> None:
    """Set up logging configuration for the MCP server."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )


def get_base_url(base_url_override: str | None = None) -> str:
    """
    Get the Alation base URL from CLI argument or environment variable.

    Args:
        base_url_override: Optional base URL override from command line

    Returns:
        str: The Alation base URL

    Raises:
        ValueError: If no base URL is provided
    """
    base_url = base_url_override or os.getenv("ALATION_BASE_URL")
    if not base_url:
        raise ValueError(
            "Missing Alation base URL. Provide via --base-url argument or ALATION_BASE_URL environment variable"
        )
    return base_url


def parse_arguments() -> tuple[
    str,
    str | None,
    str | None,
    str | None,
    str | None,
    str,
    int,
    str | None,
    str,
    str,
    str | None,
]:
    """
    Parse command-line arguments for the MCP server.

    Returns:
        Tuple of (transport, base_url, enabled_tools_str, disabled_tools_str, enabled_beta_tools_str, host, port, external_url, token_verification, tool_source, mcp_server_id)
    """
    parser = argparse.ArgumentParser(description="Alation MCP Server")
    parser.add_argument(
        "--mcp-server-id",
        type=UUID,
        default=None,
        help="Custom MCP server UUID at /ai/mcp/<uuid>/ (or ALATION_MCP_SERVER_ID)",
    )
    parser.add_argument(
        "--tool-source",
        choices=["remote", "sdk"],
        default="remote",
        help="Permission-aware hosted MCP tools (default), or legacy SDK tools",
    )
    parser.add_argument(
        "--transport",
        type=str,
        choices=["stdio", "http"],
        default="stdio",
        help="Transport mode: 'stdio' for MCP clients or 'http' for web server (default: stdio)",
    )
    parser.add_argument(
        "--base-url",
        type=str,
        help="Alation instance base URL (can also be set via ALATION_BASE_URL env var)",
        required=False,
    )
    parser.add_argument(
        "--enabled-tools",
        type=str,
        help="Comma-separated list of tools to enable",
        required=False,
    )
    parser.add_argument(
        "--disabled-tools",
        type=str,
        help="Comma-separated list of tools to disable",
        required=False,
    )
    parser.add_argument(
        "--enabled-beta-tools",
        type=str,
        help="Comma-separated list of beta tools to enable",
        required=False,
    )
    parser.add_argument(
        "--host",
        type=str,
        default="127.0.0.1",
        help="Host to bind HTTP server to (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="Port to bind HTTP server to (default: 8000)",
    )
    parser.add_argument(
        "--external-url",
        type=str,
        help="External URL for the MCP server (for OAuth resource_server_url). Can also be set via MCP_EXTERNAL_URL env var. If not provided, defaults to http://host:port",
        required=False,
    )
    parser.add_argument(
        "--token-verification",
        type=str,
        default="opaque",
        choices=["jwt", "opaque"],
        help="Token verification method (default: opaque)",
        required=False,
    )
    # Uses parse_known_args() to prevent exit(2) when there are unknown arguments
    args = parser.parse_known_args()[0]

    if args.mcp_server_id is None:
        env_server_id = os.getenv("ALATION_MCP_SERVER_ID") or None
        if env_server_id is not None:
            if args.tool_source == "sdk":
                logger.warning("Ignoring ALATION_MCP_SERVER_ID in SDK mode.")
            else:
                try:
                    args.mcp_server_id = UUID(env_server_id)
                except ValueError:
                    parser.error("ALATION_MCP_SERVER_ID must be a UUID")

    # Get external URL from CLI arg or environment variable
    external_url = args.external_url or os.getenv("MCP_EXTERNAL_URL")

    return (
        args.transport,
        args.base_url,
        args.enabled_tools,
        args.disabled_tools,
        args.enabled_beta_tools,
        args.host,
        args.port,
        external_url,
        args.token_verification,
        args.tool_source,
        str(args.mcp_server_id) if args.mcp_server_id is not None else None,
    )


def validate_cloud_instance(alation_sdk: AlationAIAgentSDK) -> None:
    """
    Validate that the Alation instance is a cloud instance.

    Args:
        alation_sdk: Initialized Alation SDK instance

    Raises:
        RuntimeError: If instance is confirmed to be on-prem
    """
    is_cloud = getattr(alation_sdk.api, "is_cloud", None)
    if is_cloud is not None and not is_cloud:
        raise RuntimeError(
            "This Alation instance is on-prem. MCP tools require a cloud instance."
        )


def log_initialization_info(
    alation_sdk: AlationAIAgentSDK, mcp_server_version: str
) -> None:
    """
    Log initialization information for the MCP server.

    Args:
        alation_sdk: Initialized Alation SDK instance
        mcp_server_version: Version of the MCP server
    """
    alation_version = getattr(alation_sdk.api, "alation_release_name", None)
    logger.info(
        f"Alation MCP Server initializing | Alation version: {alation_version} | "
        f"dist_version: mcp-{mcp_server_version}"
    )


def get_tool_configuration(
    enabled_tools_str: str | None = None,
    disabled_tools_str: str | None = None,
    enabled_beta_tools_str: str | None = None,
) -> tuple[list[str], list[str], list[str]]:
    """
    Get tool configuration from environment variables or provided parameters.

    Args:
        enabled_tools_str: Optional comma-separated string of enabled tools
        disabled_tools_str: Optional comma-separated string of disabled tools
        enabled_beta_tools_str: Optional comma-separated string of enabled beta tools

    Returns:
        tuple: (tools_enabled, tools_disabled, beta_tools_enabled)
    """
    tools_enabled = csv_str_to_tool_list(
        enabled_tools_str
        if enabled_tools_str is not None
        else os.getenv("ALATION_ENABLED_TOOLS")
    )
    tools_disabled = csv_str_to_tool_list(
        disabled_tools_str
        if disabled_tools_str is not None
        else os.getenv("ALATION_DISABLED_TOOLS")
    )
    beta_tools_enabled = csv_str_to_tool_list(
        enabled_beta_tools_str
        if enabled_beta_tools_str is not None
        else os.getenv("ALATION_ENABLED_BETA_TOOLS")
    )

    return tools_enabled, tools_disabled, beta_tools_enabled


def prepare_server_config(
    base_url: str | None = None,
    enabled_tools_str: str | None = None,
    disabled_tools_str: str | None = None,
    enabled_beta_tools_str: str | None = None,
) -> tuple[str, list[str], list[str], list[str]]:
    """
    Prepare common server configuration.

    Args:
        base_url: Optional Alation instance base URL
        enabled_tools_str: Optional comma-separated string of enabled tools
        disabled_tools_str: Optional comma-separated string of disabled tools
        enabled_beta_tools_str: Optional comma-separated string of enabled beta tools

    Returns:
        Tuple of (base_url, tools_enabled, tools_disabled, beta_tools_enabled)
    """
    # Load server configuration
    base_url = get_base_url(base_url)

    # Get tool configuration
    tools_enabled, tools_disabled, beta_tools_enabled = get_tool_configuration(
        enabled_tools_str, disabled_tools_str, enabled_beta_tools_str
    )

    return base_url, tools_enabled, tools_disabled, beta_tools_enabled
