/** The data stories' slugs and paths (lib/data-stories.ts), apart so the sitemap and llms.txt read them without the stories. */
export const STORY_SLUGS = ["quiet-areas", "greenest-areas", "station-minutes"] as const;
export type StorySlug = (typeof STORY_SLUGS)[number];

export const STORIES_PATH = "/stories";
export const storyPath = (slug: StorySlug) => `${STORIES_PATH}/${slug}`;
export const storyCsvPath = (slug: StorySlug) => `${storyPath(slug)}/data.csv`;
