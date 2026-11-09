# Persona runs 2026-10-30 r2: Close Knit + web против web-only

8 персон. Обе руки получили одни и те же реплики пользователя (`turns.json`, их писал отдельный агент) и одинаковые WebSearch/WebFetch; у одной руки был ещё прод-MCP Close Knit (после 19531bc2, PR #484–487). Слепой судья оценил оба чата по каждой персоне и проверил утверждения в вебе. Транскрипты лежат рядом: `<persona>-ck.md` и `<persona>-web.md`. Раунд 1 (`../2026-10-30-v2/COMPARISON.md`) оценивался самооценками на разных репликах, поэтому сравнивать с ним цифры напрямую нельзя.

## 1. Итог

- **Средняя оценка судьи: CK+web 7.375, web-only 7.375 (разница 0.0).** По победам CK+web 5:3. В раунде 1 было 6.5 против 6.25, но там оценки были самооценками, а реплики в руках разные.
- **Проверенные утверждения:** у CK+web 48 подтверждено, 5 неверно, 28 не проверить (из 81): 59% / 6% / 35%; среди проверяемых верно 91%. У web-only 64 подтверждено, 4 неверно, 10 не проверить (из 78): 82% / 5% / 13%; среди проверяемых верно 94%. «Уверенно неверных» утверждений у CK 9, у web 4.
- **Цели `docs/mcp-first.md`:** CK+web ≥ 7.5 — **нет** (7.375). Отрыв от web ≥ 1.5 — **нет** (0.0). Ноль нарушений must — **нет** (минимум 3: Lea Bridge прошёл must 25 мин при реальных 49; `budget_must` пропустил Wanstead £1.078m и Hackney Downs £1.126m; must KX ≤25 мин прошли 4 района из 10, у которых по TfL в 08:30 выходит 26–33 мин). Ноль таймаутов — **да** (0; самый долгий вызов 22.3 с на 3 find_areas), но HTTP 429 был у 4 персон из 8 (у landlord 166 вызовов). Одна typical-цена на район — **да, с оговоркой**: прямых двух typicalPrice для одного района судья не нашёл, но у article-reader одна LSOA в E2 сравнивалась по двум базам (£5,674 и £7,500 за m²).
- Отгрузка: 39 из 40 приёмочных проверок прошли; падает `m11-brand-angel`.

## 2. Таблица персон

| persona | судья CK+web | судья web-only | winner | wrong claims CK / web (уверенно неверных) | почему (одна строка) |
|---|---|---|---|---|---|
| relocator (Priya, аренда, Canary Wharf) | 7 | 8 | web-only | 1 (2) / 0 (0) | Web дал оживлённые районы, которые она просила, и все его TfL-времена совпали при перепроверке. У CK Blackheath прыгал 18→23→46→32 мин (реально 33 мин на SL4), а первый шортлист был из пригородов. |
| article-reader (FTB £450k, статья) | 8 | 8 | close-knit+web | 0 (0) / 0 (0) | CK проверил саму статью (титул Peckham из 2017), дал door-to-door, surface-water flood и шум. Web был полностью проверяем, но эти пункты пропустил. |
| landlord (Martin, BTL) | 8 | 7 | close-knit+web | 0 (0) / 1 (1) | У CK like-for-like yield с первого хода, рента сверена с живыми asking, он поймал Crayford Road в Bexley. Web выдал Bramley Place (тоже Bexley) за Дартфорд. |
| family-mover (Aisha & Dan, дом ≤£750k) | 7 | 8 | web-only | 1 (2) / 0 (0) | У web всё сошлось, в том числе cut-off 2026 в обоих боро. У CK во второй строке топа Leytonstone East за £847,750 (выше бюджета), а таблицу Waltham Forest 2026 он не нашёл и опёрся на 2024 год. |
| tech-dev (Marco, аренда, KX) | 6 | 8 | web-only | 0 (1) / 0 (0) | Commute от CK был оптимистичным: 4 района из 10 провалили KX ≤25 мин, прогулка до PureGym так и осталась по прямой. Web считал от уличных точек, и его данные (TfL, Defra Lnight, police.uk) совпали при перепроверке. |
| tech-family-swim (бассейн 50m, дом ≤£1m) | 7 | 6 | close-knit+web | 1 (2) / 1 (1) | CK нашёл не-конфессиональную Outstanding-школу из top-100 в 450 м и дал рабочий план. Web прочитал «top-100» как национальный список, и некатоликам идти некуда. Расписание NUEL зато верно только у web. |
| downsizer (Linda, побережье/market town) | 8 | 7 | close-knit+web | 1 (1) / 1 (1) | CK дал пешие минуты до GP и аптеки (её must) и flood, crime, 65+ на уровне соседства. Web работал только с цифрами по городу и GP-дистанций не дал. |
| listing-check (Sam, два листинга) | 8 | 7 | close-knit+web | 1 (1) / 1 (1) | CK ответил на всё: шум, SDLT, lease, KS2 плюс cut-off, watch. Web не дал шума, но только он поймал высокий surface-water риск у квартиры по postcode. |
| **Среднее / итого** | **7.375** | **7.375** | **CK 5 : 3 web** | **5 (9) / 4 (4)** | |

## 3. Что Close Knit даёт сверх интернета

1. **Метрики на уровне соседства, которые web собирает только по городу или по одному postcode.** Crime на 1,000 жителей с перцентилем, шум Defra по долям домов, flood по источникам, доля 65+. Судья отметил это у downsizer («at the scale where she would live»), у swim (сравнимый crime против «single-postcode samples» у web) и у relocator (низкий crime у финальных районов). В article-reader и family у web crime давался как сырые месячные счётчики, а их, по признанию самого web, нельзя сравнивать между районами.
2. **Пешие минуты до объектов.** GP и аптека у downsizer: у web ноль, потому что NHS Find a GP не отдал результаты. Парки и школы с метрами (`rank_schools` теперь с дистанцией: Davies Lane 344 м, South Grove 450 м).
3. **Школы по результатам.** `rank_schools` с KS2 позволил найти не-конфессиональную Outstanding-школу из top-100 (South Grove, swim). Web без DfE (403) ограничился Sunday Times и двумя католическими школами.
4. **Проверка листинга с поимкой подвоха.** `assess_listing`: Crayford Road DA1 4AN оказался в Bexley (landlord; web ту же ошибку пропустил с Bramley Place). Barkingside West £118,750 помечен как неправдоподобный, а не рекомендован (article). Короткий lease Butler House (86 лет). Сравнение с медианой того же типа и с SDLT.
5. **Рыночная глубина и like-for-like yield.** `get_market_depth` (доля новостроек 1.3% против 11.6%, leasehold 34.7% против 23.8%) и HPI по типу жилья вместе с ONS-рентой по числу спален. По словам судьи, у landlord это «consistent from turn 1», а у web первые yield были завышены смешением источников.
6. **Watch.** `build_watch_spec` у relocator, family, swim и listing-check судья отмечал как сильную сторону. Web мог дать только ссылки на алерты Rightmove/Zoopla.
7. **Скорость.** Большинство вызовов идут 0.1–2.5 с, find_areas 2–16 с. Web тратил десятки WebFetch на то же и часто натыкался на 403.

## 4. Где интернет лучше или CK уверенно ошибается (с проверкой судьи)

**Commute (5 персон из 8).**
- tech-dev: CK дал 17–25 мин до KX как «exact door-to-door», а TfL в 08:30 даёт 26–33 (Old Street, Hoxton S&E, Belsize Park, Stockwell). Судья подтвердил: «four of the ten shortlisted areas failed the hard constraint».
- relocator: у Blackheath в шапке 46 мин, а по TfL SL4 едет напрямую за 33. Rail-estimate «23 мин, 0 пересадок» при том, что прямого поезда нет. Woolwich Arsenal то «17», то «26» мин, и оба числа поданы как проверенные.
- swim: Lea Bridge прошёл must 25 мин по оценке 19.1 мин, а `get_commute` даёт 49.
- family: CK сам перепроверил по TfL и честно объяснил разницу (42 против 34–35 мин). Web-рука во всех трёх персонах, где судья перепроверял (relocator, tech-dev, family), совпала с TfL API до минуты.

**Шортлист не попадает в запрос.**
- relocator: первые два хода Bexley/Bromley/Croydon для любительницы high street.
- article: Sidcup, Purley, Wembley Park.
- swim: квартирные районы-застройки (Carpenters, Mill Meads, Leamouth).
- family: Plaistow; лимит 3 боро вернул Brixton и W12.

Web сразу выбирал районы под намерение (Bermondsey/London Fields, Highams Park/Woodford Green).

**Бюджет.**
- family: Leytonstone East (£847,750 при бюджете £750k) стоит во второй строке топа.
- swim: `budget_must` пропустил районы за £1.08–1.13m.

**Admissions и PDF.**
- family: CK написал, что таблицы Waltham Forest 2026 нет. Судья её нашёл: Davies Lane теперь с cut-off 0.638 мили, а CK опирался на 2024 год, где «no cut-off». Web нашёл таблицу, угадав URL.
- swim: CK неверно описал расписание NUEL (будние 05:30 проходят в East Ham, а LAC занят вечером и в субботу в 06:30). Web прочитал PDF.

**Postcode против района.**
- listing-check: CK назвал flood у двух домов «almost identical» по средней по району. По postcode SE15 4QY High для surface water, E17 4PP Low; это нашёл только web.
- tech-dev: web дал Lnight на конкретной улице из Defra WMS, а это прямой ответ на «quiet street», точнее доли по LSOA.
- listing-check: CK сказал, что £/sq ft по каждой продаже получить нельзя, хотя Housemetric его публикует.

**Аренда.** CK меряет «above local» против borough-средней всех договоров, и почти любая новая аренда получает пометку (relocator +27–50%, tech-dev). Web сравнивал с живыми asking-медианами.

**Проверяемость и язык.**
- 35% утверждений CK судья проверить не смог, у web 13%. Почти в каждой персоне судья пишет «proprietary small-area data the user can't check».
- Жаргон (Standing, «Meets 5 of 6», перцентили) судья отметил у relocator и downsizer.

**Уверенные ошибки web, для честности сравнения:**
- Bramley Place отнесён к Dartford (landlord).
- St Antony's помещена на север Forest Gate (swim).
- Lease Gilligan Close назван коротким без оговорки «extended on completion» (downsizer).
- St Mary's «most places on faith/sibling» (listing-check).

## 5. Старые находки раунда 1: статус

| # | Было | Статус | Доказательство r2 |
|---|---|---|---|
| B1 | rail/estimate засчитывается как выполненный must | **Осталось, честнее помечено** | Swim: Lea Bridge прошёл 25 мин при 19.1 (оценка) и 49 (реально). Relocator: в шортлистах ходов 1–2 районы с `verified: false`. Tech-dev: все must по PureGym `unknown` (unverifiedMust 10), то есть честно, но бесполезно |
| Blocker budgetFit | «within» при медиане выше бюджета | **Частично** | Теперь «stretch», но `budget_must: true` всё равно пропускает £1.078m и £1.126m при max £1m (swim). В топ-2 family попал район за £847,750 при £750k |
| M1 | порядок не по standing | **Осталось** (deferred) | tech-dev: rank 1 49.3 при rank 10 78.6. Swim: 33.3 при 71.4. Family: 76.1 при 86.5. Downsizer и landlord так же |
| M2 | headline commute ≠ example | **Осталось, и вскрылся систематический сдвиг** | tech-dev: 9 из 15 районов на 2–16 мин быстрее TfL в 08:30. Family: overview даёт 4 мин пешком, а example 20 мин от центра MSOA |
| M3 | цены по типу | **Частично** | Swim: нет цены 3-bed, typicalPrice означает все дома. Article: одна LSOA E2 с двумя базами £/m² |
| M4 | assess_listing от ballpark | **Частично** | Family: Horn Lane, Harrow Road «above-local» по bedroom ballpark всех типов. Article: E7 0JH с floor area всё равно сравнивался по медиане цены |
| M5 | commute вне TfL | **Осталось** (deferred) | Downsizer: только оценка по прямой, поезда пришлось брать из web. Relocator: Blackheath «23 мин, 0 пересадок» |
| M6 | indie-cafes 1.0 при нуле | **Осталось без изменений** (deferred) | Relocator и article: у всех районов 1.0 / 51-й перцентиль |
| M7 | find_similar_areas | **Осталось** | Article: 1, 3 и 6 результатов, а в смешанном шортлисте Sidcup и Purley |
| M8 | region filter | **Исправлено**, остался пробел | Landlord: London+SE работает. Family: лимит 3 боро, нет «east/NE», в выдаче Brixton и W12 |
| M9 | OR между местами | **Исправлено** | Article: any_of Oxford Circus/Bank. Brand списком всё ещё нет (deferred) |
| M10 | flood headline | **Частично, новая грань** | Downsizer: полосы по источникам хорошие. Listing-check: средняя по району скрыла High по postcode |
| M11 | места не находятся | **Частично** | «PureGym Angel» no-match, «Chester Road E11» резолвится в Chichester Road, WC1X 8RW unknown-postcode, у LAC venueKind gym и poolLengthM null |
| Crystal Palace | закрытый бассейн как рабочий | **Данные не исправлены, поведение лучше** | `search_places` по-прежнему без статуса. CK-рука сама проверила по web в первом ходе (venue_overrides в deferred) |
| m5 | имена полей | **Осталось** (deferred) | `id`/`factor` (relocator, landlord), `query`/`q` (article, landlord, listing), `direction 'more'` (article), `property_type terraced` (landlord), `must_haves` списком (swim, listing), `metric`/`metric_id` (tech-dev) |
| m6 | londonChange вне Лондона | **Не наблюдалось** (deferred) | нет упоминаний |
| m9 | rate_previous | **Исправлено** | tech-dev, find_areas round 2 с rate_previous: ok |
| m14 | одинаковые титулы | **Осталось** | Downsizer: 3 LSOA с одним титулом «Petersfield South · GU32» |
| m15 | rank_schools без дистанции | **Исправлено** | family 344 м, swim 450 м, listing 480/580 м |
| watch `name` | 5 из 8 первых вызовов падали | **Исправлено** | Ни одного падения по `name`. `must_haves` списком всё ещё падает |
| Медленно | 120–165 с | **Исправлено** | Максимум 22.3 с на 3 вызова |
| assess_listing по outcode | outcode отклоняется | **Осталось** | Downsizer: «GU32» отклонён. Все персоны подставляли postcode улицы |
| Рента ниже borough | только borough-средняя | **Осталось** (deferred) | relocator, tech-dev: «above local» на большинстве новых аренд |
| Highams Park Overground | пессимистичный wait | **Осталось** (deferred) | family-CK Highams Park не предложил; web сделал его №1 (35–36 мин без пересадок) |
| M&S Angel | brand-координаты | **Осталось** | Приёмка `m11-brand-angel` FAIL и cold, и warm |
| — | rate limit | **Хуже (новое)** | HTTP 429 на initialize у relocator, article, family (2 раза, ждали 60 с) и landlord (166 вызовов) |

## 6. Баги инструментов (blocker → minor)

### Blocker

| tool | input | проблема | персоны |
|---|---|---|---|
| `find_areas` / `get_commute` | places transit must (LAC ≤25; KX 51.530609,-0.1239491 ≤25) | Must считается выполненным по оценке или по оптимистичному маршруту. Lea Bridge E01004427: 19.1 мин (est) против 49 у `get_commute`. Old Street, Hoxton S&E, Belsize Park, Stockwell: 17–24 у CK против 26–33 у TfL в 08:30 | swim, tech-dev, relocator |
| `find_areas` | `max_budget 1000000, budget_must true`, house | В выдаче остаются «stretch»-районы выше лимита: Wanstead £1.078m, Hackney Downs £1.126m. Без must Leytonstone East £847,750 попадает в топ-2 при £750k | swim, family |
| MCP transport | ≥4 параллельных вызова или ~10 подряд | HTTP 429 на initialize. Landlord: 166 из ~192 `get_area_overview`. У других персон один-два отказа и ожидание до 60 с | landlord, relocator, article, family |

### Major

| tool | input | проблема | персоны |
|---|---|---|---|
| `get_commute` | uk:lsoa:E01003202 Blackheath Village → Canary Wharf | Rail «23 мин, 0 пересадок, 9.9 мин в поезде», хотя прямого поезда нет. TfL-headline 46 мин, а SL4 идёт напрямую за 33 | relocator |
| `find_areas` | любые custom/priorities | Порядок не по standing при `rankBasis: standing` (49.3 против 78.6; 33.3 против 71.4; 76.1 против 86.5; 51.8 против 82.1) | tech-dev, swim, family, landlord, downsizer |
| `find_areas` | place gym brand PureGym walk ≤15 must | Все 10 районов `mustStatus unknown`: пешком считается только по прямой. Жёсткое требование не проверено | tech-dev |
| `find_areas` / `evaluate_custom_criterion` | preset `indie-cafes` (share) | У всех районов 1.0 / 51-й перцентиль, различий нет | relocator, article |
| `find_areas` | London-wide, 2-bed flat ≤£450k (fa3) | Rank 1 Barkingside West: typicalPrice £118,750 (n=12), неправдоподобно | article |
| `get_flood_risk` / `assess_listing` | SE15 4QY против E17 4PP | Доля по району (5% земли High у обоих) скрывает разницу по postcode (High против Low), и ассистент сказал «almost identical» | listing-check |
| `assess_listing` | rent, Rightmove-листинги | Сравнение с borough-средней всех договоров: +27–50% «above local» у обычных новых аренд | relocator, tech-dev |
| `assess_listing` | postcode «GU32» | Outcode отклоняется, а у порталов есть только outcode. Везде подставлялся postcode улицы | downsizer, все |
| `find_areas` | `boroughs` для east/NE London | Лимит 3 боро, sub-region нет. В выдачу попали Brixton SW9, W12 и Greenwich | family |
| `get_commute` | uk:lsoa:E01003749 Woodford Wells → Liverpool St | 42 мин против 34–35 у TfL. Example ведёт пешком 20 мин от центра MSOA, а overview даёт до станции 4 мин | family |

### Minor

| tool | input | проблема | персоны |
|---|---|---|---|
| `search_areas` | `{"query": ...}` | Нужен `q`, а `search_places` принимает `query` | article, landlord, listing |
| `find_areas` | `priorities[].id`; `custom[].direction 'more'`; `property_type terraced`; `places[].max_changes`; `ranges census-accommodation-flat` | Ошибки валидации. «Только без пересадок» и «в основном дома» не выражаются | relocator, landlord, article, family |
| `build_watch_spec` | `must_haves: [..]` | Принимается только строка | swim, listing |
| `get_area_metric` | `metric` вместо `metric_id`; uk:lad:* typical-price-flat, census-tenure-private-rent; pipeline-homes-per-1000 вне Лондона | Ошибка валидации; на уровне LAD null/suppressed; вне Лондона null | tech-dev, landlord |
| `get_market_depth` | uk:lad:E06000045; uk:msoa:E02003577 | LAD id проходит схему, но возвращает `available:false`; MSOA area-not-found | landlord |
| `get_listing_search_links` | uk:msoa:E02006969 | MSOA id из своих же инструментов не дают ни одного поиска, работает только LSOA | article |
| `search_places` | «PureGym Angel»; WC1X 8RW; «Chester Road E11»; «Manor Road North SO19»; улицы Petersfield | Нет совпадения; unknown-postcode; находится Chichester Road; улица без postcode; центр postcode совпадает с центром LSOA | tech-dev, swim, landlord, downsizer |
| `search_places` | London Aquatics Centre; Crystal Palace NSC | venueKind gym, poolLengthM null; нет статуса «закрыт» | swim |
| `find_areas` | near_stations Petersfield | 3 LSOA с одним титулом «Petersfield South · GU32» | downsizer |
| `find_areas` | property_type house; swimming club place | Районы без продаж домов (typicalPrice null) ранжируются; у клуба есть минуты, но нет имени | swim |
| `assess_listing` | E2 0PN против E2 0QG (одна LSOA); E7 0JH с floor area | Разные базы (£5,674 и £7,500/m²); с floor area всё равно сравнение по цене | article |
| `assess_listing` | Victory Road E11 1UL | `listedNearby` пустой, хотя в листинге Grade II | swim |
| `get_commute` | uk:lsoa:E01001716 Brownswood → KX walk; E01002802 → PureGym Angel N1 0QH | 85 мин пешком на ~4 км; pinned 20 мин против 9 мин у «nearest PureGym» | tech-dev |
| `get_area_overview` | uk:lsoa:E01004446 | planning.approvalByKind null для лондонского района | swim |
| `get_area_overview` | uk:lsoa:E01004260 | Borough HPI −14.6%, а тренд £/m² по LSOA растёт (4 продажи) без пояснения | article |
| `get_area_metric` | crime uk:lsoa:E01004063 | Периоды 2026-08 и 2025-09 с одинаковым 137.77, но разным составом | listing |
| `get_address_history` | 162a/156b/164b Bellenden Rd | Floor area по продаже скрыт, £/sq ft по сделке не посчитать (проверить, что это флаг в FLAGS.md, а не пробел) | listing |
| noise | Lden 55+ | Нет Lnight | listing, tech-dev |

## 7. Следующий раунд

1. **Must по commute только по проверенным минутам.** Estimate и «straight-line» никогда не дают `met`. Откалибровать `get_commute` по TfL JourneyResults в 08:30: добавить приёмку на ~20 пар (Old Street, Belsize Park, Blackheath, Woodford Wells, Highams Park, Lea Bridge) с допуском ±5 мин. Затем перейти к deferred-таблице National Rail (Blackheath→Lewisham→DLR, Highams Park).
2. **`budget_must` как жёсткий фильтр по медиане того же типа.** Добавить приёмку: Wanstead, Hackney Downs при £1m, Leytonstone East при £750k не проходят.
3. **Rate limit под реальный ассистентский паттерн.** Burst 10–20 вызовов за сессию без 429, `Retry-After` в ответе, отдельная квота на одну сессию initialize. Добавить приёмку на 20 параллельных `get_area_overview`.
4. **Проверяемость вместо «proprietary».** К каждой цифре района давать публичную ссылку для перепроверки (police.uk по LSOA, EA check-long-term-flood-risk по postcode, Land Registry, Defra map). Для финальных листингов flood по postcode/UPRN. Цель: доля непроверяемого у судьи ниже 20% (сейчас 35%).
5. **Порядок и язык.** Ранг монотонен по standing (deferred). В skill/guidance отвечать простыми словами без «Standing / Meets 5 of 6 / percentile» и начинать первый шортлист с районов, подходящих по намерению. Sub-region (east/NE) вместо лимита 3 боро.
6. **Список «что брать из web» в playbook** (приоритет 4 mcp-first): финальные commute сверять с TfL planner; admissions брать за последний год (шаблон URL `YYYY-04/...Reception YYYY.pdf`); статус площадки и расписание клубов брать из PDF; живые asking-ренты.
7. **Данные с наибольшей отдачей:** `indie-cafes` при 0:0 должен давать null; пешие маршруты до brand-мест вместо оценки по прямой (PureGym, M&S Angel → закрыть `m11-brand-angel`); asking rents по outcode для `assess_listing` rent; Lnight.
8. **Протокол.** Оставить общие реплики и слепого судью, считать долю confirmed/wrong/unverifiable как KPI рядом с оценкой. Добавить третью руку «web без shell». Цель следующего раунда: CK ≥ 7.5 и отрыв ≥ 0.5 как промежуточная ступень к 1.5.
