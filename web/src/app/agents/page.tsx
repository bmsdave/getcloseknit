import { readAgentsAbout } from "@/lib/agents";

import { AgentsHub, agentsMetadata } from "./agents-hub";

// The MCP address comes from the deployment environment at request time, not from the build.
export const dynamic = "force-dynamic";

export function generateMetadata() {
  return agentsMetadata("claude");
}

export default async function AgentsPage({ searchParams }: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  return <AgentsHub slug="claude" about={readAgentsAbout((await searchParams).area)} />;
}
