import type { Metadata } from "next";
import { connection } from "next/server";

import { AreaPageShell } from "@/components/area-pages";
import { BreadcrumbData } from "@/components/breadcrumb-data";
import { Breadcrumbs } from "@/components/entity-nav";
import { SchoolRankBuilder } from "@/components/schools/school-rank-builder";
import { hubBoroughs, hubScope } from "@/lib/schools-hub";
import { loadSchoolDirectory } from "@/lib/schools-hub-data";
import { pageMetadata } from "@/lib/seo";

import "../../rankings/rankings.css";
import "@/styles/school-filter.css";
import "@/styles/schools-hub.css";
import "@/styles/school-rank.css";

export const metadata: Metadata = pageMetadata({
  title: "Build your own school top",
  description: "Weigh the school figures that matter to you (results, progress, attendance, Ofsted, Parent View) and rank the schools of a borough or all of London.",
  path: "/schools/rank",
});

/**
 * /schools/rank (issue #197): the hub's "Build your own top". The builder runs in the browser: the criteria are part
 * of a household's search, POSTed and never in the address except in a shared #rankschools= link.
 */
export default async function SchoolRankPage() {
  await connection();
  const boroughs = hubBoroughs((await loadSchoolDirectory())?.schools ?? []);
  const scope = hubScope(boroughs);
  const crumbs = [
    { label: scope, href: scope === "London" ? "/area/london" : "/area/england" },
    { label: "Schools", href: "/schools" },
    { label: "Your top", href: null },
  ];
  return (
    <AreaPageShell testId="school-rank-page" className="rankings-index schools-hub">
      <Breadcrumbs label="Where this sits" crumbs={crumbs} />
      <BreadcrumbData crumbs={crumbs} path="/schools/rank" />
      <div className="rankings-index__head">
        <h1>Build your own top</h1>
        <p>Your measures, your weights. A ranking is not a place.</p>
      </div>
      <SchoolRankBuilder boroughs={boroughs} england={scope === "England"} />
      <p className="area-page__note schools-hub__sources">
        Sources: Department for Education (performance tables, census, workforce, finance, admissions), Ofsted (inspections,
        Parent View). Contains public sector information licensed under the Open Government Licence v3.0.
      </p>
    </AreaPageShell>
  );
}
