import Link from "next/link";

import { loadAreaPages, loadBoroughs } from "@/lib/area-pages-data";
import { browseAreas } from "@/lib/browse-areas";
import "../styles/area-answer.css";

/**
 * Browse areas, under the map (SEO board item 4): regions, then London's boroughs, then the London areas with
 * the most sales, all plain links in the server HTML. The map stays first; nothing here moves it.
 * Nothing renders when the area tree can't be read (the map still works).
 */
export async function BrowseAreasSection() {
  const [loaded, london] = await Promise.all([loadBoroughs(), loadAreaPages()]);
  if (!loaded) return null;
  const links = browseAreas(loaded.boroughs, london?.index ?? null);
  return (
    <section className="browse-areas" aria-labelledby="browse-areas-title" data-testid="browse-areas">
      <div className="browse-areas__card">
        <h2 id="browse-areas-title">Browse areas</h2>
        <div className="browse-areas__cols">
          <nav aria-label="Regions">
            <h3>Regions</h3>
            <ul className="browse-areas__list" data-testid="browse-regions">
              {links.regions.map((link) => <li key={link.href}><Link href={link.href}>{link.label}</Link></li>)}
            </ul>
            <Link className="browse-areas__more" href="/area/england">All {links.councils.toLocaleString("en-GB")} councils in England</Link>
          </nav>
          <nav aria-label="London boroughs">
            <h3>London boroughs</h3>
            <ul className="browse-areas__list browse-areas__list--boroughs" data-testid="browse-boroughs">
              {links.boroughs.map((link) => <li key={link.href}><Link href={link.href}>{link.label}</Link></li>)}
            </ul>
          </nav>
          {links.busiest.length > 0 && (
            <nav aria-label="London areas with the most sales">
              <h3>Most sales in London</h3>
              <ul className="browse-areas__list" data-testid="browse-busiest">
                {links.busiest.map((link) => <li key={link.href}><Link href={link.href}>{link.label}</Link></li>)}
              </ul>
              <p className="browse-areas__note">Areas with the most HM Land Registry sales behind their price, one per borough.</p>
            </nav>
          )}
        </div>
        <ul className="browse-areas__tags">
          <li><Link href="/rankings">Rankings</Link></li>
          <li><Link href="/schools">Schools</Link></li>
          <li><Link href="/area/london">London boroughs compared</Link></li>
          <li><Link href="/area/england">England</Link></li>
        </ul>
      </div>
    </section>
  );
}
