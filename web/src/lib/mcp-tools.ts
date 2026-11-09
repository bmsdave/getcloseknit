import { fetchApi } from "./deployment";

/** One agent tool of the MCP server, as the API's tool index (/api/v2/tools) lists it: the registry /mcp serves. */
export interface McpTool { name: string; description: string; tags: string[] }

/** The tools change only with a deploy: one read of the API's tool index per process and TOOLS_TTL_MS. */
const TOOLS_TTL_MS = 10 * 60_000;
let held: { at: number; list: McpTool[] } | null = null;

/** The MCP server's tools, read from the API; an empty list when it does not answer (no API, or it is down). */
export async function mcpTools(): Promise<McpTool[]> {
  if (held && Date.now() - held.at < TOOLS_TTL_MS) return held.list;
  const { body } = await fetchApi<{ tools?: { name: string; description: string; tags?: string[] }[] }>("/api/v2/tools", 3000);
  const list = (body?.tools ?? []).map(({ name, description, tags }) => ({ name, description, tags: tags ?? [] }));
  // Only an answer is kept: a failed read leaves the tools out of this response and tries again on the next.
  if (list.length) held = { at: Date.now(), list };
  return list;
}
