-- How AI assistants and crawlers reach Close Knit (docs/product-analytics.md "AI assistants and crawlers").
--
-- crawler_daily: requests per day from known crawlers and assistant fetchers, counted from the Caddy access log
-- by deploy/tools/crawler-daily.sh (deploy/tools/crawler_daily.py) because that log is deleted after 30 days.
-- Only the bot's name, its kind, the kind of page (never the address) and the status class are kept; no IP
-- address, user agent or URL. Our own requests (X-Close-Knit-Team: 1, user agent ck-*) are left out. A day is
-- replaced as a whole when it is counted again. Production-only like product_event; read on the Grafana
-- "Close Knit · Claude and agents" dashboard (GEO row).
CREATE TABLE IF NOT EXISTS crawler_daily (
    day date NOT NULL,
    bot text NOT NULL CHECK (bot ~ '^[a-z0-9-]{2,40}$'),
    kind text NOT NULL CHECK (kind IN ('search', 'assistant', 'training', 'other')),
    target text NOT NULL CHECK (target ~ '^[a-z0-9-]{2,20}$'),
    status_class text NOT NULL CHECK (status_class IN ('1xx', '2xx', '3xx', '4xx', '5xx')),
    requests integer NOT NULL CHECK (requests > 0),
    PRIMARY KEY (day, bot, kind, target, status_class)
);

GRANT SELECT ON crawler_daily TO close_knit_analytics;

-- Visits from AI assistants under one name per engine (area_api.usage.SOURCE_ALIASES, which the page and the API
-- now send): before this, ChatGPT came as both chatgpt and chatgpt.com. Gemini visits stored as google cannot be
-- told apart and stay google. Then props.source_group as area_api.usage.source_group sets it. A second run
-- changes nothing.
UPDATE product_event e SET props = e.props || jsonb_build_object('source', a.name)
FROM (VALUES
    ('chatgpt.com', 'chatgpt'), ('chat.openai.com', 'chatgpt'), ('openai.com', 'chatgpt'), ('openai', 'chatgpt'),
    ('claude.ai', 'claude'), ('perplexity.ai', 'perplexity'), ('gemini.google.com', 'gemini'),
    ('bard.google.com', 'gemini'), ('copilot.microsoft.com', 'copilot'), ('copilot.cloud.microsoft', 'copilot'),
    ('chat.deepseek.com', 'deepseek'), ('deepseek.com', 'deepseek'), ('grok.com', 'grok'),
    ('chat.mistral.ai', 'mistral'), ('meta.ai', 'meta-ai'), ('phind.com', 'phind'), ('bing.com', 'bing'),
    ('duckduckgo.com', 'duckduckgo'), ('ecosia.org', 'ecosia'), ('search.yahoo.com', 'yahoo'),
    ('yandex.ru', 'yandex'), ('yandex.com', 'yandex'), ('search.brave.com', 'brave')
) AS a (raw, name)
WHERE e.name = 'page_view' AND e.props->>'source' = a.raw;

UPDATE product_event SET props = props || '{"source_group": "ai"}'
WHERE name = 'page_view' AND NOT props ? 'source_group' AND props->>'source' IN
    ('chatgpt', 'claude', 'perplexity', 'gemini', 'copilot', 'deepseek', 'grok', 'mistral', 'meta-ai', 'phind', 'mcp');

UPDATE product_event SET props = props || '{"source_group": "search"}'
WHERE name = 'page_view' AND NOT props ? 'source_group' AND props->>'source' IN
    ('google', 'bing', 'duckduckgo', 'ecosia', 'yahoo', 'yandex', 'brave');
