# MCP Integration

The SDK includes built-in support for the Model Context Protocol (MCP), which enables AI models to retrieve knowledge from Alation during inference.

This package provides an MCP server that exposes Alation Data Catalog capabilities to AI agents with support for multiple transport modes.

## Upgrading to 2.0

Version 2.0 changes the default tool names, schemas and execution path to hosted
MCP. Review existing enabled/disabled lists before upgrading. To retain the 1.x
tool contracts and local beta settings, add `--tool-source sdk`.

**Disabled tools must use exact hosted names in remote mode.** Legacy SDK names
are not translated. Disabled names absent from the caller's upstream tool list
are already hidden and generate a warning; they do not block permitted tools.
Review renamed tools when migrating: disabling a legacy SDK name does not disable
its hosted equivalent. Unknown enabled names generate a warning and remain excluded.

`ALATION_ENABLED_BETA_TOOLS` and `--enabled-beta-tools` generate a warning in
remote mode instead of stopping startup. They do not affect hosted tools; use
`--tool-source sdk` to retain their previous behaviour.

### Changelog

- **MCP 2.0.0:** discover permitted hosted tools by default; support custom server
  UUIDs; apply caller-specific tool filters; reuse one upstream session per tool call
  without caching tool lists across requests.
- **SDK 1.1.0:** add the public `sdk.api.get_valid_token()` method. MCP 2.0 requires
  SDK `>=1.1.0,<2.0.0`. Publish SDK 1.1.0 before MCP 2.0.0. CI installs both
  wheels from the same checkout, so testing does not require a PyPI release.

## Permission-aware tool discovery

By default, both STDIO and HTTP modes discover tools from your instance's hosted
`/ai/mcp/` endpoint. The server returns the tools available to the authenticated
caller, including custom agents exposed through MCP. Tool calls use the same
credentials and the hosted tool's schema.

- STDIO uses the configured service account and renews its token through the SDK.
  Token validation is reused for up to 30 seconds; hosted MCP still authenticates
  every request and enforces current permissions.
- HTTP forwards each authenticated caller's bearer token. Tool lists are not
  cached across callers.
- Publication and permission changes appear on the next `tools/list` request.
  Refresh tools in your MCP client if it caches discovery results.
- Each tool call checks the upstream list again. Lookup and execution share one
  fresh upstream session, which closes when the call finishes, including errors.
- `--enabled-tools` and `--disabled-tools` use hosted MCP tool names and can
  narrow the returned tools. They cannot grant access.
- If hosted MCP is unavailable, discovery returns an error rather than a static
  fallback list.

This changes the default tool names and schemas to match hosted MCP. For example,
the SDK's `catalog_context_search_agent` becomes `run_catalog_context_search`.
For existing prompts that require the old SDK tools, explicitly use
`--tool-source sdk`. The historical SDK configuration and beta tool options
below apply to that compatibility mode.

### Custom MCP servers

Pass the UUID from your custom server's `/ai/mcp/<uuid>/` URL:

```bash
start-alation-mcp-server --mcp-server-id "<uuid>"

# Or configure the environment:
export ALATION_MCP_SERVER_ID="<uuid>"
start-alation-mcp-server
```

This works in STDIO and HTTP modes. Discovery and tool calls both use the selected
server on `ALATION_BASE_URL`, including its tool selection, fixed parameter
bindings, and the caller's permissions. The CLI option overrides the environment
variable. Omit both to use `/ai/mcp/`. Custom servers require the default
`--tool-source remote` mode. Empty environment values use the default endpoint.
In SDK mode, an environment-sourced server ID is ignored with a warning so
`--tool-source sdk` remains a rollback path. An explicit `--mcp-server-id` still
requires remote mode.

## Legacy 1.x configuration (`--tool-source sdk`)

The following SDK tool defaults apply only to legacy SDK mode in MCP 2.0.

#### Oct 23, 2026 Update
`1.0.0` is the first stable release of the Alation AI Agent SDK.

- Requests now send an `Ai-Surface` header (default `sdk`); set `AgentSDKOptions(surface=...)` to identify your integration
- The MCP server requires `certifi>=2026.10.19`, and its Docker image refreshes the OS CA store, removing trust in the compromised eMudhra intermediate CAs
- Auth parameter objects redact secrets in their `repr()`
- Streaming and non-streaming responses handle malformed or empty payloads more gracefully

#### Jan 14, 2026 Update
`1.0.0rc3` version of the Alation AI Agent SDK is now available.

- Added `get_context_by_id` tool for semantic catalog search with custom signatures
- Removed `update_catalog_asset_metadata` and `check_job_status` tools
- Upgraded fastMCP to address security vulnerability
- Tool refactoring and endpoint updates

#### Dec 10, 2025 Update
`1.0.0rc2` version of the Alation AI Agent SDK is now available.

It deprecates the Context Tool in favor of the more capable Catalog Context Search Agent. On the practical side, Catalog Context Search Agent shares the same contract so any migrations should be straightforward.

We've committed to keep the now deprecated Context Tool as part of the SDK for the next **three months for transition**. This means you should expect to see it **removed in Feb 2026**.

The main rationale for removing the Context Tool originates from having two tools which do very similar things. When both are exposed to an LLM, the model often picks the less capable one leading to worse outcomes. By reducing the number of tools that overlap conceptually, we're avoiding the wrong tool selection.

The Catalog Context Search Agent will do all the things the Context Tool did AND more like dynamically construct the `signature` parameter which was a major bottleneck when using the Context Tool.

Our local MCP server was changed for the same reason and no longer includes Context Tool, Analyze Catalog Question, Signature Create, or Bulk Retrieval by default. The Catalog Context Search Agent will invoke these internally as needed without requiring them in scope.

If you have prompts that expect any of those specific tools, you'll need to tell the MCP server which tools you wish to have enabled (overriding the default set). This can be done as a command line argument or as an environment variable.

Reminder: If you have a narrow use case, only enable the tools that are needed for that particular case.

```bash
# As command line arguments to the MCP server command
--enabled-tools=alation_context,analyze_catalog_question,bulk_retrieval,generate_data_product,get_custom_fields_definitions,get_data_dictionary_instructions,data_product,get_signature_creation_instructions,catalog_context_search_agent,query_flow_agent,sql_query_agent

# Or as an environment variable
export ALATION_ENABLED_TOOLS='alation_context,analyze_catalog_question,bulk_retrieval,generate_data_product,get_custom_fields_definitions,get_data_dictionary_instructions,data_product,get_signature_creation_instructions,catalog_context_search_agent,query_flow_agent,sql_query_agent'
```

#### Nov 4, 2025 Update
We're excited to announce the `1.0.0rc1` version of the Alation AI Agent SDK is available.

IMPORTANT: In a breaking change `user_account` is no longer supported as an authorization mode. We recommend you migrate to `service_account` or `bearer_token` modes.

The new major version comes with several notable changes that should make the transition worth it.
- Alation Agent Studio Integration
- Remote MCP Server
- Catalog Search Context Agent
- Streaming and Chat ID Support

### Alation Agent Studio Integration

The Alation Agent Studio gives you first class support for creating and leveraging the agents your business needs. Whether you're improving catalog curation or building data-centric query agents, the Agent Studio makes it easy to create agents, hone them, and deploy them across your enterprise. It includes a number of expert tools that are ready to be used or composed together as building blocks for more complex scenarios. And any precision agents you build are available within the SDK or MCP server as tools (See `custom_agent`).

### Remote MCP Server

We've heard from a number of customers that want the flexibility of MCP servers without the responsibility of having to install or upgrade the SDK. With our remote MCP server you don't have to do any of that. After a one time MCP focused authorization setup, it can be as simple as adding a remote MCP server to your favorite MCP client like: `https://<your_instance>/ai/mcp`

Note: MCP clients and platforms are rapidly evolving. Not all of them support authorization flows the same way nor path parameters etc. If you're running into blockers, please file an Issue so we can investigate and come up with a plan. We do not support dynamic client registration so please use an MCP client that allows you to pass in a `client_id` and `client_secret`.

#### Start Here

One issue the remote MCP server solves is listing tools dynamically. This dynamic portion is doing a lot of work for us. For instance, it can filter out tools the current user cannot use or it can list brand new tools the SDK doesn't even know about.

And since the tools are resolved lazily instead of statically, it means the API contracts for those tools can also be dynamic. This avoids client server version mismatches which could otherwise break static integrations.

We will continue to support the SDK and issue new versions regularly, but if you're after a less brittle more robust integration, you should consider integrating directly with the remote MCP server as a starting place.

### Catalog Search Context Agent

In the beginning of the Agent SDK we had only one tool: Alation Context. It offered a powerful way to dynamically select the right objects and their properties to best address a particular question. It's powerful `signature` parameter made it suitable for cases even without an user question (Bulk Retrieval). At the same time we saw a fair bit of friction with LLM generated `signature` parameters being invalid or just outright wrong. And a surprising amount of usage involved no `signature` at all which frequently resulted in poor results.

We've sought to address these issues by moving from a collection of these tools (`alation_context`, `bulk_retrieval`) into an agent that performs a series of checks and heuristics to dynamically create a `signature` when needed to take advantage of your custom fields. That is our new `catalog_search_context_agent`.

This should translate into fewer instructions you need to convince these tools to play nice with each other. And at the same time increase the accuracy of calls.

### Streaming and Chat ID Support

#### Streaming

All tools now support a streaming option. Primarily this benefits our local MCP server in http mode. If your MCP clients support streaming you should now see some of the internal processing of tools and agents to give you more transparency into what is happening under the hood.

By default the SDK has streaming disabled but it can be enabled if you have a use case for it. To enable it pass a `sdk_options=AgentSDKOptions(enable_streaming=True)` argument to the `AlationAIAgentSDK` constructor. When streaming you'll need to loop over the result or yield from it to correctly handle the underlying generator.

#### Chat ID

Most of our tools and agents accept the `chat_id` parameter when invoked. Including this will associate that tool call with any other prior calls referencing the same `chat_id`. Any `chat_id` compatible tool will include a `chat_id` in the response.

## Overview

The MCP integration enables:

- Running an MCP-compatible server that provides access to Alation's context capabilities
- Making Alation metadata accessible to any MCP client
- **NEW**: HTTP mode with OAuth authentication for web-based integrations
- Traditional STDIO mode for direct MCP client connections (like Claude Desktop)

## Transport Modes

### STDIO Mode (Default)
- **Use case**: Direct integration with MCP clients like Claude Desktop, Cursor, etc.
- **Authentication**: Environment variables (refresh token or service account)
- **Connection**: Standard input/output communication
- **Best for**: Local development, desktop applications

### HTTP Mode (New)
- **Use case**: Web-based applications, hosted services, microservice architectures
- **Authentication**: OAuth bearer tokens per request (no pre-configured credentials needed)
- **Connection**: RESTful HTTP API with MCP-over-HTTP protocol
- **Security**: Per-request authentication with Alation OAuth tokens
- **Deployment**: Supports load balancers, reverse proxies, and containerized environments
- **Best for**: Azure OpenAI, LibreChat, VS Code extensions, web applications

## Quick Reference

### STDIO Mode (Traditional MCP)
```bash
# Start server for MCP clients (Claude Desktop, Cursor, etc.)
start-alation-mcp-server

# With custom configuration  
start-alation-mcp-server \
  --tool-source sdk \
  --disabled-tools "TOOL1,TOOL2" \
  --enabled-beta-tools "LINEAGE"
```

### HTTP Mode (Web API)
```bash
# Start HTTP server (basic)
start-alation-mcp-server --transport http --host 0.0.0.0 --port 8000

# Production configuration with external URL
start-alation-mcp-server \
  --transport http \
  --host 0.0.0.0 \
  --port 8000 \
  --external-url https://your-domain.com \
  --tool-source sdk \
  --disabled-tools "TOOL1,TOOL2" \
  --enabled-beta-tools "LINEAGE"

# Docker HTTP mode
docker run \
  -e ALATION_BASE_URL=https://your-instance.alationcloud.com \
  -p 8000:8000 \
  ghcr.io/alation/alation-ai-agent-sdk/alation-mcp-server:latest \
  --transport http --host 0.0.0.0
```

**Need more details?** See the complete [HTTP Mode Guide](https://github.com/Alation/alation-ai-agent-sdk/tree/main/guides/mcp/http_mode.md) for web applications and API integrations.

## Prerequisites

- Python 3.10 or higher
- Access to an Alation Data Catalog instance
- A valid refresh token or client_id and secret. For more details, refer to the [Authentication Guide](https://github.com/Alation/alation-ai-agent-sdk/blob/main/guides/authentication.md).

## Setup

### Environment Variables

Set up your environment variables based on the transport mode you plan to use:

```bash
# Required for all modes
export ALATION_BASE_URL="https://your-alation-instance.com"

# Required for STDIO mode only (HTTP mode uses OAuth per-request)

# Service account authentication (STDIO mode only)
export ALATION_AUTH_METHOD="service_account"
export ALATION_CLIENT_ID="your-client-id"
export ALATION_CLIENT_SECRET="your-client-secret"

# Optional configuration (both modes)
export ALATION_DISABLED_TOOLS="tool1,tool2"  # Disable specific tools
# Legacy SDK mode only (--tool-source sdk):
export ALATION_ENABLED_BETA_TOOLS="LINEAGE"

# HTTP mode specific (optional)
export MCP_EXTERNAL_URL="https://your-lb.com"  # External URL for OAuth callbacks
```

### Method 1: Using `uvx` or `pipx` (Quickest)

#### STDIO Mode (Default)
The quickest way to try out the server in STDIO mode is using `pipx` or `uvx`:

```bash
# Using uvx (recommended)
uvx --from alation-ai-agent-mcp start-alaiton-mcp-server

# Using pipx
pipx run alation-ai-agent-mcp
```

#### HTTP Mode
To run the server in HTTP mode with OAuth authentication:

```bash
# Using uvx (recommended)  
uvx --from alation-ai-agent-mcp start-alaiton-mcp-server --transport http --host 0.0.0.0 --port 8000

# Using pipx
pipx run alation-ai-agent-mcp --transport http --host 0.0.0.0 --port 8000
```

### Method 2: Using pip

1. Install the package: ```pip install alation-ai-agent-mcp```

2. Run the server:

#### STDIO Mode (Default)
```bash
# Option A: Using entry point
start-alation-mcp-server

# Option B: Using Python module
python -m alation_ai_agent_mcp
```

#### HTTP Mode
```bash
# Option A: Using entry point
start-alation-mcp-server --transport http --host 0.0.0.0 --port 8000

# Option B: Using Python module  
python -m alation_ai_agent_mcp --transport http --host 0.0.0.0 --port 8000
```

### Advanced HTTP Mode Configuration

For production deployments, you can configure additional options:

```bash
# Full HTTP mode configuration
start-alation-mcp-server \
  --transport http \
  --host 0.0.0.0 \
  --port 8000 \
  --external-url https://your-load-balancer.com \
  --tool-source sdk \
  --disabled-tools "TOOL1,TOOL2" \
  --enabled-beta-tools "LINEAGE"
```

**HTTP Mode Options:**
- `--host`: Host to bind the server to (default: 127.0.0.1)
- `--port`: Port to bind the server to (default: 8000)  
- `--external-url`: External URL for OAuth callbacks (for load balancers/proxies)
- `--disabled-tools`: Comma-separated list of tools to disable
- `--enabled-beta-tools`: Comma-separated list of beta tools to enable

> **Note**: 
> - **STDIO Mode**: Starts an MCP server using stdin/stdout. Connect to MCP clients like Claude Desktop, Cursor, or test with MCP Inspector.
> - **HTTP Mode**: Starts a web server with OAuth authentication. Access via HTTP API calls or integrate with web applications.

### Transport Mode Usage Examples

#### STDIO Mode - MCP Clients
Please refer to our guides for specific examples of STDIO mode integration:
- [Using with Claude Desktop](https://github.com/Alation/alation-ai-agent-sdk/tree/main/guides/mcp/claude_desktop.md)
- [Testing with MCP Inspector](https://github.com/Alation/alation-ai-agent-sdk/tree/main/guides/mcp/testing_with_mcp_inspector.md)
- [Integrating with LibreChat](https://github.com/Alation/alation-ai-agent-sdk/tree/main/guides/mcp/librechat.md)
- [Integration with Code Editors](https://github.com/Alation/alation-ai-agent-sdk/tree/main/guides/mcp/code_editors.md)

#### HTTP Mode - Web Applications

When running in HTTP mode, the server exposes MCP-over-HTTP endpoints for integration with web applications and services.

**Authentication for HTTP Mode:**
- Requires valid Alation access tokens as Bearer tokens
- Tokens are validated against your Alation instance
- Each request is authenticated independently

> **Integration**: HTTP mode is designed for integration with MCP clients and web applications, not direct API testing. See our integration guides for specific client examples.

## Debugging and Development

### Using MCP Inspector (STDIO Mode)

To debug the server in STDIO mode, you can use the [MCP Inspector](https://modelcontextprotocol.io/docs/tools/inspector):

First clone and build the server:
```bash
git clone https://github.com/Alation/alation-ai-agent-sdk.git
cd python/dist-mcp

# Create a virtual environment
python -m venv venv

# Activate the virtual environment
# On macOS/Linux:
source venv/bin/activate
# On Windows:
venv\Scripts\activate

# Install dependencies
pip3 install .
```

> Make sure you run the npx command from the active venv terminal

Run the MCP inspector:
```bash
npx @modelcontextprotocol/inspector python3 alation_ai_agent_mcp/server.py
```

### Testing HTTP Mode

#### Local Testing

1. Start the server in HTTP mode:
```bash
# Using Python
start-alation-mcp-server --transport http --host 127.0.0.1 --port 8000

# Using Docker
docker run \
  -e ALATION_BASE_URL=https://your-instance.alationcloud.com \
  -p 8000:8000 \
  ghcr.io/alation/alation-ai-agent-sdk/alation-mcp-server:latest \
  --transport http --host 0.0.0.0
```

2. Verify the server is running:
```bash
# Check if server is responding (no auth required)
curl http://localhost:8000/

# The server should return basic information about the MCP server
```

> **Note**: Testing MCP tools requires a valid Alation access token and proper MCP client integration. The server endpoints are designed for MCP client consumption, not direct API testing.

#### Production Testing

For production deployments with external URLs:
```bash
# Start with external URL configuration
docker run \
  -e ALATION_BASE_URL=https://your-instance.alationcloud.com \
  -e MCP_EXTERNAL_URL=https://your-domain.com \
  -p 8000:8000 \
  ghcr.io/alation/alation-ai-agent-sdk/alation-mcp-server:latest \
  --transport http --host 0.0.0.0 --external-url https://your-domain.com
```

### Method 3: Using Docker

The Docker image supports both STDIO and HTTP transport modes with comprehensive metadata and security features.

#### Docker - STDIO Mode (Default)
```bash
# Using environment file (recommended)
docker run --env-file .env ghcr.io/alation/alation-ai-agent-sdk/alation-mcp-server:latest

# With explicit environment variables
docker run \
  -e ALATION_BASE_URL=https://your-instance.alationcloud.com \
  -e ALATION_AUTH_METHOD=service_account \
  -e ALATION_CLIENT_ID=your_client_id \
  -e ALATION_CLIENT_SECRET=your_client_secret \
  ghcr.io/alation/alation-ai-agent-sdk/alation-mcp-server:latest

# With tool configuration
docker run --env-file .env \
  ghcr.io/alation/alation-ai-agent-sdk/alation-mcp-server:latest \
  --tool-source sdk \
  --disabled-tools "TOOL1,TOOL2" \
  --enabled-beta-tools "LINEAGE"
```

#### Docker - HTTP Mode
```bash
# Basic HTTP mode
docker run \
  -e ALATION_BASE_URL=https://your-instance.alationcloud.com \
  -p 8000:8000 \
  ghcr.io/alation/alation-ai-agent-sdk/alation-mcp-server:latest \
  --transport http --host 0.0.0.0

# Production HTTP mode with custom port and external URL
docker run \
  -e ALATION_BASE_URL=https://your-instance.alationcloud.com \
  -e MCP_EXTERNAL_URL=https://your-load-balancer.com \
  -p 9000:9000 \
  ghcr.io/alation/alation-ai-agent-sdk/alation-mcp-server:latest \
  --transport http --host 0.0.0.0 --port 9000 \
  --tool-source sdk \
  --disabled-tools "TOOL1,TOOL2" \
  --enabled-beta-tools "LINEAGE"
```

#### Docker Environment Variables

**Required for all modes:**
```bash
ALATION_BASE_URL=https://your-instance.alationcloud.com
```

**Required for STDIO mode only:**
```bash
# Service account authentication
ALATION_AUTH_METHOD=service_account
ALATION_CLIENT_ID=your_client_id
ALATION_CLIENT_SECRET=your_client_secret
```

**Optional for both modes:**
```bash
ALATION_DISABLED_TOOLS=tool1,tool2
ALATION_ENABLED_BETA_TOOLS=LINEAGE,DATA_QUALITY
MCP_EXTERNAL_URL=https://external-host:8000  # For HTTP mode OAuth callbacks
```


#### Building from Source

Build the server:
```bash
docker build -t alation-mcp-server .
```

Run in STDIO mode (default):
```bash
docker run --rm alation-mcp-server
```

Run in HTTP mode:
```bash
docker run --rm -p 8000:8000 alation-mcp-server --transport http --host 0.0.0.0 --port 8000
```

## Use Cases

### STDIO Mode
- **Claude Desktop integration**: Direct connection to Claude Desktop app
- **Local development**: Testing and development on local machines
- **Code editors**: Integration with Cursor, VS Code with MCP extensions
- **Command-line tools**: Integration with CLI applications that support MCP
- **Desktop applications**: Any application that can spawn processes and communicate via stdin/stdout

### HTTP Mode  
- **MS Copilot Studio**: use with custom connectors
- **ChatGPT customGPT**
