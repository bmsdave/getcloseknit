# Ведём работу публично: первые 4 недели (черновик, 2026-10-27, обновлён 2026-10-30)

Главный источник — запись на `/changelog` (доска в работе). Из неё короткий пост в X, Bluesky и Mastodon со ссылкой. Пишет Claude, публикует владелец после «да». Meta-каналы не используем, работодателя не упоминаем.

Каждая запись: что выкатили (3–5 пунктов), «цифра недели» из наших данных с источником, что дальше. Цифру считаем по живому релизу в день записи, не выдумываем.

## Две истории

Рассказываем обе, каждой своя аудитория:
- **А. Карта.** «Бесплатная карта районов на официальных данных, у каждой цифры источник». Для тех, кто ищет сам: Reddit о жилье, OSM, TfL, r/dataisbeautiful, PyData.
- **Б. Спроси ассистента.** «Спроси Claude, ChatGPT или Gemini, где вам жить, и получи шортлист с источниками, а не догадки». Для тех, кто ищет с ассистентом: Show HN, r/ClaudeAI, r/mcp, каталоги MCP. С 2026-10-30 MCP — главный интерфейс ([mcp-first.md](../mcp-first.md)), так что Б идёт первой там, где аудитория пользуется ассистентами.

Пример для Б — настоящий диалог через MCP на проде (2026-10-30, релиз `rel-202610291438-planning-trends`, клиент `ck-storytelling`, помечен как наш трафик):
- Запрос: «2-bed до £600k, не больше 30 минут от двери до King's Cross, район поспокойнее».
- В пределах 30 минут от King's Cross (общественным транспортом, будни 08:00–09:00, расписания TfL) 618 районов (LSOA). В 228 из них грубая оценка двушки не выше £600k.
- Шортлист (оценка = медиана £/м² за 12 месяцев × 70 м²; это ориентир, не оценка конкретного дома):
  - Homerton South · E9 (Hackney): около £490k, 27 мин (26–30) через Mildmay и Victoria, преступность ниже, чем в 75% районов Лондона, 53 продажи за 12 месяцев.
  - Stockwell North · SW8 (Lambeth): около £475k, 30 мин, преступность ниже, чем в 64% районов.
  - Whitechapel · E1 (Tower Hamlets): около £503k, 29 мин, преступность ниже, чем в 79% районов.
- Lea Bridge · E10 стоит в выдаче первым, но его время до King's Cross — оценка (National Rail не смоделирован). В посты его не берём, пока время не проверено.
- Перед публикацией пересчитать на свежем релизе тем же запросом: числа меняются с каждым релизом.

## Неделя 1 (до 2 ноября) — «Close Knit is public»

Что выкатили:
- Сайт открыт всем: карта районов Лондона подробно, данные по районам всей Англии.
- MCP-сервер с живыми данными: Claude, ChatGPT, Gemini, Grok, Mistral, Perplexity, Cursor, VS Code.
- Плагин для Claude Code и расширение Gemini CLI в публичном репо.
- Страница /agents: как подключить 14 ассистентов.
- Исправлены аренды по числу спален; свежесть данных считается для каждого источника.

Цифра недели (кандидат): сколько районов (LSOA) в Англии теперь на карте — посчитать из релиза.
Дальше: changelog, первые отзывы, заявки в каталоги на ревью.

Пост А (EN):
> Close Knit is public. A free map to choose a neighbourhood in London (and across England) on official data — prices, rents, crime, schools, flood, noise, commute — every number with its source. No ads, no sign-in. It also works inside Claude, ChatGPT and Gemini. https://getcloseknit.com/changelog/…

Пост Б (EN), вторым постом в той же ветке:
> Or just ask your assistant. "2-bed under £600k, 30 min to King's Cross, somewhere calm" → 618 neighbourhoods are within 30 min door to door, 228 of them have 2-beds around that budget. Top pick: Homerton (E9), ~£490k ballpark, 27 min via Mildmay + Victoria. Sources for every number: https://getcloseknit.com/agents

## Неделя 2 — данные: зелёные улицы

Что выкатили: то, что смержено за неделю (заполнить по git log).
Цифра недели (кандидат): доля улиц Лондона в «зелёной полосе» 35 м по уличным деревьям, лучший и худший боро — посчитать.
Дальше: по отзывам.

Пост (EN):
> Which London boroughs have the greenest streets? We counted street trees within 35 m of every street. Top and bottom, with the source: …

## Неделя 3 — ассистенты: «где нам жить?» в Claude

Что выкатили: недельные изменения + статус каталогов (Claude, ChatGPT, MCP-списки).
Цифра недели (кандидат): сколько каталогов и ассистентов принимают Close Knit; сколько вызовов MCP за неделю (из первой стороны аналитики, без персональных данных).
Сюжет (история Б): диалог из раздела «Две истории» как запись экрана на 20–30 секунд в Claude: запрос → шортлист → «Open in Close Knit» на карте (так история Б приводит к истории А). Цифры пересчитать в день записи.

Пост (EN):
> Ask your AI assistant "where should we live?" and get an answer with sources, not vibes. "2-bed under £600k, 30 min to King's Cross": 228 neighbourhoods fit, and each pick shows its price evidence, crime rate and route. Close Knit's MCP server is free and needs no sign-in: …

## Неделя 4 — почему бесплатно

Что выкатили: недельные изменения.
Цифра недели (кандидат): аренда vs покупка — где медианная аренда 2-bed ниже всего относительно цены — посчитать.
Сюжет: страница «как мы зарабатываем»: бесплатно для людей навсегда, платят партнёры и инструменты для агентов, без рекламы на страницах районов.

Пост (EN):
> Close Knit is free for people, for good. Here's how we plan to pay for it — and what we'll never do (sell your data, rank areas by who lives there): …

## Что нужно от владельца

- Аккаунты @getcloseknit: X, Bluesky, Mastodon (например, mastodon.social или techhub.social), Reddit — на hello@getcloseknit.com.
- «Да» доске `/changelog`, затем код.
- Ответ комплаенса по Instagram/Threads (пока не используем).
