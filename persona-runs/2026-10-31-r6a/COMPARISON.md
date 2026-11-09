# Persona runs 2026-10-31 r6a: Close Knit + web против web-only (точность)

8 персон, те же реплики пользователя, что в раундах 2–5 (`turns.json`), те же WebSearch/WebFetch в обеих руках. У одной руки ещё прод-MCP Close Knit на 39373ce0 (PR #527–#533): живой TfL для must, пешие минуты и закрытые места в `get_places`, свежие релизы (ONS PIPR 2026-09, UK HPI 2026-08), официальные цифры советов, crime по типам, green-share, yield, verify links. Слепой судья на каждую персону оценил оба чата и проверил утверждения в вебе. Транскрипты лежат рядом: `<persona>-ck.md` и `<persona>-web.md`. Раунд 5: `../2026-10-31-r5/COMPARISON.md`.

Приёмка на момент прогона: 93 PASS, 3 FAIL. Падают `P1-13-overview-size` (20,789 B при бюджете 20,000), `B3-house-intent` (нет Highams Park, Woodford, Chingford, Wanstead, South Woodford в топ-20) и `L-live-soft` (Bexley 023E в топ-5 с 60 мин при лимите 40).

## 1. Итог

- **Средняя оценка судьи: CK+web 7.5 (r5 7.375, +0.125), web-only 7.25 (r5 7.375, −0.125).** Отрыв +0.25 (в r5 было 0.0). Побед: CK 5, web 3, ничьих нет (в r5 3:4:1). CK выиграл relocator, landlord, swim, downsizer и listing-check; web выиграл article, family и tech-dev.
- **mustsMet.** CK: all 6, some-fail 2 (tech-dev, downsizer). Web: all 6, unclear 2 (family, downsizer). **beyondNamed:** CK 22 (2+2+2+2+10+2+2+0), web 14 (2+2+1+2+5+0+2+0). **rightArea:** CK yes 4 / partly 4 (article, family, tech-dev, downsizer); web yes 8. **optionsConsidered:** CK 13.5 в среднем (108), web 8.25 (66). **searchBreadth:** CK whole 8/8, web whole 2/8 (family, listing), partial 6. **betterMissed:** у CK 6 районов в 4 персонах (Leyton/Leytonstone и Forest Gate у article, Highams Park и Forest Gate north у family, Bloomsbury у tech-dev, East Grinstead у downsizer); у web 1 (Plashet East у swim).
- **Живой TfL включён для must.** `find_areas` проверяет must по TfL Journey Planner, но только у лучших ~24–30 кандидатов по мягкому скору: relocator London-wide потерял Lewisham, tech-dev London-wide нашёл 1 район против 6 только по Islington, family «не нашёл» Waltham Forest. Вне Лондона National Rail нет: у downsizer must на поезд выбросил 3,803 района. Все проверенные судьёй минуты TfL у CK подтвердились.
- **Проверенные утверждения.** CK+web: 48 подтверждено, 3 неверно, 25 не проверить, всего 76, то есть **63 / 4 / 33 %** (r5 60 / 9 / 31). Web-only: 68 / 6 / 13 из 87, то есть **78 / 7 / 15 %** (r5 84 / 4 / 12). **Уверенно неверных: CK 4 (r5 8), web 8 (r5 3).** У CK 2–3 из 4 идут от данных инструмента.
- **Цели `docs/mcp-first.md`:**

  | цель | выполнена? | факт |
  |---|---|---|
  | ноль уверенно неверных у CK | нет | 4 (family 1, tech-dev 1, listing 2) |
  | ноль уверенно неверных из данных инструмента | нет | 2–3: `find_areas` (family: WF «не прошёл TfL»), `get` schools от центра LSOA (listing: Greenleaf «borderline»), вероятно `get` recent-sales (адрес Blenheim Grove) |
  | wrong ≤ 3 % | нет | 3.9 % |
  | unverifiable < 25 % | нет | 32.9 % |
  | ноль нарушений must по TfL в 08:30 | почти | в финалах 0; в первом шортлисте relocator 2 района на 37 и 36 мин при 35. Другие must нарушены у 2 персон: tech-dev PureGym 13–15 мин при 12, downsizer Faversham с flood 7.3 % |
  | CK ≥ 7.5 | да | 7.5, ровно на пороге |
  | отрыв ≥ +0.5 | нет | +0.25 |
  | ноль таймаутов | да | 0 таймаутов и 0 × 429 в `calls[]` руки CK |
  | одна typical-цена на район | да | судьи двух цен на один район не нашли |
  | must-pass первого шортлиста ≥ 90 % | нет | судья не считал; провалы у relocator (2 из 10 выше 35 мин), tech-dev (4 из 9 с PureGym > 12 мин), downsizer (Pagham без станции) |
  | ≥ 2 новых района со всеми must на поисковую персону | почти | 6 из 7: у downsizer второй новый район Faversham с flood |
  | меньше вызовов, чем в прошлом раунде | нет | MCP-вызовов 376 против ≈ 358: меньше у article (25 против 48), swim (41 против 97), listing (13 против 21); больше у landlord (74 против 55), tech-dev (86 против 30), downsizer (70 против 42) |
  | p95 в пределах лимита (`DA-*`) | частично | data API (`get`, `query`, `describe_data`) ≤ 7.0 с; `find_areas` с `boroughs` 16–33 с (family 32.9, 27.3, 24.1; tech-dev 23.6, 20.9; relocator 19.5) |

- **Почему CK вырос.** 429 и таймауты ушли, свежие ONS и HPI решили landlord (у web рост рент на данных января 2026 стал уверенной ошибкой), полный охват дал swim некатолическую top-100 школу, которую web пропустил. **Почему не больше.** Живой TfL смотрит только лучших ~30 кандидатов, поэтому 3 проигрыша из 3 связаны с охватом или трактовкой must: Highams Park отброшен ложно, 15-минутное правило ассистента вместо 12, Stockwell West с высоким насилием вместо Leyton.

## 2. Таблица персон

| persona | судья CK+web (r5→r6) | судья web-only (r5→r6) | winner | wrong claims CK / web (уверенно неверных) | почему (одна строка) |
|---|---|---|---|---|---|
| relocator (Priya, аренда, Canary Wharf) | 7→8 | 8→7 | close-knit+web | 0 (0) / 0 (0) | CK искал по всему Лондону, сам вернул выпавший Lewisham, оба финалиста по TfL в пределах 35 мин с запасным маршрутом. Web выбрал Bermondsey с crime и robbery выше Лондона, зато поймал депозит выше лимита. |
| article-reader (FTB £450k, статья) | 8→7 | 7→8 | web-only | 0 (0) / 1 (1) | Web: Leyton и Forest Gate, похожие на Walthamstow, 2-bed в бюджете, всё сверено с Rightmove. CK: верный HPI (Tower Hamlets −13.3 %), но Stockwell West с crime 183/1k и пропуск Leyton/Forest Gate. |
| landlord (Martin, BTL) | 8→8 | 8→7 | close-knit+web | 0 (0) / 1 (2) | CK: yield по всем советам SE на одной базе, ренты ONS за сентябрь 2026, Article 4 Dartford подтверждён planning.data. Web строит re-rank на росте рент за январь 2026, который к октябрю остыл до 3.5 %. |
| family-mover (Aisha & Dan, дом ≤ £750k) | 7→7 | 8→8 | web-only | 1 (1) / 0 (0) | CK ложно исключил Highams Park и Waltham Forest (TfL 35–36 мин, £670k), второй финалист Upton Park с Green 19 после «greener». Web поставил Highams Park первым и поймал 56–60 мин из западного Woodford Green. |
| tech-dev (Marco, аренда, KX) | 7→7 | 8→8 | web-only | 0 (1) / 0 (0) | Все TfL-минуты CK сошлись, `get_places` поймал ошибки прямой. Но правило «15 мин пешком» провалило must 12 мин у 4 районов, финалисты на 24–25 мин, Bloomsbury пропущен. У web запас 14–19 мин. |
| tech-family-swim (бассейн 50 m, дом ≤ £1m) | 7→8 | 6→7 | close-knit+web | 0 (0) / 2 (3) | CK нашёл Plashet East с некатолической Shaftesbury (top-100, 75 offers на 90 мест, совпало с PDF Newham). Web неверно прочёл лист Redbridge: OLOL «всем on-time», а места ушли только по приходу. |
| downsizer (Linda, побережье/market town) | 7→7 | 8→6 | close-knit+web | 0 (0) / 1 (1) | CK искал по региону с цифрами (crime, flood bands, поезда по Trainline), нашёл бунгало в бюджете, Littlehaven сильный. Минус: Faversham с flood и 2 ч до Croydon. Web: узкий список, flood только словами, неверные comparables. |
| listing-check (Sam, два листинга) | 8→8 | 6→7 | close-knit+web | 2 (2) / 1 (1) | CK ответил на всё: шум, surface water 11 из 14 (EA map подтверждает), HPI по типу, watch. Web точнее в £/sq ft по сделке и дистанции до школы, но не дал шум и surface water. |
| **Среднее / итого** | **7.375→7.5** | **7.375→7.25** | **CK 5 : 3 web** | **3 (4) / 6 (8)** | |

### Вызовы по персонам (из `calls[]`)

Строки `calls[]` по-прежнему сгруппированы («x6»), поэтому число MCP-вызовов взято из аудита (`mcpCalls`). Ошибки — строки с `ok:false`.

| persona | CK: MCP строк / вызовов | CK: web строк | CK: ошибок (MCP / web) | web-only: строк / ошибок / ≈ вызовов |
|---|---|---|---|---|
| relocator | 18 / 33 | 3 | 1 / 0 (`find_areas` id) | 22 / 3 / ≈ 55 |
| article | 19 / 25 | 6 | 1 / 0 (`find_areas` metric) | 16 / 3 / ≈ 50 |
| landlord | 12 / 74 | 3 | 5 / 1 (sort list, coverage London, `get` lad select, `find_areas` id, ≈ 18 `search_places` no-match; dartford.gov.uk 404) | 38 / 6 / ≈ 55 |
| family | 17 / 34 | 6 | 2 / 1 (9 боро и ключи, `max_changes`; Redbridge PDF 404) | 17 / 6 / ≈ 45 |
| tech-dev | 16 / 86 (38 `get_places`) | 3 (≈ 13 вызовов) | 3 / 0 (id, 4 боро, `get` market на lad) | 24 / 5 / ≈ 100 (≈ 30 точек Defra WMS) |
| swim | 26 / 41 | 14 | 4 / 0 (id, `sports_club`, school not-found, `must_haves` list) | 50 / 5 / ≈ 55 |
| downsizer | 13 / 70 (23 `search_places`, 18 `get_places`) | 5 (≈ 26) | 3 / 2 (параметры, 7 боро, 4 × census-age; бюджет WebSearch, flood map) | 18 / 4 / ≈ 45 |
| listing-check | 14 / 13 | 5 | 0 / 1 (PDF совета бинарный) | 42 / 10 / ≈ 55 |

Итого рука CK: 376 MCP-вызовов, 19 строк с ошибкой MCP, из них 13 — ошибки схемы, вызванные ассистентом (`factor`, лимит 3 боро, `max_changes`, `must_haves`). 429 и таймаутов нет. В web-only ошибки — 403/404/429 сайтов, бинарные PDF и robot-check GOV.UK.

### Новые инструменты в руке CK

| persona | `describe_data` | `query` | `get` | `get_places` | помогли? |
|---|---|---|---|---|---|
| relocator | 2 (custom, lsoa) | 1 (`custom:indie-cafes`) | 2 (rents по 6 боро; compare 2 районов) | 2 (кафе ×4, кафе/паб/ресторан ×2) | да, кроме `query`: тот повторил share из `find_areas` без числа кафе |
| article | 1 (flat price) | 1 (MSOA typical-price-flat ≤ £450k по 3 боро) | 5 (summary, market-by-type, hpi, deep-dive) | — | да: число районов в бюджете по боро и HPI, подтверждённый gov.uk; compact резал byType, нужен был full |
| landlord | ≈ 9 | ≈ 14 (yield по SE, ренты, flood) | ≈ 8 (rents, home, market 32 MSOA) | — | да, это ядро победы (таблица yield по всем советам SE). Минусы: `query` молча роняет поля после 4–5, `describe_data` игнорирует page |
| family | 1 (+ `list_metrics` на то же) | — | 4 (deep dive) | 3 (парки) | да для deep dive; hpi-change слои по LSOA не тронуты, парк «St. James Park, Newcastle» |
| tech-dev | 3 (broadband, custom, noise) | — | ≈ 20 (rents, home, noise, safety, pipeline) | 38 (PureGym, Waitrose, M&S) | да: уличные минуты до PureGym выкинули Hoxton и Angel; premises без gigabit |
| swim | 3 | — | 6 (market-by-type, safety, schools, flood, pipeline) | 2 (1 ошибка) | частично: multi-id обрезал byType до первого типа (нет цены 3-bed), `sports_club` unknown-field, бассейны без имён |
| downsizer | 5 | 2 (census-age, ошибки) | ≈ 6 (safety, flood, market, hpi; 4 ошибки census) | 18 (GP, аптека, библиотека, community) | да для GP и flood; возраст 65+ так и не получен |
| listing-check | 1 (noise) | — | 7 (pc summary, homes, LSOA sections, schools, planning) | — | да: recent-sales, шум, crime, schools, pipeline; `pc homes` дал 3 из 31 |

## 3. Что Close Knit даёт сверх интернета

- **Полный охват.** CK искал по всему scope в 8 персонах из 8 (web в 2), рассматривал 13.5 варианта против 8.25. Это дало три победы: swim (Plashet East с некатолической top-100 Shaftesbury, web этот район пропустил, судья вписал его в betterMissed web), landlord (yield по всем советам South East на одной базе ONS PIPR + LR), relocator (New Cross South с crime 31/1k и TfL 33–35 мин).
- **Свежие официальные релизы.** ONS PIPR 2026-09 (relocator, landlord, tech-dev: все проверенные ренты сошлись), UK HPI 2026-08 (article: Tower Hamlets −13.3 %, Lambeth −6.5 %, подтверждено gov.uk; listing: HPI по типу дома). Web у landlord опирался на ренты января 2026, и судья записал это в уверенные ошибки.
- **Живой TfL в ответах.** Все минуты `get_commute`, которые судья проверил, совпали: relocator (New Cross 33–35, Greenwich 24–25), family (Woodford Green 40–42, Upton Park 34–36), tech-dev (Euston 24/24/24, Brownswood 25/25/24 и сценарии без метро).
- **Количественные риски по району.** Flood по источнику (listing: surface water высокий у 11 из 14 домов SE15 4QY, EA map подтверждает; downsizer: Faversham 7.3 % домов в medium/high), шум по источнику, crime по типам, leasehold share (landlord 24 %), Article 4 с ref (Dartford 25/00017/ART4, подтверждено), pipeline. Web в listing и downsizer этого не получил (robot-check, платные сайты).
- **Проверка на ошибки самого инструмента.** tech-dev через `get_places` по улицам поймал, что `find_areas` по прямой пропустил Hoxton (22 мин против 8–18) и Angel (16 мин).
- **Действия.** `build_watch_spec` готов у 4 персон (relocator, family, swim, listing), `assess_listing` дал premium к медиане с flood-флагом (relocator Crosslet Vale +16 %, family 3 листинга +22–29 %). Web-only во всех 8 персонах может только дать инструкцию для алертов портала.

## 4. Где интернет лучше или CK уверенно ошибается (с проверкой судьи)

| persona | что | проверка судьи | откуда |
|---|---|---|---|
| family | «Waltham Forest had none that passed TfL's 08:30 check»; Highams Park и Chingford «didn't come through» | wrong: TfL из E4 9LA 35–36 мин без пересадок, Rightmove terraced £670,399 | `find_areas`: TfL только у 24 лучших, house intent (`B3-house-intent` FAIL), плюс пробел школ (Churchfields «62.2-minute walk gap») |
| tech-dev | 4 района в шортлисте «every hard constraint met» при PureGym 13–15 мин | confidentWrong: must персоны 12 мин | ассистент: своё правило «walking distance = 15 мин» |
| tech-dev | финалисты Euston и Brownswood на 24–25 мин при лимите 25; Old Street и Canonbury выброшены | confirmed по минутам, но пин KX ушёл на 9–11 Euston Road (+5–9 мин пешком) | `get_commute` / TfL snap пина |
| tech-dev | пропущен Bloomsbury (WC1N): 16–17 мин, PureGym Holborn 8 мин, 100 % gigabit, Waitrose | betterMissed | охват: TfL только у лучших ~30 London-wide |
| listing | Greenleaf «borderline» | wrong: от postcode E17 4PP 0.308 mi при cut-off 0.413 | `get` schools: расстояния от центра LSOA, а не от postcode |
| listing | «Flat 8, 1a Blenheim Grove» £342,500 | wrong: это Flat 8 Alys Court, 35 Blenheim Grove (цена и дата верны) | вероятно `get` recent-sales |
| article | финалист Stockwell West: crime 183/1k, violence 61 против 31 | не ошибка, но слабый выбор; Leyton/Leytonstone и Forest Gate (2-bed в бюджете, Central/Elizabeth line) пропущены | `find_areas` с must ≤ 35 мин и food-variety, без веса crime |
| downsizer | Faversham West в топ-2: flood 7.3 %, 2 ч с пересадкой до Croydon; Pagham без станции | some-fail; East Grinstead пропущен | ассистент сделал «doesn't flood» мягким range; `get_commute` вне Лондона только по прямой |
| relocator | не заметил депозит £2,192 выше 5-недельного лимита (£2,135) | web поймал | ассистент |
| tech-dev, family | web измерил всё от конкретных точек и postcode | confirmed: запас 14–19 мин у tech-dev, 56–60 мин из западного Woodford у family | — |

Доля unverifiable у CK 32.9 % против 14.9 %: почти все не проверяемые цифры — агрегаты по LSOA/MSOA (crime per 1,000, доли шума и flood, медианы £/m²). Судья не может сверить их без `verifyUrl` на первоисточник.

У web уверенных ошибок стало 8 (r5 3): неверно прочитан лист Redbridge по OLOL и South Woodford «без top-100» (swim), ранг claim rate и рост рент за январь (landlord), Catford 11–14 мин (article), устаревшие comparables Elizabeth Place (downsizer), St Mary's CE «по церковным критериям» (listing).

## 5. Находки раунда 5: исправлено / осталось / хуже

| # | Находка r5 | Статус | Доказательство r6 |
|---|---|---|---|
| 429 (blocker) | rate limit | **Исправлено** | 0 × 429 в `calls[]` CK у всех 8; landlord ≈ 14 `query` и 74 вызова без отказов |
| Таймауты | `query` LAD 8000 мс | **Исправлено** | `query` LAD 0.3–1.4 с; самый долгий `get` 7.0 с |
| B1 Sidcup/Welling | must по модели | **Исправлено для must, осталось для soft** | relocator: районов за лимитом нет; `L-live-soft` FAIL (Bexley 023E на 60 мин в топ-5) |
| `L-live-musts` | живой TfL | **Частично** | TfL проверяет must, но только у лучших 24–30: relocator без Lewisham (Blackheath West 63.9 выше выбранного Mudchute 51.4), tech-dev 1 район London-wide против 6 по Islington, family без WF → уверенная ошибка |
| M2 | две цифры на один вопрос | **Осталось** | article: `find_areas` 14/21 мин, `get_commute` 22/25; tech-dev: Finsbury Park West 25 против TfL 26 |
| Пины назначения | +7–10 мин пешком | **Осталось** | tech-dev: KX → 9–11 Euston Road, +5–9 мин на каждом маршруте |
| Crystal Palace (blocker r4/r5) | закрытый бассейн | **Частично** | ассистент нашёл закрытие в вебе и строил поиск по LAC; `search_places` по-прежнему без флага (poolLengthM null, facilitiesVerified false) |
| M11 места | `get_places` уверенные ошибки | **Лучше** | Fitzrovia East и Hardwick не повторились, 0 уверенных ошибок из `get_places`; новые мелочи: «St. James Park, Newcastle» у IG8, «PureGym London Borough» в EC4Y |
| Пешие минуты | по прямой в `find_areas` | **Осталось** | tech-dev: Hoxton 8–18 по прямой (mustStatus unknown) против 22 по улицам; Angel 4–14 против 16 |
| Article 4 | из planning.data | **Исправлено** | landlord: Dartford 25/00017/ART4 подтверждён planning.data |
| Ofsted без даты (`m16`) | | **Исправлено** | ошибок по Ofsted нет; swim: report card Nov 2025 |
| `pc homes` | 3 из 31 | **Осталось** | listing: 3 из 31 и 3 из 15, без paging-подсказки |
| Admissions | `admissionEvidence` unavailable | **Осталось** | family, listing, swim: cut-offs только из PDF советов |
| m5 имена полей | `factor` | **Осталось** | ошибка схемы у 7 из 8 персон (`id`, `metric`, `max_changes`, `must_haves` list); схема в helper обрезана на 1,500 символов |
| Лимит 3 боро | | **Осталось** | family, tech-dev, downsizer: 2–3 захода, ранги не сравнимы |
| M6 `indie-cafes` | share без числа | **Осталось** | relocator: share 1.0 без counts, `get_places` для подсчёта |
| `assess_listing` | полный postcode | **Осталось, хуже вне Лондона** | landlord ≈ 18 `search_places` без postcode; downsizer 1 листинг из ≈ 15; article 2 из 6 |
| `londonChange` вне Лондона | | **Осталось** | landlord, downsizer |
| Lnight | | **Осталось** | listing |
| Census 65+ | | **Осталось** | downsizer: 4 неудачных вызова, данные из веба по district |
| `sports_club` | | **Осталось** | swim: `get_places` unknown-field, имя ближайшего клуба не получить |
| Квартили ренты | | **Осталось** | tech-dev считал медиану по 24 листингам Rightmove |
| `get` multi-id обрезка | | **Хуже** | swim: byType урезан до первого типа (D, 0 продаж) → нет цены 3-bed; landlord: rents и eras по 3 строки; новое — `query` молча роняет поля после 4–5 |
| Размер overview | `P1-13` | **Хуже** | 20,789 B (r5 19,599) |
| B3 house intent | | **Осталось, стало ошибкой** | `B3-house-intent` FAIL → уверенная ошибка family |
| National Rail | | **Осталось** | downsizer: все `get_commute` по прямой, must отбросил 3,803 района |

## 6. Баги инструментов (blocker → minor)

### Blocker

| tool | input | проблема | персоны |
|---|---|---|---|
| `find_areas` | house £750k 3 bed, Liverpool Street transit ≤ 40 must, park, top-20 primary, London-wide и WF+Redbridge+Enfield | TfL проверяет только лучших ~24 по мягкому скору; Highams Park (35–36 мин, £670k) не попал → «WF had none that passed» → уверенная ошибка | family |
| `find_areas` | rent 1 bed, KX transit 25 must, PureGym walk 15 must, gigabit ≥ 90 must, regions [london] | 1 район London-wide против 6 по Islington; результат зависит от scope; Bloomsbury пропущен | tech-dev |
| `find_areas` | rent £2,300, 1 bed, Canary Wharf transit ≤ 40 must, regions [london] vs boroughs [E09000023, E09000012] | Lewisham нет ни в levels, ни в топе London-wide; по Lewisham 6 районов, Blackheath West 63.9 выше Mudchute 51.4 | relocator |

### Major

| tool | input | проблема | персоны |
|---|---|---|---|
| `find_areas` | places category gym brand PureGym max_minutes 15 must | must по прямой (mustStatus unknown): Hoxton 8–18 против 22 по улицам, Angel 4–14 против 16 | tech-dev |
| `find_areas` / `get_commute` | car to London Aquatics Centre max_minutes 25 | Ровно 24.8/25 мин для районов в 10.1–10.8 км (East Ham South, South Woodford, Barkingside West, Ley Street, Stamford Hill): похоже на cap на лимите | swim |
| `find_areas` | places any_of [LAC, Crystal Palace NSC], car 25 must | south London боро 0 fits; минуты к Crystal Palace по прямой (mustStatus unknown), к LAC по маршруту; `defs.src` «walk model» для car | swim |
| `get_commute` / `find_areas` | South East LSOAs → London termini, East Croydon | National Rail нет в timetable: всё по прямой; must выбросил 3,803 района | downsizer |
| `get` | 7 lsoa ids, sections market-by-type, detail full | byType урезан до первого типа (часто D с 0 продаж); single-id отдаёт все типы | swim |
| `query` | 8–10 fields, level lad/msoa | Все поля, кроме sort, молча выброшены (только caveat) | landlord |
| `search_places` | «Thirza Road Dartford», «2 Coventry Road, Reading» | street + town → no-match; street одна → LSOA с пустыми postcodes; для `assess_listing` postcode из веба | landlord, downsizer, relocator |
| `get` (schools) | uk:lsoa:E01004460 sections schools | Расстояния от центра LSOA, а не от postcode → Greenleaf «borderline» (уверенная ошибка); `admissionEvidence` unavailable у всех школ | listing, family, swim |
| `get` | pc:SE15 4QY / pc:E17 4PP sections homes | 3 из 31 (3 из 15) домов без paging | listing |
| `get` / `query` | census-age-65-plus для 2 LSOA | `query` советует `get`, а `get` people без возраста; select → unknown-field | downsizer |
| `find_areas` | Woodford Green IG8, top_school 20 | «nearest found is a 62.2-minute walk: gap», а `get` schools даёт Churchfields Junior P96 в 1,309 м | family |
| harness helper | shared scratchpad `ck.sh` | Перезаписан параллельной сессией: 3 вызова swim ушли как `ck-persona-downsizer-r6a`, 5 вызовов tech-dev как `tech-family-swim-r6a` | swim, tech-dev |

### Minor

| tool | input | проблема | персоны |
|---|---|---|---|
| `find_areas` | priorities [{id}] / [{metric}], places max_changes 0, boroughs > 3 | Ошибки схемы; `id` не алиас `factor`; нет «без пересадок»; схема в helper обрезана на 1,500 символов | 7 из 8 |
| `find_areas` | custom food-variety | unit «pctl», а значения 2.0–10.0 читаются как counts | relocator |
| `find_areas` | Leytonstone East E11 | crime 580.59 на 1,000 без caveat | family |
| `query` / custom | saved custom:indie-cafes, 10 ids | Только share, без числа мест | relocator |
| `query` | lad london gross-yield | coverage error без расчёта из тех же входов | landlord |
| `query` | lad london pipeline-homes-per-1000 | Greenwich 1069, Newham 676 на 1,000 домов: неправдоподобно | landlord |
| `query` | msoa Dartford typical-price-flat | 8 из 13 MSOA с одинаковой 243149, без basis | landlord |
| `query` | page_size 64 | Страница урезана до 50 | landlord |
| `describe_data` | query «rent», page 2 | Возвращает page 1 | landlord |
| `describe_data` | query noise | «not aircraft noise», а `find_areas` defs «road, rail or aircraft», `get` noise отдаёт air55Share | tech-dev |
| `get` | ids [uk:lsoa:…, uk:lad:E09000007] sections market | market на lad → ошибка всего вызова | tech-dev, landlord |
| `get` | ids [school:145627, school:131926] | Один not-found id валит весь вызов; URN 131926 из `nearestTopSchool` не резолвится | swim |
| `get` | compact sections hpi, schools, home, market-by-type | hpi.types 3 из 5 (нет flat), schools 3, broadband без premises; нужен detail full | article, family, tech-dev |
| `get` | rents / build-age без dotted path | Списки по 3 строки | landlord |
| `get` (safety) | uk:lsoa:E01003128 | trend.changePercent 12.5 при trend.stable true | article |
| `get` (safety) | uk:lsoa:E01004460 | regionRate 124.1 выше 109.2 района при regionPercentile 79, без пояснения | listing |
| `get` (hpi) | detail full | Ряд обрезан на 1999-10 | article |
| `get` (flood) | Faversham West select flood | Нет medium/high для surface water | downsizer |
| `get` (compare) | 2 LSOA, standouts | Общие defs называют специфику одного района (Lewisham DLR, Sue Godfrey Nature Park) | relocator |
| `get` | uk:lad select market / flood | unsupported на LAD при подсказках в index; ownership flag-off | landlord |
| `get_places` | near Woodford Green, park | «St. James Park, Newcastle» в 1.2 км от IG8 | family |
| `get_places` | near uk:lsoa:E01002706 brand PureGym | «PureGym London Borough» в EC4Y (только Overture) | tech-dev |
| `get_places` | category sports_club | unknown-field, хотя `find_areas` его принимает | swim |
| `search_places` | «Waterloo» | Waterloo, Merseyside | downsizer |
| `search_places` | Crystal Palace NSC, LAC | Нет poolLengthM, facilitiesVerified false, нет флага закрытия | swim |
| `search_places` | «Empire Heights New Cross Road», «Ellison Court, Faversham» | no-match | relocator, downsizer |
| `assess_listing` | RG1, DA1, RH12 | `hpi.londonChange`, `londonPercentile` = цифры South East | landlord, downsizer |
| `build_watch_spec` | must_haves list | Принимает только string | swim |
| `get_listing_search_links` / OpenRent | SE14, NW1 ≤ £2,800 | OpenRent игнорирует фильтр цены | tech-dev |

## Глубина использования Close Knit

Из аудита каждого прогона (`depth` — доля нужных возможностей, использованных хорошо).

| persona | depth | MCP-вызовов | winner |
|---|---|---|---|
| relocator | 82 | 33 | CK |
| article | 78 | 25 | web |
| landlord | 70 | 74 | CK |
| family | 80 | 34 | web |
| tech-dev | 80 | 86 | web |
| swim | 67 | 41 | CK |
| downsizer | 72 | 70 | CK |
| listing-check | 82 | 13 | CK |
| **среднее** | **76.4** | **47** | |

Глубина с победой не связана: три проигрыша при depth 78–80, две победы при 67–72. Проигрывают из-за охвата `find_areas` и трактовки must, а не из-за неиспользованных инструментов.

**Частые пропуски (missed major) и как они помогли бы:**
- **Жёсткость пожелания.** Downsizer задал «doesn't flood» мягким range ≤ 5 %; с must Faversham West (7.3 %) не стал бы финалистом. Relocator не включил violence/robbery в ранжирование, хотя «nervous walking home at night»: New Cross violence 15.7 против Greenwich 7.6 всплыло только в 4-м ходу.
- **Локальная детальность, которая есть, но не взята.** Family: hpi-change-5y/10y по LSOA вместо HPI боро. Downsizer: `get(theme:'census', query:'age')` вместо 4 ошибок. Listing: `get(uprn:…, select nearby-sales)` дал бы £/sq ft по сделке с EPC; `query(kind: school, near: pc:E17 4PP)` дал бы расстояния от postcode и снял бы ошибку про Greenleaf.
- **Re-rank только внутри прошлого топа.** Landlord пересчитал like-for-like только для 10 советов из all-homes топа, а не одним `query` по всем 64 советам SE и Лондону.
- **Неполная проверка листингов.** `assess_listing` у article на 2 из 6 (bedrooms-ballpark не использован), у downsizer 1 из ≈ 15, у family 6 из 8.
- **Подсказка после ошибки не использована.** Swim: `get_places sports_club` → didYouMean `sports` не повторён, клубы взяты из веба по боро. Relocator: нет критерия плотности high street, поэтому Plaistow North с «thinner high street» стал #2.

**Расточительные паттерны:**
- Ошибки схемы у 7 из 8 персон (`id`/`metric` вместо `factor`, 4–9 боро при лимите 3, `max_changes`, `must_haves` list), каждый раз лишний вызов.
- compact → повтор с detail full на те же id: article (2 раза), family, tech-dev, swim.
- Один вызов на категорию и район: `get_places` 38 у tech-dev, 18 у downsizer, 10 у relocator.
- Охота за postcode через `search_places` по улицам: ≈ 18–19 у landlord, по 6 у relocator, family, swim, downsizer, tech-dev; большая часть no-match.
- Лишняя разведка: ≈ 9 `describe_data` у landlord (page 2 = page 1), `list_metrics` и `describe_data` на одно и то же у family.
- Дубли: 9 сырых TfL WebFetch у tech-dev поверх `get_commute`; `query indie-cafes` у relocator повторил `find_areas`.

**Что ассистент предложил сам:** во всех 8 — `send_feedback` один раз в конце и briefUrl после шортлиста; watch-spec построен у 4 (relocator, family, swim, listing), предложен у остальных, scheduled task нигде не создан без «да». Сверх запроса: crime как фон (relocator, article, tech-dev, downsizer), шум (relocator, family, swim), вечерний просмотр с прогулкой от станции (relocator), LISA cap £450k и вопросы агенту про lease/EWS1 (article), HS2 и pipeline у Euston (tech-dev), sibling-правило одной мили (family), standout Plaistow North (swim), stamp duty (article, landlord, swim, listing), 2-bed при £2,500 (relocator).

**Какие вопросы задал:** настоящих вопросов мало, в основном заявленные допущения с просьбой поправить. Спросил: «far out / dodgy» — правильно ли понял (relocator), «Do any of these appeal, or look wrong?» (family, article), площадь и freehold дома (listing), «да» на watch и feedback (все). Допущения, которые повлияли на исход: «walking distance = 15 мин» (tech-dev, проигрыш), «doesn't flood = ≤ 5 % soft» (downsizer, some-fail), «central = Oxford Circus или Bank, smaller = 1-bed» (article). Landlord не задал ни одного уточняющего вопроса про спальни, тип дома и коммьют.

## 7. Следующий раунд

1. **TfL для всего пула, а не топ-30.** `find_areas` проверяет must на всех кандидатах, прошедших дешёвый фильтр (или батчами, пока не наберётся top_n прошедших), и сообщает, сколько не проверено. Приёмка: `B3-house-intent` (Highams Park и Woodford в топ-20 при Liverpool Street ≤ 40), relocator London-wide содержит Lewisham, tech-dev London-wide ≥ 6 районов с Bloomsbury, `L-live-soft` (нет района ≥ 1.5× лимита в топ-5).
2. **Пешие must по улицам.** Brand/category must в `find_areas` считать маршрутом, как в `get_places`; mustStatus unknown не проходит must. Приёмка: Hoxton N&W не проходит PureGym ≤ 15, Angel не проходит ≤ 15. Пины назначения на вход станции (KX без 9–11 Euston Road). Снять cap 24.8/25 у car.
3. **Факты, давшие уверенные ошибки.** `get` schools: расстояние от pc, если вход — postcode (Greenleaf 0.308 mi от E17 4PP); `admissionEvidence` из PDF советов (Redbridge 2026, Newham 2025, WF 2024). Адрес в recent-sales по PAON/SAON LR (Alys Court, 35 Blenheim Grove). `pc homes` со всеми домами или paging. Флаг закрытия Crystal Palace NSC.
4. **Охват вне Лондона.** National Rail в timetable (или Trainline/NRE-оценка с меткой): Littlehaven → East Croydon 31–46, Faversham 1 ч 35 с пересадкой. Census age по LSOA через `get`. `search_places` отдаёт postcodes для улицы вне Лондона. `londonChange` → `regionChange`.
5. **Эргономика data API.** `factor` принимает `id`/`metric`, полная схема без обрезки 1,500 символов, `boroughs` до 10. `get` multi-id без урезания byType и списков; один not-found id не валит вызов. `query` либо принимает 10 полей, либо возвращает ошибку, а не молча роняет. `get_places` принимает несколько категорий за вызов и `sports_club`. `indie-cafes` с числом мест. Бюджет `P1-13` ≤ 20,000 B.
6. **Playbook skill.** Не подменять порог пользователя своим (walking distance → спросить или 10–12 мин); deal-breaker («doesn't flood», «safe at night») — must или range по типу crime; re-rank like-for-like — по всему scope; `assess_listing` на каждый листинг (bedrooms-ballpark без площади); после didYouMean повторить вызов; проверять депозит на 5-недельный лимит.
7. **Verifiability.** Цель unverifiable < 25 % при 32.9 %: у каждого агрегата LSOA/MSOA (crime, noise, flood, £/m²) `verifyUrl` на первоисточник (police.uk area, EA map, LR PPI query), и ассистент ставит ссылку рядом с цифрой.
8. **Протокол.** Реплики, слепого судью и KPI оставить. Изолировать scratchpad helper по персоне (`ck.sh` перезаписан между swim, tech-dev, downsizer). В `calls[]` строка на вызов. Судье добавить «must-pass первого шортлиста» и «источник ошибки: tool / ассистент». Цель r7: ноль уверенных ошибок из данных инструмента, wrong ≤ 3 %, CK ≥ 7.75, отрыв ≥ +0.5.
