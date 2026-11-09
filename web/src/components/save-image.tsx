"use client";

import type { MouseEvent } from "react";

import { SHARE_FORMAT_IDS, shareFileName, shareImagePath, sharePageKind, type ShareFormat } from "@/lib/share-image";
import { track } from "@/lib/usage";

const LABEL: Record<ShareFormat, string> = { portrait: "Save image", story: "Save story" };

/** How a save went: the PNG downloaded, the share sheet took it, the picture opened instead, or the sheet was closed. */
export type SaveMethod = "download" | "sheet" | "fallback" | "cancelled";

function counted(pagePath: string, format: ShareFormat, method: SaveMethod) {
  track("share_save", { format, page: sharePageKind(pagePath), method });
}

/**
 * Save image and Save story: the page's card as a 4:5 post and a 9:16 story (lib/share-image.ts).
 * A link that downloads the PNG; on a phone, the share sheet with the file instead, and where that
 * fails the picture opens to be saved by hand.
 */
export function SaveImage({ pagePath, name, className }: { pagePath: string; name: string; className: string }) {
  async function share(event: MouseEvent<HTMLAnchorElement>, format: ShareFormat) {
    if (typeof navigator.canShare !== "function" || !window.matchMedia("(pointer: coarse)").matches) {
      counted(pagePath, format, "download");
      return;
    }
    event.preventDefault();
    const href = event.currentTarget.href;
    try {
      const response = await fetch(href);
      if (!response.ok) throw new Error(`share image ${response.status}`);
      const file = new File([await response.blob()], shareFileName(name, format), { type: "image/png" });
      if (!navigator.canShare({ files: [file] })) throw new Error("files not shareable");
      await navigator.share({ files: [file] });
      counted(pagePath, format, "sheet");
    } catch (error) {
      if ((error as { name?: string }).name === "AbortError") return counted(pagePath, format, "cancelled");
      counted(pagePath, format, "fallback");
      window.location.assign(href);
    }
  }

  return SHARE_FORMAT_IDS.map((format) => (
    <a key={format} className={className} href={shareImagePath(pagePath, format)} download={shareFileName(name, format)}
      data-control="area.save-image" data-control-value={format} data-testid={`save-image-${format}`} onClick={(event) => void share(event, format)}>
      {LABEL[format]}
    </a>
  ));
}
