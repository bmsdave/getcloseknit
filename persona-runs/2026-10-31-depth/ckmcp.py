"""Call the production Close Knit MCP as team traffic.

  python3 ckmcp.py <client-suffix> list                 -> tool names and descriptions
  python3 ckmcp.py <client-suffix> <tool> '<json args>'  -> the tool's JSON answer (+ elapsed seconds)

Sends X-Close-Knit-Team: 1 and names the client ck-persona-<suffix>, so runs never count as live use. With the
team key in ~/.config/close-knit/team-key each suffix gets one person's rate budget (api/area_api/ratelimit.py),
not a share of this laptop's address. A 429 prints its JSON body (retryAfter) instead of a traceback.
"""
import json
import pathlib
import sys
import time
import urllib.error
import urllib.request

URL = "https://getcloseknit.com/mcp"
KEY_FILE = pathlib.Path.home() / ".config/close-knit/team-key"
TEAM = {}


def post(body, session=None):
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
               "X-Close-Knit-Team": "1", **TEAM}
    if session:
        headers["Mcp-Session-Id"] = session
    request = urllib.request.Request(URL, json.dumps(body).encode(), headers)
    with urllib.request.urlopen(request, timeout=300) as response:
        raw = response.read().decode()
        sid = response.headers.get("Mcp-Session-Id") or session
    if not raw.strip():
        return None, sid
    data = [line[5:].strip() for line in raw.splitlines() if line.startswith("data:")]
    return json.loads(data[-1] if data else raw), sid


def main():
    suffix, tool = sys.argv[1], sys.argv[2]
    if KEY_FILE.exists():
        TEAM.update({"X-Close-Knit-Team-Key": KEY_FILE.read_text().strip(), "X-Close-Knit-Team-User": f"ck-persona-{suffix}"})
    args = json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}
    _, sid = post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {},
        "clientInfo": {"name": f"ck-persona-{suffix}", "version": "1"}}})
    post({"jsonrpc": "2.0", "method": "notifications/initialized"}, sid)
    if tool == "list":
        answer, _ = post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, sid)
        for t in answer["result"]["tools"]:
            print(f"- {t['name']}: {t.get('description', '')[:300]}")
            print(f"  input: {json.dumps(t.get('inputSchema', {}).get('properties', {}))[:1500]}")
        return
    start = time.time()
    answer, _ = post({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                      "params": {"name": tool, "arguments": args}}, sid)
    elapsed = time.time() - start
    result = answer.get("result") or {}
    if "error" in answer:
        print(json.dumps(answer["error"]))
    elif result.get("structuredContent") is not None:
        print(json.dumps(result["structuredContent"], ensure_ascii=False))
    else:
        print("\n".join(c.get("text", "") for c in result.get("content", [])))
    print(f"\n[isError={result.get('isError', False)} elapsed={elapsed:.1f}s]")


if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as error:
        print(json.dumps({"httpStatus": error.code, "retryAfter": error.headers.get("retry-after"),
                          "body": error.read().decode(errors="replace")[:500]}))
        print("\n[isError=True]")
