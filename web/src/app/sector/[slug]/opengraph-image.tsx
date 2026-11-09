import { connection } from "next/server";

import { sectorCardInput } from "@/lib/card-data";
import { CARD_SIZE, CARD_TYPE, cardNotFound, renderCard } from "@/lib/og-card";

// The sector's link preview: its name, median £/m² and last year's real change, from the
// same source as the page (lib/card-data.ts). A sector the page would 404 on 404s here too.
export const alt = "A postcode sector on Close Knit: its median price per square metre";
export const size = CARD_SIZE;
export const contentType = CARD_TYPE;

interface CardProps { params: Promise<{ slug: string }> }

export default async function SectorCard({ params }: CardProps) {
  await connection();
  const card = await sectorCardInput((await params).slug);
  return card ? renderCard(card) : cardNotFound();
}
