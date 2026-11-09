import { connection } from "next/server";

import { areaCardInput } from "@/lib/card-data";
import { cardNotFound, renderShareImage } from "@/lib/og-card";
import { shareFormatFromFile } from "@/lib/share-image";

// The area's share images (lib/share-image.ts): share/portrait.png (4:5 post) and share/story.png
// (9:16 story), the link preview's facts redrawn to post. 404s like the page.
export async function GET(_request: Request, context: { params: Promise<{ carrier: string; code: string; file: string }> }) {
  await connection();
  const { carrier, code, file } = await context.params;
  const format = shareFormatFromFile(file);
  const card = format ? await areaCardInput(carrier, code) : null;
  return format && card ? renderShareImage(format, card) : cardNotFound();
}
