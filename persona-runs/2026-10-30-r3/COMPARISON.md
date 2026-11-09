# Persona runs 2026-10-30 r3: Close Knit + web против web-only

8 персон, те же реплики пользователя, что в раунде 2 (`turns.json`), те же WebSearch/WebFetch в обеих руках; у одной руки ещё прод-MCP Close Knit после 32ede335 (PR #496–#499). Слепой судья на каждую персону оценил оба чата и проверил утверждения в вебе. Транскрипты лежат рядом: `<persona>-ck.md` и `<persona>-web.md`. Раунд 2: `../2026-10-30-r2/COMPARISON.md`.

## 1. Итог

- **Средняя оценка судьи: CK+web 7.125 (r2 7.375, −0.25), web-only 7.625 (r2 7.375, +0.25).** Разница −0.5 в пользу web. Победы 3:5 (в r2 было 5:3 в пользу CK). CK выиграл relocator, downsizer, listing-check; web выиграл article, landlord, family, tech-dev, swim.
- **Проверенные утверждения.** CK+web: 48 подтверждено / 5 неверно / 28 не проверить из 81, то есть **59 / 6 / 35 %**, ровно как в r2; среди проверяемых верно 91%. Web-only: 70 / 3 / 12 из 85, то есть **82 / 4 / 14 %** (r2 82 / 5 / 13); среди проверяемых верно 96%. Уверенно неверных: **CK 6 (r2 9), web 5 (r2 4).** Из 6 ошибок CK только 2 идут от данных инструмента, остальные 4 — ошибки самого ассистента, из них 3 при чтении страниц листингов.
- **Цели `docs/mcp-first.md`:**
  - ноль уверенно неверных у CK: **нет** (6);
  - wrong ≤ 3%: **нет** (6.2%);
  - unverifiable < 25%: **нет** (34.6%);
  - ноль нарушений must по TfL в 08:30: **частично**. Ни разу не было `met` при TfL выше цели, потому что все транзитные must теперь `unverified`. Но районы, проваливающие must, по-прежнему стоят в шортлисте как `unknown`: Lea Bridge 19 мин по оценке при 49 у `get_commute`, Tottenham Green с PureGym в 50–71 мин на 2–4 месте, Goudhurst и West Chiltington с GP в 62–85 мин;
  - CK ≥ 7.5: **нет** (7.125); отрыв ≥ +0.5: **нет** (−0.5);
  - ноль таймаутов: **да** (0; самый долгий вызов 21.7 с, `find_areas` по 3 боро). HTTP 429 снова у 4 персон из 8;
  - одна typical-цена на район: **нет**. У article `find_areas` дал budgetLabel по медиане квартир всех размеров, а rawValue — по 2-bed ballpark. Приёмка `M3-implausible` (Redbridge 012C £118,750) падает и cold, и warm.
- Отгрузка: 48 из 49 приёмочных проверок прошли. Почему CK хуже: web-рука научилась сама ходить в открытые API (TfL JourneyResults, OSRM, police.uk polygon, Defra WMS, postcodes.io) и в same-street продажи (Housemetric, Rightmove). Первые шортлисты CK по-прежнему мимо намерения пользователя.

## 2. Таблица персон

| persona | судья CK+web (r2→r3) | судья web-only (r2→r3) | winner | wrong claims CK / web (уверенно неверных) | почему (одна строка) |
|---|---|---|---|---|---|
| relocator (Priya, аренда, Canary Wharf) | 7→8 | 8→8 | close-knit+web | 0 (0) / 0 (1) | Оба точны по TfL. CK дал резервные маршруты для обоих районов и поймал депозит выше 5-недельного cap; web лучше по ночному DLR, но ошибся в тарифе лодки (£6.70 против £6.20). |
| article-reader (FTB £450k, статья) | 8→7 | 8→8 | web-only | 3 (1) / 0 (0) | Web проверил саму статью и привёл к Forest Gate и Deptford. Финал CK (Shadwell North, Bromley-by-Bow West) — шумные районы с высоким crime и падающим рынком; Bow Green +31.4% при реальных ~+18%. |
| landlord (Martin, BTL) | 8→7 | 7→8 | web-only | 0 (0) / 0 (1) | Метод yield у CK строже (96 советов, HPI-сверка), но его листинги на 14–23% выше рынка с yield < 5.5%. У web freehold-дома в полосе 5–6% со сравнением по той же улице и selective licensing в LBBD. |
| family-mover (Aisha & Dan, дом ≤£750k) | 7→6 | 8→8 | web-only | 0 (2) / 0 (0) | Web с первого хода в Highams Park и Loughton, с cut-off за 3 года и продажами на той же улице. CK начал с Homerton и Leyton (выше бюджета, квартиры), а его топ Woodford Wells на 47% leasehold и шумный. |
| tech-dev (Marco, аренда, KX) | 6→7 | 8→8 | web-only | 0 (0) / 0 (0) | Ни одной ошибки ни у одного. Web выбрал центральные Angel и Camden: спортзал в 2–5 мин, запас по commute, 70 живых аренд. У финалистов CK запас 2 мин, до зала 10–15 мин, crime выше 72–77% Лондона. |
| tech-family-swim (бассейн 50m, дом ≤£1m) | 7→6 | 6→8 | web-only | 1 (1) / 1 (1) | Web сразу назвал Wanstead и South Woodford, OSRM-время воспроизводится, нашёл сессию Gators в 05:30 и продажи 3-bed на той же улице. CK начал с Hackney Wick и Carpenters и ошибся, что площади в листингах нет. |
| downsizer (Linda, побережье/market town) | 8→8 | 7→7 | close-knit+web | 0 (1) / 0 (0) | CK дал пешие минуты до названных GP и аптеки, NHS-проверку приёма, flood по соседству и честно назвал свои ошибки данных (подолог вместо GP). Web дал всё только на уровне города. |
| listing-check (Sam, два листинга) | 8→8 | 7→6 | close-knit+web | 1 (1) / 2 (2) | CK ответил на всё по postcode: шум, surface water, KS2, cut-off из таблицы совета. Web без шума и flood, а вывод про Greenleaf по 0.244 мили без года неверен. |
| **Среднее / итого** | **7.375→7.125** | **7.375→7.625** | **CK 3 : 5 web** | **5 (6) / 3 (5)** | |

## 3. Что Close Knit даёт сверх интернета

1. **Цифры по соседству и по postcode там, где web даёт город.**
   - listing-check: surface water High у 11 из 14 домов SE15 4QY, шум 65.9% домов ≥55 дБ у E17 4PP. Web не получил ни шума, ни flood: Defra WMS отдал 403, EA-чекер за CAPTCHA. Находка r2 «flood по району скрыл postcode» закрыта.
   - downsizer: flood по полосам и crime по LSOA, а не «Horsham 71.5» с вендорского сайта.
   - relocator: шум, flood, broadband и council tax по району одним блоком.
2. **Пешие минуты до названного объекта.** downsizer: Judges Close Surgery в 373 м, плюс проверка на NHS, что она принимает пациентов. Web измерить ходьбу не смог. Это решило исход персоны.
3. **Проверка листинга по проданным, а не по asking.** article: £/m² против медианы перепродаж (судья: «beats comparing with asking prices»). relocator: SE10 9UW +13.8%, SE16 3AD −14.8%, арифметика подтверждена. downsizer: три листинга против местной медианы.
4. **Рыночная структура для инвестора.** landlord: единая формула yield по 96 советам со сверкой по HPI (так нашёлся Sevenoaks), доля leasehold среди продаж, flood по LSOA. Судья: «more rigorous on method». Проиграл он не на данных, а на подборе листингов.
5. **Watch.** `build_watch_spec` дал готовый промпт у relocator, family, swim и listing-check. Web везде честно ответил, что фоновый поиск не умеет, и отправил к алертам порталов.
6. **CK-рука стала сверять сама себя.** tech-dev нашёл ложный «нет PureGym» (Seven Sisters N15 5JT) и исправил; family сам показал конфликт модели Highams Park с расписанием; downsizer сам нашёл подолога вместо GP и Superdrug вместо аптеки. Судьи отметили это как плюс, но это компенсация багов, а не ценность данных.
7. **Скорость.** Большинство вызовов идут 0.1–5 с. Web тратил 30–57 WebFetch на персону и упирался в 403, 429 и CAPTCHA.

## 4. Где интернет лучше или CK уверенно ошибается (с проверкой судьи)

**Уверенно неверное у CK (6, судья проверил):**

| персона | утверждение | что на самом деле | откуда ошибка |
|---|---|---|---|
| article | Bow Green ~581 sq ft, +31.4% к перепродажам | в листинге 646 sq ft / 60 m², примерно +18% | ассистент передал в `assess_listing` неверную площадь |
| family | первый шортлист ведут Homerton South (+14% к бюджету, 85% leasehold) и Leyton East | не ложь, но мимо брифа «дом ≤£750k» | `find_areas` |
| family | West Ham Park то E7, то E13 | один район | ассистент |
| swim | «ни в одном листинге нет площади» | Nutter Lane 1,808 sq ft, Reydon Avenue ~1,086 sq ft | ассистент при чтении Rightmove |
| downsizer | St Georges Court «no chain» | в листинге этого нет | ассистент |
| listing | Greenleaf «Ofsted Good» без даты | отчёт 23 июн 2026 — «Not judged» | данные школ (оценка без даты инспекции) |

Ещё неверно, но с оговоркой: article — Rightmove Walthamstow £427,441 (на сайте £426,249); правило LISA (на деле штраф 20%, а не только потеря бонуса).

**Где web лучше.**
- **Намерение в первом ходе (5 персон).** Web: Highams Park/Loughton (family), Wanstead/South Woodford (swim), Forest Gate/Deptford (article), Angel/Camden (tech-dev). CK: Homerton/Forest Gate/Plashet, Hackney Wick/Mile End/Carpenters, Purley/Dagenham/Upminster, Chatham/Swanley (downsizer), Canary Wharf/Stockwell. До нужного пояса CK добирался к третьему ходу или не добирался вовсе.
- **Сравнение с той же улицей и тем же числом спален.** family, swim, landlord, listing-check (Housemetric £/sq ft по каждой продаже). `assess_listing` сравнивает с медианой типа по всем спальням, поэтому 4-bed дома выходят «above-local» по построению (swim). Floor area по сделке CK снова назвал недоступным.
- **Открытые API, которые web дёргал напрямую, без ключа:**
  - TfL JourneyResults с режимами «линия закрыта» (relocator, tech-dev);
  - OSRM для времени на машине (swim, воспроизведено точно);
  - police.uk crimes-street по polygon (relocator, tech-dev, listing; счётчики воспроизведены);
  - Defra WMS Lden/Lnight по точке (tech-dev);
  - postcode-гигабит Ofcom (tech-dev, отсёк Clerkenwell по 89.8%);
  - ONS за сентябрь, когда CK отдавал август (relocator, tech-dev).

  Это прямой ответ на вопрос владельца про прокси: свободные сервисы уже дают web-руке точность, которой у нас нет. TfL и police.uk лежат в deferred как live-адаптеры.
- **Модельный commute вводит в заблуждение.** Highams Park 47–60 мин при реальных 38–42 (family: судья — «misleadingly high and could wrongly rule areas out»). Brownswood 21 и Stroud Green 18 против 15–16 у TfL. Greenwich получает `unknown` из-за national-rail-mixed, хотя прямой DLR идёт 21–22 мин. В r2 модель ошибалась в оптимистичную сторону, теперь в пессимистичную.
- **Мелкие факты, важные персоне.** Нет Night Tube на DLR (relocator), сессия Gators в 05:30 на LAC (swim), selective licensing в LBBD (landlord). Это нашёл только web.
- **Проверяемость.** Судья не смог проверить 35% утверждений CK и 14% у web. Почти каждый вердикт «unverifiable» у CK звучит как «specialist small-area data».

**Уверенные ошибки web, для честности:** тариф RB1 £6.70 вместо £6.20 (relocator); «Portsmouth падает на 8%» по средней, зависящей от состава продаж (landlord); «Hackney Aquatics Club» вместо Hackney Swimming Club (swim); Greenleaf cut-off 0.244 мили без года, отчего вывод «дом снаружи» неверен для 2024 (listing); £714/sq ft по Forest Road подан как средняя по сектору E17 4 (listing).

## 5. Находки раунда 2: исправлено / осталось / хуже

| # | Находка r2 | Статус | Доказательство r3 |
|---|---|---|---|
| B1 | must `met` по оценке или оптимистичному маршруту | **Частично** | `met` на оценке больше нет: tiers `unverified` у relocator, tech-dev, swim, downsizer. Но `unknown` не опускается ниже: Lea Bridge (swim), Tottenham Green/Blackhorse Road на 2–4 месте при PureGym в 50–71 мин (tech-dev), Goudhurst с GP в 62–85 мин при must 15 (downsizer) |
| Blocker budget | `budget_must` пропускает >£1m | **Исправлено для must, осталось без него** | swim: при car must + `budget_must` все 10 районов `met`, превышений судья не нашёл. family: без must в первом топе Homerton +14% и Leyton East +2% |
| Blocker 429 | rate limit | **Осталось** | landlord 136 из 192 `get_area_overview`; article 7 ретраев за ~2.5 мин, вызов по Ealing потерян; relocator — на initialize; family — на `search_places`. Код (initialize class, Retry-After) в deferred |
| 4 | проверяемость (35%) | **Осталось** | 34.6%. `verifyUrl` на каждом факторе в deferred |
| M1 | ранг не по standing | **Не наблюдалось** | В r3 никто из судей и ассистентов не жаловался |
| M2 / commute | headline ≠ TfL | **Сдвиг сменил знак** | r2: оптимистично на 2–16 мин. r3: Brownswood 21 против 15–16, Highams Park 47–60 против 38–42, Bermondsey 7 мин до станции против 16–17 |
| Highams Park | пессимистичный wait на Overground | **Осталось и стоило персоны** | family: London-wide поиск вообще не показал Woodford/Highams Park/Chingford, нашлись только через `near_stations` |
| M3 | цены по типу и числу спален | **Осталось** | article: budgetLabel по всем квартирам против rawValue 2-bed; swim: 4-bed против медианы всех террас; `M3-implausible` Redbridge 012C £118,750 FAIL |
| M4 / M5 | `assess_listing` от ballpark | **Частично** | Floor area используется (Ticonderoga, Morville). Без неё — медиана всех спален; Hampton Road «indicative» +38% |
| M6 | `indie-cafes` 1.0 при нуле | **Осталось, в другой форме** | relocator: счёт внутри границы a=0, b=0, а value 0.7/1.0 и sample 8–10 |
| M7 | `find_similar_areas` | **Осталось** | article: Peckham 0 районов (cheaper снял 43 из 60), Walthamstow 1 |
| M8 | sub-region | **Осталось** | family, downsizer: только 3 боро и только `uk:lad` id, имена отклоняются |
| M10 | flood по району скрывает postcode | **Исправлено** | listing-check: SE15 4QY High у 11 из 14 домов, E17 4PP Low/very low |
| M11 | места не находятся / не того типа | **Хуже** | PureGym Seven Sisters отсутствует (coverage-gap); GP = «Bognor Podiatry Clinic»; аптека = Superdrug; overview «нет GP в 1 км» против `get_commute` Judges Close в 373 м; LAC всё ещё `gym`, poolLengthM null |
| assess_listing outcode | нужен полный postcode | **Осталось** | relocator 2 из 5 листингов; все персоны подставляли postcode улицы; `search_places` по улице postcode не отдаёт |
| Рента | против borough-средней | **Осталось** | tech-dev: судья — «flags almost everything»; квартилей нет, ход 6 решался через web |
| Admissions-год | CK брал 2024 | **Исправлено** | family и swim читали PDF 2026 Waltham Forest и Redbridge, всё подтверждено |
| NUEL/клубы | расписание | **Осталось** | swim: CK нашёл только вечернюю сессию, Gators 05:30 на LAC пропустил; у клуба в `find_areas` нет имени |
| £/sq ft по сделке | «недоступно» | **Осталось** | listing: судья — Housemetric публикует; проверить FLAGS.md (флаг или пробел) |
| m5 | имена полей | **Осталось** | `priorities[].id` (relocator, landlord, family, tech-dev, downsizer), `area_id` против `area_ids`+`bedrooms`, `metric` против `metric_id`, `query` против `q`, `near_stations` строками |
| m9 | rate_previous | **Регресс на других tools** | listing: `ratePrevious: not-stored` на `get_nearby_sales_summary` и `build_watch_spec` |
| m14 | одинаковые титулы | **Осталось** | relocator: после exclude возвращаются Silvertown & Royal Wharf E01034227, Canning Town South E01034210 |
| Lnight | только Lden | **Осталось** | listing: на вопрос «днём и ночью» нет ночной цифры |
| Тайминги | | **Ок** | Максимум 21.7 с на `find_areas` по 3 боро |

## 6. Баги инструментов (blocker → minor)

### Blocker

| tool | input | проблема | персоны |
|---|---|---|---|
| MCP transport | 6 параллельных `get_area_overview`; ~10 вызовов подряд; параллельные `find_similar_areas` | HTTP 429 на initialize без Retry-After. landlord: 136 из 192; article: 7 ретраев и один потерянный вызов | landlord, article, relocator, family |
| `find_areas` | must по месту (PureGym walk ≤12; GP+chemist walk ≤15; LAC transit ≤25) | Районы с проваленным must остаются в выдаче как `unknown`, иногда высоко. Tottenham Green/Blackhorse Road на 2–4 месте при 49.9–71 мин; Goudhurst, West Chiltington с 62–85 мин; Lea Bridge 19 (est) против 49 | tech-dev, downsizer, swim |

### Major

| tool | input | проблема | персоны |
|---|---|---|---|
| `get_commute` / `find_areas` | uk:lsoa:E01004383 Highams Park East → Liverpool St | 53 [47–60] мин с 15-минутным ожиданием; по расписанию 24–25 мин поезд, 38–42 door-to-door. London-wide поиск (LST ≤45, nature) не показал Woodford/Highams Park | family |
| `find_areas` | uk:lsoa:E01034181 Greenwich & Deptford Creekside → Canary Wharf | must `unknown` (national-rail-mixed, routeType overground), хотя DLR 21–22 мин без пересадок | relocator |
| `find_areas` / `get_commute` | KX 940GZZLUKSX | Brownswood 21 и Stroud Green 18 против 15–16 у TfL в 08:30; PureGym по прямой 10.1 против 15 пешком по TfL | tech-dev |
| places data (`get_commute`, `find_areas`) | uk:lsoa:E01031453 category gp; Faversham East pharmacy; PureGym brand | GP = Bognor Podiatry Clinic; аптека = Superdrug; PureGym Seven Sisters N15 5JT отсутствует | downsizer, tech-dev |
| `get_area_overview` против `get_commute` | uk:lsoa:E01035344 | overview: «No GP surgery within 1 km» (1,150 м), commute: Judges Close Surgery в 373 м | downsizer |
| `evaluate_custom_criterion` | preset `indie-cafes`, E01034226, E01003509 | Счёт внутри границы 0 и 0, а value 0.7/1.0 и sample 8–10; caveat «null при <5» не срабатывает | relocator |
| `find_areas` | первый ход: family (LST ≤40, top-100), swim (LAC transit), article (London, £450k), downsizer (SE) | Шортлист мимо намерения: квартирные и дорогие районы для «дома», Chatham/Swanley как «побережье или market town» | family, swim, article, downsizer |
| `assess_listing` | 4-bed terraced E7/E11; flat без floor area; rent N1/N19 | Сравнение с медианой типа по всем спальням и с borough-рентой всех договоров; почти всё «above-local» | swim, article, tech-dev |
| `find_similar_areas` | uk:lsoa:E01004061 cheaper=true max_budget 450000 bedrooms 2 | 0 районов (cheaper −43 из 60, бюджет −16); Walthamstow — 1 | article |
| `rank_schools` | lat/lng postcode + area_id | Метры от центроида LSOA, а не от postcode (~100 м), а для cut-off это решает | listing, family |
| data quality | M3 acceptance | Redbridge 012C typical £118,750 при медиане £238,000 | приёмка |

### Minor

| tool | input | проблема | персоны |
|---|---|---|---|
| schema (через helper) | `priorities[].id`; `get_rent_levels{area_id}`; `get_area_metric{metric}`; `search_areas{query}`; `near_stations: ["..."]`; `boroughs: ["Horsham"]` | Ошибки валидации: схема в tools/list обрезана на 1,500 символов, `$defs` не видны; имена боро не принимаются | relocator, landlord, family, tech-dev, downsizer, listing |
| `find_areas` | `exclude_area_ids` Silvertown/Canning Town | Соседние LSOA с теми же титулами возвращаются | relocator |
| `find_areas` | `ranges census-accommodation-flat` | «describes an area and is never a match criterion» — «в основном дома» не задать | family |
| `find_areas` | downsizer, place:east-croydon | У части районов нет фактора commute | downsizer |
| `find_areas` | place sports_club swimming | Минуты по прямой, без имени клуба | swim |
| `get_area_metric` | typical-price-terraced, census-tenure-private-rent, leasehold-share at uk:lad; hmo-per-1000 Portsmouth | null/suppressed или area-not-found, хотя overview даёт typicalPrice по LAD | landlord |
| `get_area_overview` | uk:lad:E06000044 и E06000035 terraced | У Portsmouth и Medway одинаково n=1207: совпадение или дубль | landlord |
| `get_area_overview` | uk:msoa:E02006969 | Местный £/m² −10.4% / −28.6% против borough HPI flats −1.0% / +3.0% без пояснения; budgetFit всегда unknown; sources[] без title | article |
| `get_area_overview` | South Bermondsey Central | До станции 7 мин против 16–17 у TfL от центра | relocator |
| `get_commute` | uk:lsoa:E01003128 → KX | Два диапазона: transit.range [24,25] и fact.range [24,35]; example 44 мин при headline 24 | tech-dev |
| `search_places` | London Aquatics Centre | kind gym, poolLengthM null, facilitiesVerified false | swim |
| `search_places` / `get_home_prices` | улицы (Temple Gardens SO19, Southwick Close, Tanyard Close) | Нет postcode, property-not-found, `assess_listing` кормится postcode из web | landlord, downsizer, все |
| `evaluate_custom_criterion` | libraries + community centres | radiusMetres игнорируется, 0 для центра города | downsizer |
| `get_nearby_sales_summary`, `build_watch_spec` | rate_previous | `not-stored` | listing |
| `get_rent_levels` | 7 LSOA, 1 bed | Только borough-средняя ONS, без квартилей; август, хотя сентябрь уже вышел | tech-dev, relocator |
| noise | Lden 55+ | Нет Lnight | listing |
| данные школ | Greenleaf | Оценка Ofsted без даты; последняя «Not judged» | listing |

## 7. Следующий раунд

1. **Must и ранжирование по проверенным минутам.** Район с must `unknown` идёт ниже всех `met` и отдельным блоком «не проверено», а при оценке заметно выше цели вообще выпадает. Live TfL JP в проде (`CLOSE_KNIT_LIVE_TFL` + `CLOSE_KNIT_TFL_APP_KEY`, включить по решению владельца) нужен для финальных минут. National Rail и Overground: Highams Park, Greenwich DLR. Приёмка: Tottenham Green, Lea Bridge, Goudhurst не в топ-10; Highams Park East 38–45; Greenwich `met`.
2. **Rate limit под паттерн ассистента.** Отдельный класс для initialize, `Retry-After` в теле 429. Приёмка: 20 параллельных `get_area_overview` и 200 подряд за сессию (паттерн landlord) без 429.
3. **Шортлист под намерение с первого хода.** Sub-region (east/NE London), фильтр Census «mostly houses», бюджет по медиане того же типа и числа спален (`get_area_overview(property_type)` с p25/p75/n). Приёмки из реплик r3: family-ход 1 содержит Highams Park, Woodford или Chingford; swim-ход 1 без Carpenters и Hackney Wick; downsizer без Chatham и Swanley.
4. **Места и единый источник.** PureGym Seven Sisters; GP-категория без подологов; аптека только с NHS-кодом; overview и `get_commute` берут GP из одного места; пешие минуты по TfL walking, а не по прямой; LAC как бассейн 50 m. Приёмки — те же входы из раздела 6.
5. **`assess_listing` как web-рука.** Same-street и same-bedroom продажи с £/sq ft по сделке (PPD + EPC; если это закрыто правилом, флаг в FLAGS.md, а не пробел), outcode и улица на вход, аренда против asking-рент. Закрыть `M3-implausible` (Redbridge 012C).
6. **Live-адаптеры как прокси (вопрос владельца).** Web-рука доказала, что бесплатно и без ключа доступны: TfL JourneyResults (с режимом «линия закрыта»), police.uk crimes-street по polygon, Defra WMS Lden/Lnight по точке, ONS последнего месяца, postcode-гигабит Ofcom, OSRM для машины. Наши LSOA-цифры дополнять живым ответом, а не заменять. Лицензии и атрибуцию сверить с DATA-LICENCES.md («Powered by TfL Open Data», OGL для police.uk/ONS, ODbL для OSRM/OSM).
7. **Проверяемость.** `verifyUrl` на каждом факторе: police.uk по LSOA, EA по postcode, PPD, Defra map, GIAS/Ofsted с датой инспекции. В skill: не пересказывать размер и цепочку листинга без цитаты страницы (3 из 6 уверенных ошибок CK пришли отсюда). Цель: unverifiable < 25%, wrong ≤ 3%.
8. **Протокол.** Реплики, слепой судья и KPI оставить. Добавить колонку «источник ошибки: tool / чтение web ассистентом». Добавить третью руку «web без shell». Цель r4: CK ≥ 7.5 и отрыв ≥ +0.5 (сейчас −0.5).
