import type { Ref } from "react";

import { areaTitle, searchName, type FriendlyAreaFields } from "@/lib/area-labels";

/**
 * An area's heading: its friendly name and postcode district only
 * ("Alperton East · HA0"), for sight and screen readers alike. The official
 * name and code live in the page's Sources. Without a friendly name the
 * official name is the heading on its own.
 */
export function AreaTitle({ officialName, fields, fallback, headingRef, testId, words }: {
  officialName: string | null | undefined;
  fields: FriendlyAreaFields | null | undefined;
  fallback: string;
  headingRef?: Ref<HTMLHeadingElement>;
  testId?: string;
  /**
   * A permanent page's search words after the name, as its title has them (SEO board item 2):
   * "Walthamstow Central, E17: house prices, crime and schools", the name still the biggest words.
   */
  words?: string;
}) {
  const { title } = areaTitle(officialName, fields);
  const name = title ?? fallback;
  return (
    <div className="area-title">
      <h1 ref={headingRef} tabIndex={headingRef ? -1 : undefined} data-testid={testId}>
        {words ? <>{searchName(name)}<span className="area-title__words">: {words}</span></> : name}
      </h1>
    </div>
  );
}
