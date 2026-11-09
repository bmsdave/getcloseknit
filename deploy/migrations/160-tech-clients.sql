-- Clients the patterns missed: tool sweeps with no intent (qamcp, 98 of 158 live call notes on 2026-11-05) and
-- verifiers. Older rows take the current usage.TECH_CLIENT (a test keeps them equal), live rows only: a row marked
-- team stays team. Rows are marked, never deleted; a second run changes nothing. mcp_call_daily and usage_daily have no
-- client: after this, run `python -m area_api.rollups backfill --force` so the days the raw rows still hold count again.
UPDATE product_event SET props = props || '{"traffic": "tech"}'
WHERE channel IN ('mcp', 'api') AND coalesce(props->>'traffic', 'live') = 'live'
  AND props->>'client' ~* 'probe|bot|scan|crawl|spider|collector|sentinel|inspector|monitor|check|test|smoke|health|curl|wget|python|httpx|postman|insomnia|glama|smithery|lobehub|directory|registry|audit|validat|uptime|verif|^qa';

UPDATE mcp_call_note SET traffic = 'tech'
WHERE traffic = 'live'
  AND client ~* 'probe|bot|scan|crawl|spider|collector|sentinel|inspector|monitor|check|test|smoke|health|curl|wget|python|httpx|postman|insomnia|glama|smithery|lobehub|directory|registry|audit|validat|uptime|verif|^qa';

UPDATE mcp_feedback SET traffic = 'tech'
WHERE traffic = 'live'
  AND client ~* 'probe|bot|scan|crawl|spider|collector|sentinel|inspector|monitor|check|test|smoke|health|curl|wget|python|httpx|postman|insomnia|glama|smithery|lobehub|directory|registry|audit|validat|uptime|verif|^qa';
