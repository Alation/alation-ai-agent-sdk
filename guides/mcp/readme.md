# Alation AI Agent SDK - Model Context Protocol (MCP) Integration

This directory contains documentation for working with the Alation AI Agent SDK's Model Context Protocol (MCP) server implementation, which enables seamless integration between Alation's catalog and various AI assistants and frameworks.

## Overview

The Model Context Protocol (MCP) server in this SDK allows AI agents to access Alation metadata and content through natural language queries. The server supports multiple transport modes for different use cases:

### Transport Modes

- **STDIO Mode**: Direct integration with MCP clients (Claude Desktop, Cursor, etc.)
- **HTTP Mode**: RESTful API with OAuth authentication for web applications and microservices

## Quick Start

For quick testing and validation of the MCP server:
- [Testing with MCP Inspector](./testing_with_mcp_inspector.md) - Step-by-step guide for testing your server in STDIO mode
- [HTTP Mode Guide](./http_mode.md) - Complete guide for HTTP mode setup and usage
- [Known Issues](./known_issues.md) - Solutions for common problems (SSL certificates, VPN issues, etc.)

## Client Integrations

### STDIO Mode (Traditional MCP)
Documentation for integrating with MCP clients:
- [Claude Desktop Integration](./claude_desktop.md) - Desktop app integration
- [LibreChat Integration](./librechat.md) - Open-source ChatGPT alternative  
- [Code Editor Integration](./code_editors.md) - VS Code, Cursor integration

## Server Modes

### STDIO Mode (Traditional MCP)
- **Use case**: Direct MCP client connections
- **Authentication**: Environment variables (refresh token or service account)
- **Clients**: Claude Desktop, Cursor, LibreChat, MCP Inspector
- **Protocol**: Standard MCP over stdin/stdout

### HTTP Mode (Web API)
- **Use case**: Web applications, microservices, API integrations
- **Authentication**: OAuth bearer tokens per request
- **Clients**: Azure Copilot, LibreChat, VS Code
- **Protocol**: MCP-over-HTTP with RESTful endpoints

## Features and Tools

MCP 2.0 changes the default tool contracts. Review existing filters before
upgrading, or add `--tool-source sdk` to retain the 1.x behaviour. In remote mode,
absent disabled names warn without blocking permitted tools; unknown enabled
names warn and remain excluded. Filters use exact hosted names, so review renamed
tools during migration. Local beta settings warn and apply only in SDK mode.
See the [2.0 migration notes](../../python/dist-mcp/README.md#upgrading-to-20).

By default, the local server discovers tools from your instance's hosted
`/ai/mcp/` endpoint using the caller's credentials. It reflects the caller's
available tools, including custom agents exposed through MCP, on each
`tools/list` request. Refresh tools in your client after publication or permission
changes if the client caches its tool list.

Tool calls use the hosted schema and the same credentials. HTTP mode keeps each
caller's tools separate. Optional enabled/disabled lists use hosted tool names
and only narrow access. Each tool call checks current permissions and shares one
upstream session for lookup and execution; sessions close after each call.

To use a custom server hosted at `/ai/mcp/<uuid>/`, pass
`--mcp-server-id "<uuid>"` or set `ALATION_MCP_SERVER_ID`. Discovery and execution
both use that server's selected tools and parameter bindings. This option works
in both transport modes.

Existing integrations that need the old SDK names can start the server with
`--tool-source sdk`. These legacy tools include:

- **`alation_context`** - Retrieve contextual information from Alation's catalog using natural language
- **`alation_bulk_retrieval`** - Retrieve multiple catalog objects
- **`get_data_products`** - Access data products information
- **`get_lineage`** - Retrieve data lineage information
- **`check_data_quality`** - Assess data quality metrics
- **`generate_data_product`** - Create new data products
- **`get_custom_fields_definitions`** - Retrieve custom field definitions
- **`get_data_dictionary_instructions`** - Get data dictionary setup instructions

## Configuration

The MCP server requires the following environment variables:

### For STDIO Mode (Traditional MCP Clients)

#### Service Account Authentication
```bash
export ALATION_BASE_URL="https://your-alation-instance.com"
export ALATION_AUTH_METHOD="service_account"
export ALATION_CLIENT_ID="your-client-id"
export ALATION_CLIENT_SECRET="your-client-secret"
```

### For HTTP Mode (Web API)

HTTP mode uses per-request authentication via OAuth bearer tokens. Set up the base configuration:

```bash
export ALATION_BASE_URL="https://your-alation-instance.com"

# Optional: External URL for OAuth (production deployments)
export MCP_EXTERNAL_URL="https://your-load-balancer.com"
```

**Authentication Flow for HTTP Mode:**
1. Client obtains access token from Alation OAuth endpoint
2. Client includes token as `Authorization: Bearer <token>` header
3. Server validates token against Alation instance for each request

### Optional Configuration (Both Modes)

```bash
# Tool configuration
export ALATION_DISABLED_TOOLS="tool1,tool2"  # Disable specific tools
# Legacy SDK mode only (--tool-source sdk):
export ALATION_ENABLED_BETA_TOOLS="LINEAGE"
```

> **Note:** Service account credentials can only be created by Alation admins. If you cannot obtain service account credentials, use user account authentication instead. See [User Account Authentication Guide](../authentication.md#user-account-authentication) for details.

## Getting Started

### STDIO Mode
Start the server for MCP client connections:
```bash
start-alation-mcp-server
```

### HTTP Mode  
Start the server as a web API:
```bash
start-alation-mcp-server --transport http --host 0.0.0.0 --port 8000
```

See the specific client guides for detailed integration steps.
