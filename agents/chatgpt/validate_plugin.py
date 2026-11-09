"""Check a plugin ZIP against OpenAI's Plugins Directory rules before the owner uploads it.

Covers what the submission guide lists (developers.openai.com/apps-sdk/deploy/submission, Oct 2026): the
Agent Plugins schemas, listing limits, icons, skills, review cases, one no-auth remote MCP server. The
portal runs its own checks on upload; this catches the known ones first. With --mcp it also reads the live
tools/list (team traffic) to check that every tool in a test case exists and every tool sets its hints.
Usage: python validate_plugin.py plugin.zip [--mcp]
"""
import json
import re
import struct
import sys
import urllib.request
import zipfile
from pathlib import Path

import jsonschema

SCHEMAS = Path(__file__).with_name("schemas")
MAX_IMAGE_BYTES = 5 * 1024 * 1024
URL_FIELDS = ("websiteURL", "supportURL", "privacyPolicyURL", "termsOfServiceURL")
TEXT_LIMITS = {"displayName": 30, "shortDescription": 30, "longDescription": 4000, "developerName": 80}
# Copy the guide asks to avoid in listings: pricing and promotions.
PROMO_WORDS = re.compile(r"\b(free|trial|discount|promo\w*|subscription|pricing)\b", re.I)
# The dashboard's plugin categories (Oct 2026). Others, such as the apps directory's "Lifestyle", are rejected
# on upload with "Select a valid category".
CATEGORIES = {"Productivity", "Creativity", "Developer Tools", "Business & Operations", "Data & Analytics",
              "Communication", "Education & Research", "Security", "Finance", "Healthcare", "Travel",
              "Entertainment", "Other"}


def png_size(data: bytes) -> tuple[int, int] | None:
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    return struct.unpack(">II", data[16:24])


def front_matter(text: str) -> dict:
    match = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not match:
        return {}
    return dict(line.split(":", 1) for line in match.group(1).splitlines() if ":" in line)


def live_tools(url: str) -> dict:
    headers = {"X-Close-Knit-Team": "1", "Content-Type": "application/json",
               "Accept": "application/json, text/event-stream"}

    def post(body: dict, session: str | None = None):
        request = urllib.request.Request(url, json.dumps(body).encode(), dict(headers, **(
            {"Mcp-Session-Id": session} if session else {})))
        with urllib.request.urlopen(request, timeout=30) as response:
            text = response.read().decode()
            data = re.search(r"^data: (.*)$", text, re.M)
            return response.headers.get("Mcp-Session-Id"), json.loads(data.group(1) if data else text or "null")

    session, _ = post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {},
        "clientInfo": {"name": "ck-chatgpt-plugin-check", "version": "1"}}})
    post({"jsonrpc": "2.0", "method": "notifications/initialized"}, session)
    _, listed = post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, session)
    return {tool["name"]: tool for tool in listed["result"]["tools"]}


def validate(zip_path: Path, check_mcp: bool) -> list[str]:
    errors: list[str] = []
    archive = zipfile.ZipFile(zip_path)
    names = set(archive.namelist())

    def load(name: str) -> dict:
        if name not in names:
            errors.append(f"missing {name} at the ZIP root")
            return {}
        return json.loads(archive.read(name))

    plugin, mcp = load("plugin.json"), load("mcp.json")
    for doc, schema in ((plugin, "plugin.schema.json"), (mcp, "mcp.schema.json")):
        if doc:
            for error in jsonschema.Draft202012Validator(json.loads((SCHEMAS / schema).read_text())).iter_errors(doc):
                errors.append(f"{schema}: {error.json_path}: {error.message}")
    for name in names:
        if name.endswith(".app.json") or name.startswith(("hooks/", "apps/")) or name.endswith("hooks.json"):
            errors.append(f"{name}: app references and lifecycle hooks cannot be submitted")

    if not re.fullmatch(r"\d+\.\d+\.\d+", plugin.get("version", "")):
        errors.append("version: use an explicit semver such as 1.0.0")
    if len(plugin.get("description", "")) > 4000:
        errors.append("description: over 4000 characters")

    openai = plugin.get("extensions", {}).get("com.openai", {})
    interface = openai.get("interface", {})
    for field, limit in TEXT_LIMITS.items():
        value = interface.get(field)
        if not value:
            errors.append(f"interface.{field}: required")
        elif len(value) > limit:
            errors.append(f"interface.{field}: {len(value)} characters, limit {limit}")
    if interface.get("category") not in CATEGORIES:
        errors.append(f"interface.category: {interface.get('category')!r} is not a plugin category")
    for field in URL_FIELDS:
        value = interface.get(field, "")
        if not value.startswith("https://") or "@" in value or len(value) > 1024:
            errors.append(f"interface.{field}: required HTTPS URL without credentials, at most 1024 characters")
    capabilities = interface.get("capabilities", [])
    if len(capabilities) > 20 or any(len(item) > 120 for item in capabilities):
        errors.append("interface.capabilities: at most 20 labels of 120 characters")
    prompts = interface.get("defaultPrompt", [])
    prompts = [prompts] if isinstance(prompts, str) else prompts
    if len(prompts) > 3 or len(set(prompts)) != len(prompts) or any(len(p) > 128 or "@" in p for p in prompts):
        errors.append("interface.defaultPrompt: up to 3 unique prompts of 128 characters, no @mentions")
    for field in ("brandColor", "brandColorDark"):
        if field in interface and not re.fullmatch(r"#[0-9A-Fa-f]{6}", interface[field]):
            errors.append(f"interface.{field}: use #RRGGBB")
    for field in ("displayName", "shortDescription", "longDescription"):
        if PROMO_WORDS.search(interface.get(field, "")):
            errors.append(f"interface.{field}: avoid pricing or promotion words ({PROMO_WORDS.search(interface[field])[0]})")

    images = [interface.get(f) for f in ("logo", "logoDark", "composerIcon", "composerIconDark")]
    if not interface.get("logo"):
        errors.append("interface.logo: the primary icon is required for submission")
    for path in [p for p in images if p] + interface.get("screenshots", []):
        member = path.removeprefix("./")
        if not path.startswith("./") or member not in names:
            errors.append(f"{path}: use a ./ path to a file inside the ZIP")
            continue
        data = archive.read(member)
        size = png_size(data)
        if len(data) > MAX_IMAGE_BYTES:
            errors.append(f"{path}: over 5 MiB")
        if path in images and size and (size[0] != size[1] or size[0] < 48 or size[0] > 4096):
            errors.append(f"{path}: icons must be square, 48 to 4096 px (got {size[0]}x{size[1]})")

    skills = sorted(n for n in names if re.fullmatch(r"skills/[^/]+/SKILL\.md", n))
    if not skills:
        errors.append("skills/: no skills/<name>/SKILL.md")
    for skill in skills:
        header = front_matter(archive.read(skill).decode())
        if header.get("name", "").strip() != skill.split("/")[1] or not header.get("description", "").strip():
            errors.append(f"{skill}: YAML header needs name (matching its folder) and description")
    onboarding = openai.get("onboardingSkill")
    if onboarding and onboarding.removeprefix("./") not in skills:
        errors.append(f"onboardingSkill: {onboarding} is not an included skill")

    servers = mcp.get("mcpServers", {})
    if len(servers) != 1:
        errors.append(f"mcp.json: plugin-level test cases need exactly one MCP server (found {len(servers)})")
    for name, server in servers.items():
        if server.get("type") != "streamable-http" or not server.get("url", "").startswith("https://"):
            errors.append(f"mcp.json {name}: use a public HTTPS streamable-http URL")
        if server.get("headers"):
            errors.append(f"mcp.json {name}: public submission rejects non-empty headers")

    review = openai.get("review", {})
    for banned in ("test_credentials", "reviewer_instructions"):
        if banned in review:
            errors.append(f"review.{banned}: the ZIP rejects it; enter it in the dashboard")
    cases = review.get("test_cases", {})
    positive, negative = cases.get("positive", []), cases.get("negative", [])
    if len(positive) != 5 or len(negative) != 3:
        errors.append(f"review.test_cases: need exactly 5 positive and 3 negative (got {len(positive)}, {len(negative)})")
    for i, case in enumerate(positive):
        for field in ("description", "prompt", "tools_triggered", "expected_behavior"):
            if not case.get(field):
                errors.append(f"review.test_cases.positive[{i}].{field}: required")
    for i, case in enumerate(negative):
        for field in ("description", "prompt"):
            if not case.get(field):
                errors.append(f"review.test_cases.negative[{i}].{field}: required")
    for code in openai.get("publication", {}).get("countries", []):
        if not re.fullmatch(r"[A-Z]{2}", code):
            errors.append(f"publication.countries: {code} is not an uppercase country code")

    if check_mcp and servers:
        tools = live_tools(next(iter(servers.values()))["url"])
        for i, case in enumerate(positive):
            for tool in re.split(r"[,\s]+", case.get("tools_triggered", "").strip()):
                if tool and tool not in tools:
                    errors.append(f"review.test_cases.positive[{i}]: {tool} is not a live tool")
        for name, tool in tools.items():
            hints = tool.get("annotations", {})
            missing = [h for h in ("readOnlyHint", "destructiveHint", "openWorldHint") if h not in hints]
            if missing:
                errors.append(f"tool {name}: set {', '.join(missing)} explicitly")
        print(f"live /mcp: {len(tools)} tools, all checked")
    return errors


if __name__ == "__main__":
    problems = validate(Path(sys.argv[1]), "--mcp" in sys.argv[2:])
    for problem in problems:
        print("ERROR", problem)
    print(f"{sys.argv[1]}: {'FAIL' if problems else 'OK'} ({len(problems)} problems)")
    sys.exit(1 if problems else 0)
