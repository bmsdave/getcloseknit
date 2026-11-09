import { connection } from "next/server";

import { TDMREP, trainingReserved } from "@/lib/ai-crawlers";

// W3C TDMRep: text and data mining is reserved for the whole site while it keeps AI training out (FLAGS.md).
export async function GET() {
  await connection();
  if (!trainingReserved()) return new Response("Not found\n", { status: 404 });
  return Response.json(TDMREP);
}
