# Persona runs 2026-10-30 r4: Close Knit + web против web-only

8 персон, те же реплики пользователя, что в раундах 2–3 (`turns.json`), те же WebSearch/WebFetch в обеих руках; у одной руки ещё прод-MCP Close Knit после 970db012 (PR #507, #508, #509). Слепой судья на каждую персону оценил оба чата и проверил утверждения в вебе. Транскрипты лежат рядом: `<persona>-ck.md` и `<persona>-web.md`. Раунд 3: `../2026-10-30-r3/COMPARISON.md`.

## 1. Итог

- **Средняя оценка судьи: CK+web 7.5 (r3 7.125, +0.375), web-only 7.25 (r3 7.625, −0.375).** Отрыв +0.25 в пользу CK (в r3 было −0.5). Победы CK 4 : 3 web, 1 ничья (в r3 3:5). CK выиграл article, family, swim, listing-check; web выиграл relocator, tech-dev, downsizer; landlord вничью.
- **mustsMet.** CK: all 5, some-fail 2 (tech-dev, downsizer), unclear 1 (swim). Web: all 5, some-fail 2 (family, tech-dev), unclear 1 (downsizer). **beyondNamed:** CK 19 (2+2+2+2+7+2+2+0), web 14 (2+2+2+2+4+0+2+0).
- **Живой TfL не был включён.** `L-live-musts` пропущен с причиной «CLOSE_KNIT_LIVE_TFL looks off». Все минуты CK модельные. Минуты TfL в CK-руке ассистент брал сам: открывал `verifyUrl` через WebFetch (relocator, family).
- **Проверенные утверждения.** CK+web: 57 подтверждено / 4 неверно / 27 не проверить из 88, то есть **65 / 5 / 31 %** (r3 59 / 6 / 35). Web-only: 66 / 0 / 12 из 78, то есть **85 / 0 / 15 %** (r3 82 / 4 / 14). **Уверенно неверных: CK 8 (r3 6), web 3 (r3 5).** Из 8 ошибок CK 4–5 идут от данных инструмента.
- **Цели `docs/mcp-first.md`:**
  - ноль уверенно неверных у CK: **нет** (8);
  - ноль уверенно неверных из данных инструмента: **нет** (4–5: GP Littlehaven, пешие минуты до PureGym по прямой, Oval выброшен по 54 мин, crime MSOA против LSOA, может быть Cutty Sark);
  - wrong ≤ 3 %: **нет** (4.5 %);
  - unverifiable < 25 %: **нет** (30.7 %);
  - ноль нарушений must по TfL в 08:30: **в финалах да, в выдаче нет**. Ассистент сам выбросил Seven Kings (38 по модели против 43–45 у TfL) и Chase & Crews Hill (42 против 76);
  - CK ≥ 7.5: **да** (7.5 ровно); отрыв ≥ +0.5: **нет** (+0.25);
  - ноль таймаутов: **да** (0; самый долгий вызов 19.6 с у `find_areas` по 3 советам). HTTP 429 снова у 4 персон из 8;
  - одна typical-цена на район: **нет**. Падают `M3-one-price` и `M3-similar-one-price`; у landlord `find_areas` пишет «out» по ballpark £418–449k, хотя typicalPrice £372–400k помечен «within»;
  - must-pass первого шортлиста ≥ 90 %: **нет**. Судья это не считал. По транскриптам: у tech-dev по TfL проходят только 2 района из ~8, у family проваливается Seven Kings, у downsizer Bexhill East;
  - ≥ 2 новых района со всеми must на поисковую персону: **нет** (5 из 7). У swim Walthamstow на грани, у downsizer проходит только Burgess Hill.
- **Отгрузка:** 47 приёмочных проверок прошли, 14 упали. 10 из 14 ждут #506 (не смёрджен), ещё 2 ждут перезагрузки данных (PIPR rents, Ofsted MI). Почему CK вырос: судья ценит данные по соседству (шум, flood, crime, tenure) и watch. Почему отрыв мал: 8 уверенных ошибок и первые шортлисты, которые не попадают в намерение пользователя (relocator, tech-dev, downsizer).

## 2. Таблица персон

| persona | судья CK+web (r3→r4) | судья web-only (r3→r4) | winner | wrong claims CK / web (уверенно неверных) | почему (одна строка) |
|---|---|---|---|---|---|
| relocator (Priya, аренда, Canary Wharf) | 8→8 | 8→8 | web-only | 1 (1) / 0 (0) | Оба точны по TfL и листингам. Первые два шортлиста CK мимо «lively» (Greenwich Peninsula, Beckton, Plaistow), commute расширен до 45. Web на сентябрьских ONS и с живыми районами Bermondsey и Bethnal Green. |
| article-reader (FTB £450k, статья) | 7→8 | 8→7 | close-knit+web | 1 (2) / 0 (1) | У CK door-to-door, шум, NO2, leasehold и surface water на каждый финалист, листинги против £/m². Но HPI за июль и crime по одному титулу противоречит сам себе. Web точнее по фактам, но доказательная база тоньше. |
| landlord (Martin, BTL) | 7→8 | 8→8 | tie | 0 (1) / 0 (1) | CK: HMO Article 4 на весь боро, tenure и flood по LSOA, SDLT с надбавкой. Web: продажи на той же улице по PPD, MoJ 27.1 недели, лицензия £950. По одной мелкой натяжке у каждого. |
| family-mover (Aisha & Dan, дом ≤£750k) | 6→7 | 8→6 | close-knit+web | 1 (1) / 0 (0) | Оба финалиста CK (Walthamstow South Grove, Woodford Wells) в регионе, TfL подтверждает 34–35 и 40–41 мин. Loughton у web в Essex. Но cut-off South Grove у CK за 2024 (0.925), хотя актуальные 0.38–0.39. |
| tech-dev (Marco, аренда, KX) | 7→7 | 8→8 | web-only | 0 (2) / 0 (0) | Web точен с первого ответа (Angel, Camden, все must). Первый шортлист CK на прямых пеших минутах, ошибка до 20 мин. Его лимит до зала ослаблен до 15 мин, в итоге Chalk Farm (13–16 мин, crime ×2). |
| tech-family-swim (бассейн 50m, дом ≤£1m) | 6→8 | 8→7 | close-knit+web | 0 (0) / 0 (0) | Ошибок нет ни у кого. У CK в финале нерелигиозные top-primary (Shaftesbury, South Grove) в нескольких сотнях метров и cut-off. Обе школы web католические, одна закрыта для некатоликов. Зато web нашёл сессии Gators. |
| downsizer (Linda, побережье/market town) | 8→6 | 7→7 | web-only | 1 (1) / 0 (0) | «GP в 770 м» у Littlehaven оказался клиникой психического здоровья, реальные GP в ~2 км. Листинги CK вне выбранных районов и без service charge £10–14k. Web проще, точен, с продажами в том же доме. |
| listing-check (Sam, два листинга) | 8→8 | 6→7 | close-knit+web | 0 (0) / 0 (1) | CK ответил на шум, surface water (11 из 14 домов), conservation, долю отказов, 10-летний HPI и cut-off. У web нет ни шума, ни flood, зато лучше £/sq ft по сделкам (156b). |
| **Среднее / итого** | **7.125→7.5** | **7.625→7.25** | **CK 4 : 3 web, 1 tie** | **4 (8) / 0 (3)** | |

## 3. Что Close Knit даёт сверх интернета

1. **Данные по соседству и по postcode там, где web даёт город или боро.**
   - listing-check: surface water High у 11 из 14 домов SE15 4QY, шум E17 (65.9 % домов ≥55 дБ, 20.2 % ≥65), 14 % в conservation area Lloyd Park, отказы по household-заявкам 23 % против 17 % по Лондону. У web по шуму и flood ничего.
   - article: на каждый финалист шум, NO2, доля leasehold и surface water. Судья: «gives the couple more to act on».
   - landlord: tenure по соседству (RM8/9/10 freehold, IG11 leasehold) и flood по LSOA (river/sea отдельно от surface water).
   - relocator: crime и состав правонарушений по соседству со ссылками police.uk. У web только borough-уровень с противоречащего себе агрегатора.
2. **Финалисты внутри брифа.**
   - family: оба финалиста в east/north-east London и проходят все must. Loughton у web в Essex и вне commute.
   - swim: `rank_schools` нашёл top-primary без религиозного отбора рядом с домами. Web вывел только католические школы.
3. **Продажи по адресу.** listing-check: `get_address_history` дал 162a £615k и 258a £537.5k, Rightmove подтвердил. Сводка WebSearch при этом ошиблась: £540k и £510k.
4. **Самопроверка по TfL через `verifyUrl`.** relocator и family открывали JourneyResults из ответа и выбрасывали районы, которые не проходят (Seven Kings, Chase & Crews Hill). Судья: «cross-checks its own model with TfL and drops areas that fail».
5. **Watch.** `build_watch_spec` дал готовый промпт у relocator, family, swim и listing-check. Web везде ответил, что фоновый поиск не умеет, и отправил к алертам порталов.
6. **Скорость.** Большинство вызовов идут 0.1–4 с, максимум 19.6 с. Web снова упирался в 403, 410, 429, бинарные PDF и страницы, которые рендерит JS.

## 4. Где интернет лучше или CK уверенно ошибается (с проверкой судьи)

**Уверенно неверное у CK (8, судья проверил):**

| персона | утверждение | что на самом деле | откуда ошибка |
|---|---|---|---|
| downsizer | Littlehaven: GP в 9–12 мин пешком, «surgery в ~770 м» | 78 Crawley Road — клиника Sussex Partnership (психическое здоровье), Holbrook и Park Surgery в ~1.3 мили | данные мест (категория gp) |
| tech-dev | первый ход: PureGym London Bridge в 2.9 мин, Elephant 4.8, Stockwell South 9.2 | 20–25 мин; на London Bridge, Elephant и Brixton PureGym нет вообще | `find_areas` (category+brand по прямой) |
| tech-dev | для Stockwell South Oval убран по 54 мин, взят Clapham (21) | ближайший реальный зал не проверен | `get_commute` (пешие минуты) |
| article | Walthamstow Central crime 77.5, потом 23.6 на 1,000; Ealing Broadway East 226.1, потом 30.9 | MSOA и LSOA под одним титулом | `get_area_overview` против `find_areas` |
| article | ONS Southwark flats «broadly unchanged» | август 2026: £467k, −2.9 % | HPI за июль в инструменте плюс пересказ ассистента |
| relocator | от Deptford Creekside до Cutty Sark DLR 9 мин пешком | TfL даёт 15, и чат сам пишет 15 в следующей реплике | вероятно, станция по прямой из overview |
| family | «таблиц South Grove за 2025–26 нет; реально в ~0.5 мили» | в брошюре WF 2027 (окт 2026) 0.388 (2025) и 0.38 (2026) | ассистент не нашёл свежий PDF |
| landlord | ONS-сверка цены MK «matches» | HPI terraced £273k против медианы £292.5k, разница 7 % | ассистент |

**Где web лучше:**
- **Свежий месяц.** ONS за сентябрь у relocator и tech-dev, HPI за август у article. CK отдавал август и июль (`m2-rent-fresh` FAIL).
- **Намерение с первого хода.** tech-dev: Angel и Camden верны с первого ответа. relocator: Bermondsey и Bethnal Green — живые районы, у CK сначала новостройки Docklands и Plaistow. downsizer: обычные 2-bed с лифтом, продажи в том же доме, ловушка lifetime lease.
- **Продажи на той же улице и £/sq ft по сделке.** landlord: Land Registry PPD по Barnmead и Chelmer. listing-check: 156b за £669/sq ft, которую CK пропустил.
- **Мелкие факты, которые решают.** swim: сессии Gators 05:30 на FGC и LAC. family: брошюра WF 2027 и срок подтверждения адреса 11 Feb. landlord: MoJ 27.1 недели и лицензия £950.
- **Проверяемость.** Судья не смог проверить 31 % утверждений CK и 15 % у web. Почти каждый вердикт «unverifiable» у CK звучит как «specialist small-area data».
- **Простота.** downsizer: судья пишет «heavy and technical for a non-technical 66-year-old» про CK и «plain, warm language» про web.

**Уверенные ошибки web, для честности:** Strone Road «offers over £450k» в таблице «под £450k» (article); Barnmead guide взят по нижней границе £350–375k (landlord); Harris Academy Peckham «Outstanding» без оговорки, что в отчёте 2025 общей оценки нет (listing).

## 5. Находки раунда 3: исправлено / осталось / хуже

| # | Находка r3 | Статус | Доказательство r4 |
|---|---|---|---|
| B1 | районы с проваленным must остаются в выдаче | **Осталось** | downsizer: GP в 46–84 мин на 2, 4 и 8 месте при must 15. Приёмка `B1-clear-fails-out` FAIL (Gosport, Folkestone, GP 48 мин); фикс в #506 |
| Blocker 429 | rate limit | **Осталось** | landlord 123 из 192 `get_area_overview`; relocator, article, family с бэкоффом по 15–30 с. Retry-After до helper не дошёл, класс для initialize в deferred |
| Verifiability | 34.6 % unverifiable | **Частично** | 30.7 %. TfL `verifyUrl` работает (relocator, family). У crime и school `verifyUrl` None на строках `find_areas` (`V-verify-urls` FAIL) |
| M1 | ранг не по standing | **Вернулось** | tech-dev: Downhills Park 85.0 (noise fit 0.64) выше Angel 72.8 с fit 1.0 по noise, budget и crime |
| M2 commute | модель против TfL | **Осталось, знак опять оптимистичный** | Seven Kings 38 против 43–45; Chase & Crews Hill 42 (est) против 76 у `get_commute`; Lea Bridge 19 против 48–52 (swim). Два диапазона в одном ответе у 4 персон |
| Highams Park / Greenwich DLR | wait на Overground, national-rail-mixed | **Частично** | `M2-highams-park` не упал. Deptford Creekside попал в финал с 28–34 мин (TfL 27–30), но routeType 'overground' на маршруте DLR |
| M3 | цены по типу и числу спален | **Осталось** | `M3-one-price` (Redbridge 012C 206k против 181k) и `M3-similar-one-price` (Lambeth 035C 450k против 378.5k) FAIL. swim: цены только 3-bed нет. landlord: «out» против «within» |
| M4/M5 | `assess_listing` от медианы | **Хуже** | article: floor area передана, но вердикт по медиане всех квартир; Sebert Rd «above-local +12.7 %», хотя £/m² ниже местного |
| Budget без must / within first | | **Осталось** | `M3-within-first` FAIL (Hackney 019F, Southwark 001A, Waltham Forest 025E), `B3-house-intent` FAIL. Фикс в #506 |
| M6 | `indie-cafes` при нуле | **Осталось** | relocator: share 0.143 и 0.667 при 0/0 и 0/1 внутри границы (E01034193, E01004059) |
| M7 | `find_similar_areas` 0 | **Частично** | article: результаты есть, но «matched on numbers only» (Mill Hill, Ruislip). `cheaper=true` → 0 в deferred |
| M8 | sub-region, имена советов | **Осталось** | family «Waltham Forest», landlord «Milton Keynes» отклонены; не больше 3 советов. `m8-borough-names` FAIL |
| M10 | flood по postcode | **Держится** | listing-check: SE15 4QY 11 из 14 High |
| M11 | места | **Частично, есть новое хуже** | Bognor GP исправлен (Maywood Surgery PASS). PureGym Seven Sisters 11.8 мин (`m11` FAIL). Новое: GP Littlehaven — клиника психического здоровья; Crystal Palace NSC без флага закрытия; LAC poolLengthM null |
| Пешие минуты | по прямой | **Хуже по масштабу** | tech-dev: `get_commute` walk против TfL walking: Hoxton 36 против 6, Gillespie Rd 9 против 21 |
| GP из одного источника | overview против commute | **Осталось** | downsizer: `find_areas` против `gp-walk`: Seaford 62.7 против 9.6, Bexhill East 10.9 против 37.8. В deferred |
| `assess_listing` outcode | нужен полный postcode | **Осталось** | у всех персон; relocator 5 из 6 листингов не проверены; `search_places` по улице postcode не отдаёт |
| Рента | borough-средняя, август | **Осталось** | relocator и tech-dev на августе при вышедшем сентябре (`m2-rent-fresh` FAIL); квартилей нет |
| Admissions-год | | **Регресс у ассистента** | family взял South Grove 2024 (0.925) при доступной брошюре 2027 с 0.38 (уверенная ошибка) |
| Клубы и сессии | | **Осталось** | swim: снова пропущен опубликованный таймтейбл Gators; у клубов и школ в `find_areas` нет имён |
| £/sq ft по сделке | | **Осталось** | listing: судья — «no £/sq ft for individual sales» |
| Ofsted без даты | | **Осталось** | family: South Grove с оценкой 2019, хотя инспекция была 21 May 2024 (`m16-ofsted-dated` FAIL, MI не перезагружены) |
| m5 | имена полей | **Осталось** | `priorities[].id` против `factor`, `query` против `q`, `near_stations` строками, `must_haves` списком, `criterion.id`. Schema leniency в deferred |
| Lnight | | **Осталось** | listing: нет ночного шума |
| Тайминги | | **Ок** | максимум 19.6 с; но `get_area_overview` 20,774 байта (`P1-13` FAIL) |

## 6. Баги инструментов (blocker → minor)

### Blocker

| tool | input | проблема | персоны |
|---|---|---|---|
| `find_areas` | boroughs Horsham/Mid Sussex/Tunbridge Wells, places gp+pharmacy must 15 мин walk | Районы с GP/аптекой в 46–84 мин (fit 0, quality unknown) стоят на 2, 4 и 8 месте как `unverified` | downsizer |
| MCP transport | ~10 вызовов за несколько минут; 192 `get_area_overview` подряд; 3 параллельных `find_similar_areas` | HTTP 429, Retry-After через helper не виден; landlord 123 из 192 | landlord, relocator, article, family |
| `search_places` / `find_areas` | Crystal Palace National Sports Centre как бассейн 50 m | Бассейн закрыт ~с 2020, флага закрытия нет (facilitiesVerified false, poolLengthM null). Весь первый шортлист построен на нём | swim |

### Major

| tool | input | проблема | персоны |
|---|---|---|---|
| `get_commute` | walk к PureGym: Hoxton S&E → E2 8GX, Stockwell South → SW9 6DE, Gillespie Road | Пешие минуты расходятся с TfL walking до 30 мин: 36 против 6, 54 мин на ~1.1 км, 9 против 21 | tech-dev |
| `find_areas` | `places[].any_of` с 31 пином PureGym; category gym + brand PureGym | `any_of` максимум 3; brand-категория по прямой ведёт к залам, которых нет: London Bridge 2.9 мин по оценке против 20 по маршруту | tech-dev |
| `find_areas` | noise importance 5 | Standing: Downhills Park 85.0 (noise fit 0.64) выше Angel 72.8 (fit 1.0 по noise, budget и crime) | tech-dev |
| `find_areas` против `get_commute` | uk:lsoa:E01001414 → Liverpool St, max 45; uk:lsoa:E01003766; uk:lsoa:E01004427 → LAC | Chase & Crews Hill 42 (est) против 76 (70–82); Seven Kings 38 (37–41) против TfL 43–45; Lea Bridge 19 (16–34) против 48–52 | family, swim |
| places data | uk:lsoa:E01031645 category gp | Ближайший «GP» в ~770 м — клиника Sussex Partnership, не GP-практика | downsizer |
| `find_areas` против `get_area_metric gp-walk` | uk:lsoa:E01021069, uk:lsoa:E01021128 | Seaford 62.7 против 9.6 мин; Bexhill East 10.9 против 37.8 (2,320 м в overview) | downsizer |
| `get_area_overview` против `find_areas` | uk:msoa:E02000910 против uk:lsoa:E01004447 | Crime 77.5 (54-й перцентиль) против 23.6 (4-й) под одним титулом «Walthamstow Central · E17»; Ealing 226.1 против 30.9. Отсюда уверенная ошибка | article |
| `assess_listing` | E7 0JH £390k 2b 69 m² flat; E7 0NG £400k 2b 72 m² | Вердикт по медиане цены всех квартир, хотя площадь передана; Sebert Rd «above +12.7 %» при £/m² ниже местной медианы | article |
| `find_areas` | uk:lad B&D, 3-bed house, max_budget 400000 | У всех районов score 0, affordability «out» по ballpark £418–449k, а в тех же строках typicalPrice £372–400k «within» | landlord |
| `rank_areas_by_metric` / `get_area_metric` | typical-price-* на уровне LAD | Цен по типу на уровне совета одним вызовом нет: 192 `get_area_overview` (что и вызвало 429); на LAD-уровне suppressed или area-not-found | landlord |
| data (acceptance) | `M3-one-price`, `M3-similar-one-price` | Redbridge 012C 206000 против 181000; Lambeth 035C 450000 в `find_similar_areas` против 378500 в overview | приёмка |

### Minor

| tool | input | проблема | персоны |
|---|---|---|---|
| `get_commute` | E01032834/E01033728 → Canary Wharf; E01003543 → Oxford Circus; Stockwell South → KX; E01020932 → East Croydon | Два диапазона в одном ответе (transit [26,31] против fact 18–39; 33–37 против 25–45 с example 46; 25–26 против 15–36 с example 39); у маршрута DLR routeType 'overground' | relocator, article, tech-dev, downsizer |
| `get_area_overview` | uk:lsoa:E01004446 | South Grove Outstanding (2019), хотя инспекция была 21 May 2024 | family |
| `get_area_overview` | uk:lad:E09000002 home.extend.article4Share | 1.4 % (только householder) при HMO Article 4 на весь боро | landlord |
| `get_area_overview` | uk:lsoa:E01033728 | crime.topTypes с anti-social-behaviour, хотя caveat говорит, что ASB из ставки исключён | relocator |
| `get_area_overview` | любой | 20,774 байта (`P1-13-overview-size` FAIL) | приёмка |
| `evaluate_custom_criterion` | preset indie-cafes, E01034193, E01004059 | share 0.143 и 0.667 при 0/0 и 0/1 в границе; caveat «null при <5» не срабатывает | relocator |
| `assess_listing` | postcode SE8; SE1 2EA; MK2 2LL | Нужен полный postcode; SE1 2EA титулуется как SE16; для South East caveat «next to London's» | relocator, landlord, все |
| `search_places` | Walsh's Manor MK14; Leylands Road Burgess Hill; St Marys Road Burgess Hill; WC1X 8RW | Улица без postcode; town-mismatch; unknown-postcode | landlord, downsizer, tech-dev |
| `find_areas` | boroughs ['Waltham Forest'], ['Milton Keynes']; near_stations 6 строк; ranges census-accommodation-flat | Имена отклоняются, только `uk:lad` и не больше 3; near_stations до 3 объектов; «mostly houses» не задать | family, landlord, relocator |
| `find_areas` | place East Croydon lat 51.3749 lon −0.0926 transit | «not scored (no data)» у половины районов, считается как половина fit | downsizer |
| `find_areas` / `search_places` | sports_club swimming; top_school 100; swimming clubs по имени | Минуты без имени клуба или школы; клубы no-match | swim |
| `find_areas` | supermarket brand Waitrose/M&S | coverage-gap: ближайший в 40–63 мин (N15/E8), вероятно пробел OSM | tech-dev |
| schema | `priorities.criterion/id`, `search_areas{query}`, `build_watch_spec must_haves[]`, `evaluate_custom_criterion` без `criterion.id` | Ошибки валидации; схема в helper обрезана на 1,500 символов | relocator, tech-dev, swim, listing, landlord |
| `get_rent_levels` / HPI | uk:lsoa:E01004394; HPI Southwark | Рента за август при вышедшем сентябре (`m2-rent-fresh` FAIL); HPI за июль при вышедшем августе | relocator, tech-dev, article |
| `rank_schools` | near E01004460 primary | Без cut-off; расстояние от центроида LSOA; 2 школы без оценки не названы | listing |
| noise | Lden | Нет Lnight | listing |

## 7. Следующий раунд

1. **Смёрджить #506 и перезагрузить данные до r5.** Это закроет 10 из 14 упавших проверок: `B1-clear-fails-out`, `M3-within-first`, `M3-one-price`, `M3-similar-one-price`, `B3-house-intent`, `B2-coverage-gap`, `V-labels`, `V-verify-urls`, `m8-borough-names`. Перезагрузка PIPR rents (сентябрь) и Ofsted MI (30 Sep) закроет `m2-rent-fresh` и `m16-ofsted-dated`. Приёмка: на cold не больше 2 FAIL, `P1-13` ≤ 16 KB.
2. **Включить `CLOSE_KNIT_LIVE_TFL` в проде** (владелец сказал да 2026-10-30; строка Geomni отгружена в #509, но `L-live-musts` пропущен). Прогнать `persona_checks.py --cold --golden --live` и день следить за 429 от TfL. Тем же адаптером считать пешие минуты для must по месту (TfL walking), а не по прямой. Приёмка: tech-dev KX ≤ 25 и PureGym ≤ 12 — все must `measured`; Seven Kings и Chase & Crews Hill не в списке; Lea Bridge не в списке LAC ≤ 30.
3. **Места: статус, тип и один источник.** Флаг закрытия и длина бассейна (Crystal Palace closed, LAC 50 m); GP только из NHS ODS GP practices (Littlehaven E01031645 → Holbrook ~2 км); override-таблица PureGym (Seven Sisters ≤ 10 мин); один расчёт GP для `find_areas`, `get_area_metric gp-walk`, overview и `get_commute`. Приёмки — входы из раздела 6.
4. **Rate limit под паттерн landlord.** Класс для initialize и Retry-After, видимый клиенту. Цена по типу на уровне LAD через `rank_areas_by_metric` или batch, чтобы yield по 96 советам занимал меньше 10 вызовов, а не 192. Приёмка: 200 вызовов подряд и 20 параллельных без 429.
5. **Один район: одна география, одна цена, один ранг.** Один титул не делят MSOA и LSOA (crime у article). `assess_listing` при переданной площади судит по £/m², с учётом спален. Standing согласован с fit (Downhills против Angel). HPI берётся за последний вышедший месяц. Новые приёмки: `M1-standing-fits` (tech-dev, noise 5), `M3-floor-area-verdict` (E7 0NG).
6. **Первый шортлист под намерение, с замером.** Судья считает must-pass первого шортлиста и «в духе брифа» по каждой персоне. Приёмки из реплик r4: relocator-ход 2 не даёт районов с ≤ 2 indie-кафе; tech-dev-ход 1 по проверенным минутам; downsizer-ход 1 без Bexhill East. Цель ≥ 90 %.
7. **Проверяемость и правила skill.** `verifyUrl` для crime, school и price на строках `find_areas`. В playbook добавить три правила. Cut-off называть с годом и сначала искать последнюю брошюру совета (ошибка family). Пешие минуты не называть без маршрута. У retirement-листинга пересказывать service charge. Цель: unverifiable < 25 %, wrong ≤ 3 %.
8. **Протокол.** Реплики, слепой судья и KPI оставить. Судье добавить колонку «источник ошибки: tool / ассистент» и явный must-pass первого шортлиста. Цель r5: ноль уверенных ошибок из данных инструмента, CK ≥ 7.75 и отрыв ≥ +0.5 (сейчас +0.25).
