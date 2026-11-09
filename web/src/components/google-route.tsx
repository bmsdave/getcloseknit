"use client";

import { useId, useSyncExternalStore } from "react";

/**
 * Google Maps' own route to a pinned place (board "Google route"): a link out, and with CLOSE_KNIT_GOOGLE_ROUTE_EMBED
 * on (the API sends embedUrl) a "Show Google route" button whose frame is created only after the click. Google's
 * time is shown as Google's, leaving now: never stored or ranked by. One panel is open on the page at a time.
 */
export function GoogleRoute({ url, embedUrl, place }: { url: string; embedUrl?: string | null; place: string }) {
  const id = useId();
  const open = useSyncExternalStore(subscribe, () => openId === id, () => false);
  return (
    <span className="google-route" data-testid="google-route">
      <a className="google-route__link" href={url} target="_blank" rel="noopener noreferrer" data-testid="google-route-link">
        Exact route in Google <span aria-hidden="true">↗</span><span className="sr-only"> (opens in a new tab)</span>
      </a>
      {embedUrl && !open && (
        <button type="button" className="text-button google-route__show" data-testid="google-route-show"
          onClick={() => setOpen(id)}>Show Google route</button>
      )}
      {embedUrl && open && (
        <figure className="google-route__panel" data-testid="google-route-panel">
          <iframe className="google-route__frame" src={embedUrl} title={`Google route to ${place}`}
            referrerPolicy="strict-origin-when-cross-origin" />
          <figcaption className="google-route__caption">
            <span>Google, leaving now · its time, not ours</span>
            <button type="button" className="text-button" data-testid="google-route-hide" onClick={() => setOpen(null)}>Hide</button>
          </figcaption>
        </figure>
      )}
    </span>
  );
}

// The one open panel on the page: opening another closes it.
let openId: string | null = null;
const listeners = new Set<() => void>();

function setOpen(id: string | null) {
  openId = id;
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}
