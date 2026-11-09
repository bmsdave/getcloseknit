import type { Metadata } from "next";
import Link from "next/link";

import { AreaPageShell } from "@/components/area-pages";
import { BreadcrumbData } from "@/components/breadcrumb-data";
import { Breadcrumbs } from "@/components/entity-nav";
import { KnitIcon } from "@/components/knit/knit-icon";
import { DATA_STORIES, STORIES_PATH, STORY_SLUGS, storyCsvPath, storyPath } from "@/lib/data-stories";
import { pageMetadata } from "@/lib/seo";

import "./stories.css";

export const metadata: Metadata = pageMetadata({
  title: "Data stories",
  description: "London's areas ranked by one open figure each: quiet streets, green and trees, minutes to a station. Dated, with sources and a CSV.",
  path: STORIES_PATH,
});

const crumbs = [{ label: "Guide", href: "/guide" }];

export default function StoriesIndexPage() {
  return (
    <AreaPageShell testId="stories-index" className="story-page">
      <Breadcrumbs label="Where this sits" crumbs={crumbs} />
      <BreadcrumbData crumbs={[...crumbs, { label: "Data stories", href: null }]} path={STORIES_PATH} />
      <h1>Data stories</h1>
      <p className="area-page__method">London&apos;s areas ranked by one open figure each, dated, with sources and a CSV.</p>
      <ul className="story-cards">
        {STORY_SLUGS.map((slug) => (
          <li key={slug} className="story-card" data-testid={`story-card-${slug}`}>
            <KnitIcon name={DATA_STORIES[slug].icon} colour="var(--yarn-tangerine)" className="story-card__icon" />
            <span className="story-card__text">
              <Link href={storyPath(slug)}><strong>{DATA_STORIES[slug].title}</strong></Link>
              <span>{DATA_STORIES[slug].description}</span>
              <a href={storyCsvPath(slug)} download>CSV</a>
            </span>
          </li>
        ))}
      </ul>
    </AreaPageShell>
  );
}
