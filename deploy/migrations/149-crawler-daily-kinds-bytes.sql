-- All site traffic by category in crawler_daily (migration 145; docs/product-analytics.md "AI assistants and
-- crawlers"), for the Grafana "Close Knit · Traffic and bots" dashboard.
--
-- kind: training (copies pages for a model, web/src/lib/ai-crawlers.ts AI_TRAINING_CRAWLERS), seo (SEO_CRAWLERS),
-- search (a search engine's index), ai-search (an AI answer engine's index: OAI-SearchBot, Claude-SearchBot,
-- PerplexityBot), assistant (a fetch for one person's question), preview (a link preview), mcp-registry (an MCP
-- directory checking our server), other (any other bot, under its own name) and unnamed (a user agent that names no
-- bot: bot is browser or script, counted only at the crawler trap and for 403s).
-- Per row, besides requests: bytes served (Caddy's size), forbidden (403s: a refused training or SEO bot, or a client
-- the crawler trap banned), unavailable (503s: a page or the limiter said come back later) and shells (a data page
-- answered 2xx so small it is the "didn't load" page, deploy/tools/crawler_daily.py SHELL_BYTES).
-- Still only names and counts: no address, user agent or URL. The role close_knit_analytics already reads the table
-- (145). Days counted before this keep zero bytes until counted again (tools/crawler-daily.sh --days 30). A second
-- run changes nothing.
ALTER TABLE crawler_daily DROP CONSTRAINT IF EXISTS crawler_daily_kind_check;

-- AI search engines were counted as search before.
UPDATE crawler_daily SET kind = 'ai-search'
WHERE kind = 'search' AND bot IN ('oai-searchbot', 'claude-searchbot', 'perplexitybot');

ALTER TABLE crawler_daily ADD CONSTRAINT crawler_daily_kind_check
    CHECK (kind IN ('training', 'seo', 'search', 'ai-search', 'assistant', 'preview', 'mcp-registry', 'other', 'unnamed'));

ALTER TABLE crawler_daily ADD COLUMN IF NOT EXISTS bytes bigint NOT NULL DEFAULT 0 CHECK (bytes >= 0);
ALTER TABLE crawler_daily ADD COLUMN IF NOT EXISTS forbidden integer NOT NULL DEFAULT 0 CHECK (forbidden >= 0);
ALTER TABLE crawler_daily ADD COLUMN IF NOT EXISTS unavailable integer NOT NULL DEFAULT 0 CHECK (unavailable >= 0);
ALTER TABLE crawler_daily ADD COLUMN IF NOT EXISTS shells integer NOT NULL DEFAULT 0 CHECK (shells >= 0);
