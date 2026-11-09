import { connection } from "next/server";

import { areaCardInput } from "@/lib/card-data";
import { CARD_SIZE, CARD_TYPE, cardNotFound, renderCard } from "@/lib/og-card";

// The area's link preview (and its places and pack pages'): its name, typical £/m² and the 5-year
// change, from the same source as the page (lib/card-data.ts). An area the page would 404 on 404s here too.
export const alt = "An area on Close Knit: its typical price per square metre";
export const size = CARD_SIZE;
export const contentType = CARD_TYPE;

interface CardProps { params: Promise<{ carrier: string; code: string }> }

export default async function AreaCard({ params }: CardProps) {
  await connection();
  const { carrier, code } = await params;
  const card = await areaCardInput(carrier, code);
  return card ? renderCard(card) : cardNotFound();
}
