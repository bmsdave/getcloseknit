"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { Fragment, useEffect, useMemo, useState, type FormEvent } from "react";

import { pageTailor, tailorLine } from "@/lib/area-tailor";
import {
  barColour, COMPARE_KINDS, compareHref, maxCompareColumns, schoolsTable, withSearchRows,
  type CompareCell, type CompareKind, type CompareTable, type SchoolCompareInput,
} from "@/lib/compare-table";
import type { GeographyId, PreferenceProfile } from "@/lib/contracts";
import { findHomePoint, saveHomePoint, useHomePoint } from "@/lib/home-point";
import { titleDistrict } from "@/lib/portal-zones";
import { DEFAULT_PROFILE } from "@/lib/fixtures";
import type { DataMode } from "@/lib/map-state";
import { searchCriteria, searchKey } from "@/lib/match-search";
import { isUnsetProfile, loadLocalProfile } from "@/lib/profile-state";
import { useSaved, type SavedSnapshot } from "@/lib/saved-items";
import { SAVED_HREF } from "@/lib/saved-panel";
import { areasBriefHref } from "@/lib/saved-shortlists";
import { Breadcrumbs } from "./entity-nav";
import { KnitIcon } from "./knit/knit-icon";
import { SatinBar } from "./knit/satin";
import { AreaPortalLinks } from "./match/portal-links";
import { useShareLink } from "./match/share-link";
import { useSearchPack } from "./match/use-search-pack";
import "../styles/compare.css";

/** "Highbury East" then " · N5" in its own span, which a phone leaves out. */
function ColumnName({ name }: { name: string }) {
  const at = name.lastIndexOf(" · ");
  if (at < 0) return <>{name}</>;
  return <>{name.slice(0, at)}<span className="compare-col__district"> · {name.slice(at + 3)}</span></>;
}

/** The brief for the areas side by side and this browser's own search; null for schools or homes, or until read. */
function useAreasBrief(table: CompareTable, source?: { mode: DataMode; release: string }): string | null {
  const [href, setHref] = useState<string | null>(null);
  useEffect(() => {
    if (table.kind !== "places" || !source) return;
    setHref(areasBriefHref({
      candidates: table.columns.map((column) => column.id as GeographyId),
      candidateNames: Object.fromEntries(table.columns.map((column) => [column.id, column.name])),
      profile: loadLocalProfile(DEFAULT_PROFILE), mode: source.mode, release: source.release,
    }));
  }, [table, source]);
  return href;
}

/** The saved ids of one kind, as /compare takes them. */
export function savedIdsFor(kind: CompareKind, saved: SavedSnapshot): string[] {
  if (kind === "places") return saved.areas.map((area) => area.geographyId);
  if (kind === "homes") return saved.homes.flatMap((home) => (home.uprn ? [home.uprn] : []));
  return saved.items.filter((item) => item.kind === "school").map((item) => item.id);
}

function KindTabs({ kind }: { kind: CompareKind }) {
  return (
    <nav className="compare-kinds" aria-label="Compare">
      {COMPARE_KINDS.map((entry) => (
        <Link key={entry.id} href={compareHref(entry.id, [])} aria-current={entry.id === kind ? "page" : undefined}
          data-testid={`compare-kind-${entry.id}`}>{entry.label}</Link>
      ))}
    </nav>
  );
}

/** /compare with no ids: the saved ones of that kind, or how to get some. */
export function CompareFromSaved({ kind }: { kind: CompareKind }) {
  const saved = useSaved();
  const router = useRouter();
  const ids = savedIdsFor(kind, saved);
  const href = ids.length > 0 ? compareHref(kind, ids) : null;
  useEffect(() => {
    if (href) router.replace(href);
  }, [href, router]);
  return (
    <>
      <h1>Compare</h1>
      <KindTabs kind={kind} />
      {ids.length === 0 && (
        <p className="compare-empty" data-testid="compare-empty">
          Nothing saved to compare yet. <Link href={SAVED_HREF}>Open Saved</Link>
        </p>
      )}
    </>
  );
}

/** Home for the schools comparison: a postcode kept on this device, never in the shared link. */
function HomePostcode() {
  const home = useHomePoint();
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState("");
  const [status, setStatus] = useState<"idle" | "busy" | "not-found">("idle");
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setStatus("busy");
    const point = await findHomePoint(text);
    if (!point) {
      setStatus("not-found");
      return;
    }
    saveHomePoint(point);
    setStatus("idle");
    setEditing(false);
    setText("");
  }
  if (home && !editing) {
    return (
      <p className="compare-home" data-testid="compare-home">
        <KnitIcon name="home" className="knit-inline" style={{ width: 16, height: 16 }} />
        <span>Home <strong>{home.postcode}</strong></span>
        <button type="button" className="link-button" onClick={() => { setText(home.postcode); setEditing(true); }}>Change</button>
        <button type="button" className="link-button" onClick={() => saveHomePoint(null)} data-testid="compare-home-clear">Clear</button>
      </p>
    );
  }
  return (
    <form className="compare-home" onSubmit={(event) => void submit(event)} data-testid="compare-home-form">
      <KnitIcon name="home" className="knit-inline" style={{ width: 16, height: 16 }} />
      <label htmlFor="compare-home-postcode">Home</label>
      <input id="compare-home-postcode" className="knit-field compare-home__input" value={text} placeholder="Postcode" autoComplete="postal-code"
        maxLength={10} required aria-invalid={status === "not-found" || undefined} aria-describedby={status === "not-found" ? "compare-home-error" : undefined}
        onChange={(event) => { setText(event.target.value); if (status === "not-found") setStatus("idle"); }} />
      <button type="submit" className="area-save-actions__button" disabled={status === "busy"}>Set</button>
      {status === "not-found" && <small id="compare-home-error" className="compare-home__error" role="status">Postcode not found</small>}
    </form>
  );
}

/** A figure with its "Best" check, its small second line, and its satin bar with home's tick. */
function Cell({ cell }: { cell: CompareCell }) {
  const text = cell.href ? <a className="compare-link" href={cell.href} rel="noopener noreferrer" target="_blank">{cell.text}</a> : cell.text;
  return (
    <>
      <span className="compare-cell">
        {cell.best ? <strong>{text}</strong> : <span>{text}</span>}
        {cell.best && (
          <span className="compare-best" data-testid="compare-best" title="Best">
            <KnitIcon name="check" colour="var(--on-primary)" className="knit-glyph" style={{ width: 11, height: 11 }} />
            <span className="sr-only">Best</span>
          </span>
        )}
      </span>
      {cell.note && <small className="compare-note">{cell.note}</small>}
      {cell.bar !== null && (
        <span className="compare-track">
          <SatinBar value={cell.bar} colour={barColour(cell.best)} width={88} height={10} className="compare-bar" />
          {cell.tick !== undefined && <i className="compare-tick" style={{ left: `${(cell.tick * 100).toFixed(1)}%` }} aria-hidden="true" />}
        </span>
      )}
    </>
  );
}

/**
 * Compare v2: one kind side by side. Each row marks its best value (where better has a direction)
 * in bold with a "Best" tag and draws a satin bar where the figures share a scale. Phones scroll
 * the columns sideways under a fixed first column. Share copies this page's link (ids only).
 */
export function CompareView({ table: served, source, schools }: {
  table: CompareTable;
  /** Areas only: the data the brief reads (Compare › Brief: the one way to a brief). */
  source?: { mode: DataMode; release: string };
  /** Schools only: the slim inputs, rebuilt here with the home postcode's rows. */
  schools?: SchoolCompareInput[];
}) {
  const home = useHomePoint();
  const table = useMemo(() => (schools && home ? schoolsTable(schools, home.at) : served), [schools, home, served]);
  const shared = useShareLink("anyone with it sees the same comparison");
  const ids = table.columns.map((column) => column.id);
  const brief = useAreasBrief(table, source);
  // This browser's search, read after hydration: the portal links pass on its ceiling and bedrooms.
  const [profile, setProfile] = useState<PreferenceProfile>(DEFAULT_PROFILE);
  useEffect(() => setProfile(loadLocalProfile(DEFAULT_PROFILE)), []);
  // CUJ03 step 2: with a search, its score and the trips to its places, scored as the map does.
  const searching = table.kind === "places" && source !== undefined && !isUnsetProfile(profile) && searchCriteria(profile).length > 0;
  const pack = useSearchPack(searching ? searchKey(profile) : null, source?.mode ?? "demo", source?.release ?? "demo");
  const rows = useMemo(() => withSearchRows(table, searching && pack !== "failed" ? pack : null, profile),
    [table, searching, pack, profile]);
  const tailored = searching ? tailorLine(pageTailor(profile, true)) : "";
  return (
    <>
      {/* CUJ03 board step 2: Saved › Compare. */}
      <Breadcrumbs crumbs={[{ label: "Saved", href: SAVED_HREF }, { label: "Compare", href: null }]} />

      <div className="compare-head">
        <h1>Compare</h1>
        <div className="compare-actions">
          {brief && (
            <a className="area-save-actions__button" href={brief} data-testid="compare-brief">
              <KnitIcon name="note" className="knit-inline" style={{ width: 14, height: 14 }} /> Brief
            </a>
          )}
          <button type="button" className="area-save-actions__button" data-testid="compare-share"
            onClick={() => void shared.share(window.location.href, "A comparison on close knit")}>
            Share
          </button>
          {ids.length < maxCompareColumns(table.kind) && (
            <Link className="area-save-actions__button" href={SAVED_HREF} data-testid="compare-add">
              <KnitIcon name="plus" className="knit-inline" style={{ width: 14, height: 14 }} /> Add
            </Link>
          )}
        </div>
      </div>
      <KindTabs kind={table.kind} />
      {tailored && (
        <p className="compare-tailored">
          <Link href="/?layer=personal-match" className="chip-button tailor-chip" data-testid="compare-tailored">
            Tailored to: {tailored} <span aria-hidden="true">✎</span>
          </Link>
        </p>
      )}
      {shared.status}
      {schools && <HomePostcode />}
      <div className="compare-scroll" data-testid="compare-table" data-columns={ids.length}>
        <table className="compare-table">
          <thead>
            <tr>
              <td />
              {table.columns.map((column) => (
                <th key={column.id} scope="col" data-testid="compare-column" data-id={column.id}>
                  <span className="compare-col">
                    {/* The district after " · " drops on a phone so two columns fit (CUJ03 phone board). */}
                    {column.href ? <Link href={column.href} className="compare-col__name" title={column.name}><ColumnName name={column.name} /></Link>
                      : <span className="compare-col__name" title={column.name}><ColumnName name={column.name} /></span>}
                    <small className="compare-col__tag">{column.tag}</small>
                  </span>
                  {ids.length > 2 && (
                    <Link className="compare-col__remove" href={compareHref(table.kind, ids.filter((id) => id !== column.id))}
                      aria-label={`Remove ${column.name}`} data-testid="compare-remove">
                      <KnitIcon name="cross" className="knit-glyph" style={{ width: 12, height: 12 }} />
                    </Link>
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row) => (
              <Fragment key={row.label}>
                {row.section && (
                  <tr className="compare-section" data-testid="compare-section">
                    <th scope="colgroup" colSpan={ids.length + 1}><span>{row.section}</span></th>
                  </tr>
                )}
                <tr data-testid="compare-row" data-row={row.label}>
                  <th scope="row" title={row.note}>{row.label}</th>
                  {row.cells.map((cell, index) => (
                    <td key={ids[index]} data-best={cell.best ? "" : undefined} data-bar={cell.bar ?? undefined}><Cell cell={cell} /></td>
                  ))}
                </tr>
              </Fragment>
            ))}
            {table.kind === "places" && (
              // No dead end: each area's page and its homes on the portals (the search's ceiling and bedrooms).
              <tr data-testid="compare-next" className="compare-next">
                <th scope="row">Next</th>
                {table.columns.map((column) => (
                  <td key={column.id}>
                    <span className="compare-next__links">
                      {column.href && <Link className="portal-links__link" href={column.href} data-testid="compare-area-page">Area page<span aria-hidden="true"> →</span></Link>}
                      <AreaPortalLinks outcode={column.outcode ?? titleDistrict(column.name)} profile={profile} from="compare" />
                    </span>
                  </td>
                ))}
              </tr>
            )}
          </tbody>
        </table>
      </div>
      {rows.length === 0 && <p className="compare-empty">No figures to compare for these yet.</p>}
      {table.notes && table.notes.length > 0 && (
        <div className="compare-notes" data-testid="compare-notes">
          {table.notes.map((note) => <p key={note}>{note}</p>)}
        </div>
      )}
    </>
  );
}
