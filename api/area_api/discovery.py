"""Discovery surface for agents that are not MCP clients (assistants with web tools, crawlers):
where the tools are, what they return, and where the OpenAPI document lives."""
import os

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse

from . import feature_flags, mcp_server

router = APIRouter(tags=["discovery"])

# Proves to the official MCP Registry that we own getcloseknit.com (namespace com.getcloseknit). Public key
# only; the private key stays on the publisher's machine. Rotate by replacing this line and logging in again.
MCP_REGISTRY_AUTH = "v=MCPv1; k=ed25519; p=AxbViCXYKJr92/WMBVxV9okfd66OtnrBPvf8yoyv3po="
# Proves getcloseknit.com to Glama, which lists the connector from the registry. The token is bound to the owner's
# Glama account and holds no personal data; it must stay published to keep the claim.
GLAMA_CLAIM = {"$schema": "https://glama.ai/mcp/schemas/connector.json",
               "claim": "glama_claim_jkUVTyKxOvUPG6_kpbnxivMlW9Z7XMw1"}


def public_base_url(request: Request) -> str:
    return os.environ.get("CLOSE_KNIT_PUBLIC_URL", str(request.base_url)).rstrip("/")


@router.get("/.well-known/mcp/server.json", summary="MCP server manifest (registry server.json shape)")
def mcp_manifest(request: Request) -> dict:
    """The repo's server.json (registry schema), with the remote on this host. Only schema keys: the
    registry has no tools, openapi or llms fields, and there is no published package."""
    return {
        "$schema": "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json",
        "name": mcp_server.REGISTRY_NAME,
        "title": mcp_server.SERVER_TITLE,
        "description": mcp_server.SERVER_DESCRIPTION,
        "version": mcp_server.SERVER_VERSION,
        "websiteUrl": mcp_server.WEBSITE_URL,
        "repository": mcp_server.REPOSITORY,
        "icons": mcp_server.ICONS,
        "remotes": [{"type": "streamable-http", "url": f"{public_base_url(request)}{mcp_server.MCP_PATH}"}],
    }


@router.get("/.well-known/mcp/server-card.json", summary="MCP server card (SEP-1649 draft)")
async def mcp_server_card() -> JSONResponse:
    """What initialize and tools/list would say, for clients and crawlers that read before they connect."""
    card = {
        "serverInfo": {"name": mcp_server.SERVER_NAME, "title": mcp_server.SERVER_TITLE,
                       "version": mcp_server.SERVER_VERSION},
        "description": mcp_server.SERVER_DESCRIPTION,
        "iconUrl": mcp_server.ICONS[0]["src"],
        "transport": {"type": "streamable-http", "endpoint": mcp_server.MCP_PATH},
        "tools": await _card_tools(),
    }
    return JSONResponse(card, headers={"Access-Control-Allow-Origin": "*"})


_CARD_TOOLS: dict[tuple[bool, ...], list[dict]] = {}


def _card_flags() -> tuple[bool, ...]:
    """The flags the listed tools depend on: notes add rate_answer and two inputs, data drops "coming soon",
    the valuation flag (as a public call reads it) words get_home_prices, the reach flag lists time_band."""
    with feature_flags.public_call():
        valuation, reach_map = feature_flags.per_home_valuation(), feature_flags.reach_map()
    return feature_flags.mcp_request_notes(), feature_flags.mcp_data(), valuation, reach_map


async def _card_tools() -> list[dict]:
    """The full Tool objects of a server built as /mcp builds it (same flags), so the card and tools/list never
    differ; built once per flag state, not per GET."""
    flags = _card_flags()
    if flags not in _CARD_TOOLS:
        listed = await mcp_server.build_server(lambda: None).list_tools()
        _CARD_TOOLS[flags] = [tool.model_dump(mode="json", by_alias=True, exclude_none=True) for tool in listed]
    return _CARD_TOOLS[flags]


@router.get("/.well-known/mcp.json", summary="Where the MCP server is (domain-level pointer)")
def mcp_pointer(request: Request) -> JSONResponse:
    """One file at the domain root that directories such as mcpub read before they list a server: the endpoint,
    its transport, and the richer manifest and card next to it."""
    base = public_base_url(request)
    return JSONResponse({
        "name": mcp_server.REGISTRY_NAME,
        "title": mcp_server.SERVER_TITLE,
        "description": mcp_server.SERVER_DESCRIPTION,
        "version": mcp_server.SERVER_VERSION,
        "endpoint": f"{base}{mcp_server.MCP_PATH}",
        "transport": "streamable-http",
        "authentication": "none",
        "manifest": f"{base}/.well-known/mcp/server.json",
        "serverCard": f"{base}/.well-known/mcp/server-card.json",
        "documentation": f"{base}/agents",
    }, headers={"Access-Control-Allow-Origin": "*"})


@router.get("/.well-known/mcp-registry-auth", response_class=PlainTextResponse,
            summary="Domain proof for the official MCP Registry")
def mcp_registry_auth() -> str:
    return MCP_REGISTRY_AUTH + "\n"


# Proves getcloseknit.com to OpenAI's Plugins Directory. The portal shows the token when the owner connects
# the MCP server; set CLOSE_KNIT_OPENAI_APPS_CHALLENGE in deploy/.env and recreate the api container.
@router.get("/.well-known/openai-apps-challenge", response_class=PlainTextResponse, include_in_schema=False)
def openai_apps_challenge() -> str:
    token = os.environ.get("CLOSE_KNIT_OPENAI_APPS_CHALLENGE", "").strip()
    if not token:
        raise HTTPException(status_code=404)
    return token  # the exact token only: no newline, no JSON


@router.get("/.well-known/glama.json", summary="Domain proof for Glama's connector directory")
def glama_claim() -> dict:
    return GLAMA_CLAIM
