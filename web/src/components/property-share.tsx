"use client";

import { useState } from "react";

import { shareLink } from "@/components/match/share-link";
import { track } from "@/lib/usage";

/** Share this page: the system share sheet where there is one, otherwise copy the link. */
export function PropertyShare({ title, className = "property-button" }: {
  title: string;
  /** The button's look: a pill, or a row of the ⋯ menu. */
  className?: string;
}) {
  const [copied, setCopied] = useState<"idle" | "copied" | "failed">("idle");

  async function share() {
    const result = await shareLink(window.location.href, title);
    // Journey 3's "acted" (docs/critical-user-journeys.md): the page shared, never its address.
    track("brief_share", { audience: "property", outcome: result.kind });
    if (result.kind === "copied" || result.kind === "failed") setCopied(result.kind);
  }

  return (
    <span className="property-share">
      <button type="button" className={className} onClick={share} data-testid="property-share">
        Share
      </button>
      <span role="status" className="property-share__status">
        {copied === "copied" ? "Link copied" : copied === "failed" ? "Copy the address bar to share" : ""}
      </span>
    </span>
  );
}
