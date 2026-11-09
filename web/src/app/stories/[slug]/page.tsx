import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { connection } from "next/server";

import { AreaPageShell, AreaUnavailable, DemoNote } from "@/components/area-pages";
import { BreadcrumbData } from "@/components/breadcrumb-data";
import { Breadcrumbs } from "@/components/entity-nav";
import { SatinValueBar } from "@/components/knit/satin";
import {
  DATA_STORIES, dayLabel, STORIES_PATH, STORY_SLUGS, STORY_TOP, storyBySlug, storyCsvPath, storyJsonLd, storyPath, storyPeriod,
} from "@/lib/data-stories";
import { loadStory } from "@/lib/data-stories-data";
import { pageMetadata, siteOrigin } from "@/lib/seo";

import { RANKING_BAR_COLOUR } from "../../rankings/[slug]/ranking-view";
import "../../rankings/[slug]/ranking.css";
import "../stories.css";

interface StoryPageProps { params: Promise<{ slug: string }> }

export async function generateMetadata({ params }: StoryPageProps): Promise<Metadata> {
  const story = storyBySlug((await params).slug);
  return story ? pageMetadata({ title: story.title, description: story.description, path: storyPath(story.slug) }) : {};
}

/**
 * A data story (board "Data stories", option A): the dated key line, the first areas with a satin bar, every borough,
 * how it is made, sources and licences, the CSV and the JSON-LD Article + Dataset. Figures come from the served layer.
 */
export default async function StoryPage({ params }: StoryPageProps) {
  const story = storyBySlug((await params).slug);
  if (!story) notFound();
  await connection();
  const loaded = await loadStory(story);
  if (!loaded) return <AreaUnavailable />;
  const { built, day } = loaded;
  const period = storyPeriod(story, loaded.period);
  const origin = await siteOrigin();
  const max = Math.max(0, ...built.rows.map((row) => row.value));
  const crumbs = [{ label: "Guide", href: "/guide" }, { label: "Data stories", href: STORIES_PATH }];
  const path = storyPath(story.slug);
  return (
    <AreaPageShell testId="story-page" className="story-page">
      {origin && <script type="application/ld+json" dangerouslySetInnerHTML={{
        __html: storyJsonLd(origin, story, { day, period: loaded.period, areas: built.rows.length }),
      }} />}
      <Breadcrumbs label="Where this story sits" crumbs={crumbs} />
      <BreadcrumbData crumbs={[...crumbs, { label: story.title, href: null }]} path={path} />
      <div className="ranking-title">
        <h1>{story.title}</h1>
        <span className="story-actions">
          <a className="ranking-title__map" href={storyCsvPath(story.slug)} download data-testid="story-csv">
            CSV <span aria-hidden="true">↓</span>
          </a>
          <a className="ranking-title__map" href={`/?layer=${story.metric}`} data-testid="story-on-map">
            On map <span aria-hidden="true">↗</span>
          </a>
        </span>
      </div>
      <p className="area-page__method" data-testid="story-dated">
        {day && <><time dateTime={day}>Data as of {dayLabel(day)}</time> · </>}
        {story.sourceShort}{period ? `, ${period}` : ""}
      </p>
      <DemoNote mode={loaded.mode} />
      {built.lead && <p className="ranking-takeaway" data-testid="story-lead">{built.lead}</p>}

      <h2 className="story-heading">{story.topHeading}</h2>
      {built.rows.length > 0 ? (
        <table className="area-page__table area-page__ranking ranking-list" data-testid="story-table">
          <thead>
            <tr>
              <th scope="col">#</th>
              <th scope="col">Area</th>
              <th scope="col" className="area-page__parent">Borough</th>
              <th scope="col">{story.column}</th>
            </tr>
          </thead>
          <tbody>
            {built.rows.slice(0, STORY_TOP).map((row) => (
              <tr key={row.geographyId}>
                <td>{row.rank}</td>
                <th scope="row">
                  <Link href={row.href}>{row.name}</Link>
                  <span className="area-page__note area-page__parent-inline">{row.borough}</span>
                </th>
                <td className="area-page__parent">{row.borough}</td>
                <td><SatinValueBar value={row.value} max={max} colour={RANKING_BAR_COLOUR} label={story.format(row.value)} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : <p className="methodology-card">These figures are unknown for now.</p>}

      {built.boroughs.length > 0 && (
        <>
          <h2 className="story-heading">Every borough</h2>
          <table className="area-page__table" data-testid="story-boroughs">
            <thead>
              <tr><th scope="col">Borough</th><th scope="col">{story.column}</th><th scope="col">{story.meetsColumn}</th></tr>
            </thead>
            <tbody>
              {built.boroughs.map((borough) => (
                <tr key={borough.geographyId}>
                  <th scope="row"><Link href={borough.href}>{borough.name}</Link></th>
                  <td>{story.format(borough.value)}</td>
                  <td>{borough.meeting} of {borough.areas}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}

      <section className="methodology-card" aria-labelledby="story-method" data-testid="story-method">
        <h2 id="story-method">How it is made</h2>
        {story.method.map((line) => <p key={line}>{line}</p>)}
        <p>Areas are the census&apos;s middle-size areas (MSOAs, about 8,000 people each), named as people say them.</p>
      </section>
      <section className="methodology-card" aria-labelledby="story-sources" data-testid="story-sources">
        <h2 id="story-sources">Sources and licences</h2>
        {story.sources.map((source) => (
          <p key={source.name}>
            <a href={source.url}>{source.name}</a> · <a href={source.licenceUrl}>{source.licence}</a>. {source.attribution}
          </p>
        ))}
        <p>
          The <a href={storyCsvPath(story.slug)} download>CSV</a> lists all {built.rows.length.toLocaleString("en-GB")} areas
          under the same licence; its first lines (starting #) name the sources. Cite this page.
        </p>
      </section>
      <nav className="story-more" aria-label="More data stories">
        <h2>More data stories</h2>
        <ul>
          {STORY_SLUGS.filter((slug) => slug !== story.slug).map((slug) => (
            <li key={slug}><Link href={storyPath(slug)}>{DATA_STORIES[slug].title}</Link></li>
          ))}
        </ul>
      </nav>
    </AreaPageShell>
  );
}
