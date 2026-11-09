"""The page cache in front of the web app (deploy/edge-cache/nginx.conf, docs/edge-cache.md): only what is the same for
everyone is kept, failures never are, and nothing is deleted: versions in the key decide what a deploy or a release misses."""
import re
import unittest
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1]
CONF = (DEPLOY / "edge-cache" / "nginx.conf").read_text()
CADDY = (DEPLOY / "Caddyfile").read_text()
PROD = (DEPLOY / "docker-compose.prod.yml").read_text()
SHIP = (DEPLOY / "ship.sh").read_text()


def location(start: str) -> str:
    public = CONF[CONF.index("listen 4181;"):]
    return re.search(rf"{re.escape(start)} \{{(.*?)\n        \}}", public, re.S).group(1)


class EdgeCacheTests(unittest.TestCase):
    def test_pages_keep_only_a_200_for_30_days(self):
        body = location("location /")
        self.assertIn("proxy_cache pages;", body)
        self.assertIn("proxy_cache_valid 200 30d;", body)
        self.assertNotRegex(CONF, r"proxy_cache_valid (any|404|403|301|302|500|503)")

    def test_ten_gb_in_two_zones_for_30_days(self):
        self.assertRegex(CONF, r"proxy_cache_path /var/cache/nginx/pages .*keys_zone=pages:\d+m max_size=7g inactive=30d")
        self.assertRegex(CONF, r"proxy_cache_path /var/cache/nginx/data .*keys_zone=data:\d+m max_size=3g inactive=30d")

    def test_entries_are_kept_gzipped_and_unpacked_for_a_client_that_cannot_take_it(self):
        self.assertIn("proxy_set_header Accept-Encoding gzip;", CONF)
        self.assertIn("gunzip on;", CONF)
        self.assertIn("gzip_proxied any;", CONF, "Caddy's Via header would otherwise unpack every answer")

    def test_api_answers_are_gzipped_on_their_way_in_as_next_does_not(self):
        api = CONF[CONF.index("location ^~ /api/ {"):]
        self.assertEqual(api.count("proxy_pass http://127.0.0.1:4182$plain_uri;"), 2)
        inner = CONF[CONF.index("listen 127.0.0.1:4182;"):CONF.index("listen 4181;")]
        self.assertIn("gzip on;", inner)
        self.assertIn("application/json", inner)
        self.assertIn("application/vnd.mapbox-vector-tile", inner)
        self.assertIn("proxy_pass $web$request_uri;", inner)

    def test_a_page_key_carries_its_route_and_data_versions(self):
        self.assertIn('proxy_cache_key "$http_host$plain_uri|$http_rsc|$route_version|$data_version";', location("location /"))

    def test_a_public_file_or_sitemap_lives_in_data_with_versions(self):
        body = location(r"location ~ \.[a-zA-Z0-9]+$")
        self.assertIn("proxy_cache data;", body)
        self.assertIn("$route_version|$data_version", body)

    def test_the_apps_files_have_no_version_so_a_kept_page_finds_them(self):
        body = location("location ^~ /_next/static/")
        self.assertIn("proxy_cache data;", body)
        self.assertNotIn("version", body)

    def test_a_query_on_a_file_cannot_fill_the_zone(self):
        """These paths skip the limiter, so /big.js?1..N would each be a new entry pushing tiles and packs out."""
        self.assertIn('proxy_cache_key "$http_host$uri";', location("location ^~ /_next/static/"))
        self.assertIn('proxy_cache_key "$http_host$uri|', location(r"location ~ \.[a-zA-Z0-9]+$"))

    def test_the_api_decides_for_itself_but_for_sections_layers_and_tiles(self):
        body = CONF[CONF.index("location ^~ /api/ {"):]
        outer = body[:body.index("location ~ ^/api/v1/")]
        self.assertNotIn("Cache-Control", outer, "My match answers no-store: this must be honoured")
        self.assertNotIn("proxy_cache_valid", outer)
        inner = body[body.index("location ~ ^/api/v1/(areas|tiles|value-packs)/"):]
        self.assertIn("proxy_ignore_headers Cache-Control Expires Vary;", inner)
        self.assertIn("proxy_cache_valid 200 30d;", inner)

    def test_a_personal_answer_is_never_kept_even_where_cache_control_is_ignored(self):
        """/api/v1/areas/X/similar?outsideZones= is My match: no-store, under the location that ignores Cache-Control.
        A location's proxy_no_cache replaces the server's, so the server's values are repeated."""
        inner = CONF[CONF.index("location ~ ^/api/v1/(areas|tiles|value-packs)/"):]
        self.assertIn("proxy_no_cache $upstream_http_x_close_knit_unavailable $http_x_close_knit_team $marked_personal "
                      "$cookie_ck_preview;", inner)
        self.assertRegex(CONF, r'map \$upstream_http_cache_control \$marked_personal \{\s+"~\*no-store\|private" 1;')

    def test_the_release_in_a_map_url_is_not_in_the_key_and_v_is(self):
        """With ?v= the API answers immutable, so a URL naming a new release must never get the old one's entry."""
        self.assertIn('proxy_cache_key "$http_host$key_without_release|$data_version";', CONF)
        self.assertIn("map $plain_uri $key_without_release", CONF)
        self.assertNotIn("[?&]v=", CONF)

    def test_a_page_that_did_not_load_and_our_checks_are_never_kept(self):
        self.assertIn("proxy_no_cache $upstream_http_x_close_knit_unavailable $http_x_close_knit_team "
                      "$cookie_ck_preview;", CONF)
        self.assertIn("$http_x_close_knit_team", re.search(r"proxy_cache_bypass (.*);", CONF).group(1))

    def test_the_owners_preview_is_never_read_from_or_kept(self):
        """FLAGS.md CLOSE_KNIT_PREVIEW_KEY: a browser with ck_preview may see flags others do not, so every location
        that keeps anything skips it both ways (the server's lines, and the one location that replaces them)."""
        self.assertIn("$cookie_ck_preview", re.search(r"proxy_cache_bypass (.*);", CONF).group(1))
        kept = [line for line in CONF.splitlines() if line.strip().startswith("proxy_no_cache ")]
        self.assertEqual(len(kept), 2)
        self.assertTrue(all("$cookie_ck_preview" in line for line in kept), kept)

    def test_a_page_asking_for_a_new_copy_replaces_the_entry_and_the_app_never_sees_the_parameter(self):
        self.assertIn("$arg_ck_fresh", re.search(r"proxy_cache_bypass (.*);", CONF).group(1))
        self.assertIn("&ck_fresh=1$", CONF)
        self.assertNotRegex(CONF, r"proxy_pass \$web;", "proxy_pass must carry the URI without ck_fresh")

    def test_a_failed_request_for_a_new_copy_serves_the_kept_one(self):
        body = location("location /")
        self.assertIn("error_page 502 504 = @kept;", body)
        kept = location("location @kept")
        self.assertIn('if ($arg_ck_fresh = "") {', kept, "any other request goes straight back to Caddy, which retries")
        self.assertIn("proxy_cache_bypass 0;", kept)
        self.assertEqual(re.search(r"proxy_cache_key (.*);", kept).group(1), re.search(r"proxy_cache_key (.*);", body).group(1))

    def test_html_and_navigation_data_never_share_an_entry(self):
        self.assertIn("$http_rsc", location("location /"))

    def test_a_recreated_web_container_is_found(self):
        self.assertIn("resolver 127.0.0.11", CONF)
        self.assertIn("proxy_pass $web$plain_uri;", CONF)
        self.assertNotIn("proxy_pass http://web", CONF, "a fixed name is resolved once, at start")

    def test_stale_copies_serve_when_the_web_is_down(self):
        self.assertIn("proxy_cache_use_stale error timeout updating http_500 http_502 http_503 http_504;", CONF)

    def test_the_client_address_reaches_the_app(self):
        self.assertNotRegex(CONF, r"proxy_set_header X-Forwarded-For", "Caddy's header passes through unchanged")

    def test_caddy_sends_pages_through_it_falls_back_to_the_web_and_sends_mcp_past_it(self):
        self.assertIn("import cached_proxy edge-cache:4181 web:4180", CADDY)
        self.assertIn("import proxy mcp:8080", CADDY)
        snippet = CADDY[CADDY.index("(cached_proxy) {"):CADDY.index("{$CLOSE_KNIT_DOMAIN} {")]
        self.assertIn("lb_policy first", snippet)
        self.assertRegex(snippet, r"fail_duration \d+s", "without it a dead first upstream is tried again and again")
        self.assertIn("edge-cache:", PROD)
        self.assertIn("close-knit-edge-cache:/var/cache/nginx", PROD)

    def test_a_web_container_being_replaced_is_waited_for_not_shown(self):
        """nginx is up, the web is not: its 502 or 504 is retried on the web, which waits as any upstream does."""
        snippet = CADDY[CADDY.index("(cached_proxy) {"):CADDY.index("{$CLOSE_KNIT_DOMAIN} {")]
        self.assertIn("@web_away status 502 504", snippet)
        self.assertRegex(snippet, r"handle_response @web_away \{\s+import proxy \{args\[1\]\}")

    def test_only_reads_are_retried_and_a_write_goes_straight_to_the_web(self):
        """nothing is kept from a POST, and its body is spent once nginx has it, so it could not be retried."""
        snippet = CADDY[CADDY.index("(cached_proxy) {"):CADDY.index("{$CLOSE_KNIT_DOMAIN} {")]
        self.assertIn("@reads method GET HEAD", snippet)
        self.assertRegex(snippet, r"\}\s+handle \{\s+import proxy \{args\[1\]\}\s+\}")

    def test_only_the_loopback_reaches_it_directly(self):
        self.assertIn('ports: ["127.0.0.1:4181:4181"]', PROD)
        self.assertIn("./edge-cache:/etc/nginx/edge-cache:ro", PROD, "edge_versions.py renames its maps into place")

    def test_a_deploy_deletes_nothing_and_learns_the_routes_after_the_new_web_answers(self):
        web = SHIP.index("up -d --build --no-deps api mcp web")
        routes = SHIP.index("tools/edge_versions.py routes --reload")
        self.assertLess(web, routes)
        self.assertLess(SHIP.index("wget -q -O /dev/null http://127.0.0.1:4180/privacy"), routes)
        self.assertEqual(SHIP.count("find /var/cache/nginx/pages -mindepth 1 -delete"), 1)
        self.assertLess(SHIP.index("|| { $compose up -d --no-deps --force-recreate edge-cache"),
                        SHIP.index("find /var/cache/nginx/pages -mindepth 1 -delete"), "only when moving to versioned keys")

    def test_the_maps_exist_before_anything_can_restart_nginx(self):
        self.assertLess(SHIP.index("tools/edge_versions.py write"), SHIP.index("$compose build api mcp web"))

    def test_a_deploy_starts_the_key_tier_and_installs_the_daily_run(self):
        self.assertIn("nohup python3 tools/warm-cache.py --tier key", SHIP)
        self.assertIn("{ setsid nohup python3 tools/warm-cache.py --tier key >> /srv/backups/warm-cache.out 2>&1 </dev/null & }", SHIP,
                      "cd && x & backgrounds a subshell holding ssh's output open, and ssh waits out the whole run")
        self.assertRegex(SHIP, r'line="50 4 \* \* \* .*edge_versions.py sync.*warm-cache.py --tier key')
        self.assertIn('grep -qF "tools/warm-cache.py"', SHIP)

    def test_a_hidden_home_reaches_the_cache_within_a_minute(self):
        self.assertRegex(SHIP, r'line="\* \* \* \* \* .*edge_versions.py hidden')
        self.assertIn('grep -qF "edge_versions.py hidden"', SHIP)

    def test_a_reboot_resumes_a_full_warm_up(self):
        self.assertIn("@reboot sleep 300; cd /srv/close-knit/deploy && python3 tools/warm-cache.py --tier all", SHIP)
        self.assertIn('grep -qF "warm-cache.py --tier all"', SHIP)
