-- MCP directories, indexes and trust scores that connect every day and never call a tool: mcpbeat (786 connects in
-- 60 days), coda-agent-runtime, talaria-catalog, HANS and some 60 others, 1,491 of 1,602 live connects on 2026-11-08.
-- Older rows take the current usage.TECH_CLIENT (a test keeps them equal), live rows only: a row marked team stays
-- team. Rows are marked, never deleted; a second run changes nothing. mcp_call_daily and usage_daily have no client:
-- after this, run `python -m area_api.rollups backfill --force` so the days the raw rows still hold count again.
UPDATE product_event SET props = props || '{"traffic": "tech"}'
WHERE channel IN ('mcp', 'api') AND coalesce(props->>'traffic', 'live') = 'live'
  AND props->>'client' ~* 'probe|bot|scan|crawl|spider|collector|sentinel|inspector|monitor|check|test|smoke|health|curl|wget|python|httpx|postman|insomnia|glama|smithery|lobehub|directory|registry|audit|validat|uptime|verif|^qa|index|catalog|census|survey|harvest|observ|watch|trust|inventory|snapshot|reliab|score|grader|certif|classif|measure|ingest|listing|witness|almanac|sonda|sonar|harness|preflight|^mcpm(on|eter)$|research|mcpbeat|coda-agent|talaria|^hans$|sealkeeper|heldfast|legion|mcpwell|mcpcost|x402|didit-wallet|tacuri|agent2agent|golemreach|centinela|span-pipeline|sarnai|^agents-(feed|hub)$|^ibl\.ai$|lastseen|warden|capability|^mcplayer|calledfirst|m360m|zammo|patentmax';

UPDATE mcp_call_note SET traffic = 'tech'
WHERE traffic = 'live'
  AND client ~* 'probe|bot|scan|crawl|spider|collector|sentinel|inspector|monitor|check|test|smoke|health|curl|wget|python|httpx|postman|insomnia|glama|smithery|lobehub|directory|registry|audit|validat|uptime|verif|^qa|index|catalog|census|survey|harvest|observ|watch|trust|inventory|snapshot|reliab|score|grader|certif|classif|measure|ingest|listing|witness|almanac|sonda|sonar|harness|preflight|^mcpm(on|eter)$|research|mcpbeat|coda-agent|talaria|^hans$|sealkeeper|heldfast|legion|mcpwell|mcpcost|x402|didit-wallet|tacuri|agent2agent|golemreach|centinela|span-pipeline|sarnai|^agents-(feed|hub)$|^ibl\.ai$|lastseen|warden|capability|^mcplayer|calledfirst|m360m|zammo|patentmax';

UPDATE mcp_feedback SET traffic = 'tech'
WHERE traffic = 'live'
  AND client ~* 'probe|bot|scan|crawl|spider|collector|sentinel|inspector|monitor|check|test|smoke|health|curl|wget|python|httpx|postman|insomnia|glama|smithery|lobehub|directory|registry|audit|validat|uptime|verif|^qa|index|catalog|census|survey|harvest|observ|watch|trust|inventory|snapshot|reliab|score|grader|certif|classif|measure|ingest|listing|witness|almanac|sonda|sonar|harness|preflight|^mcpm(on|eter)$|research|mcpbeat|coda-agent|talaria|^hans$|sealkeeper|heldfast|legion|mcpwell|mcpcost|x402|didit-wallet|tacuri|agent2agent|golemreach|centinela|span-pipeline|sarnai|^agents-(feed|hub)$|^ibl\.ai$|lastseen|warden|capability|^mcplayer|calledfirst|m360m|zammo|patentmax';
