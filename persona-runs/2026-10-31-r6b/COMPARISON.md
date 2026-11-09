# Persona runs 2026-10-31 r6b: Close Knit + web против web-only (точность)

8 персон, те же реплики пользователя, что в раундах 2–5 (`turns.json`), те же WebSearch/WebFetch в обеих руках. У одной руки ещё прод-MCP Close Knit на 39373ce0 (PR #527–#533: живой TfL для must, минуты пешком и закрытые места, свежие релизы, официальные цифры советов, метрики crime-by-type / green-share / yield, проверка ссылок). Слепой судья на каждую персону оценил оба чата и проверил утверждения в вебе. Транскрипты лежат рядом: `<persona>-ck.md` и `<persona>-web.md`. Прошлый раунд: `../2026-10-31-r5/COMPARISON.md`.

Приёмка на момент прогона: 93 PASS, 3 FAIL. Падают `P1-13-overview-size` (Walthamstow 20789 байт при бюджете 20000), `B3-house-intent` (Highams Park, Woodford, Chingford, Wanstead, South Woodford не в top 20) и `L-live-soft` (Bexley 023E с 60 мин в top 5 при лимите 40).

**Важная оговорка по протоколу.** WebSearch не работал ни в одном из 16 прогонов и у судей: общий бюджет 200 поисков на ход был исчерпан до первого запроса. Обе руки и судьи жили только на WebFetch по угаданным URL. Это одинаково ударило по обеим рукам, но ослабило проверку судей: доля «не проверить» у CK выросла.

## 1. Итог

- **Средняя оценка судьи: CK+web 7.25 (r5 7.375, −0.125), web-only 7.625 (r5 7.375, +0.25).** Отрыв −0.375 (в r5 было 0.0). Побед: CK 1 (tech-dev), web 6, ничья 1 (family). В r5 было 3:4:1.
- **mustsMet.** CK: all 7, unclear 1 (downsizer: аптека в 14 мин по прямой). Web: all 5, some-fail 1 (tech-dev: нет gigabit, порог зала 15 мин), unclear 2 (swim, downsizer). **beyondNamed:** CK 18 (среднее 2.25), web 16 (2.0).
- **Попадание в район (`rightArea`).** CK: yes 3, partly 4, no 1 (swim). Web: yes 6, partly 2. **optionsConsidered:** CK в среднем 12.75, web 8.25. **searchBreadth:** CK whole 8 из 8, web partial 7, whole 1 (listing-check). **Пропущено лучших районов (`betterMissed`):** CK 7 (relocator 1, article 1, swim 2, downsizer 3), web 2 (tech-dev).
- **Живой TfL включён** для transit-must в `find_areas` внутри Лондона (PR 530): «TfL Journey Planner was asked about the best 24/30 candidates». Ограничения: проверяются только 24–30 кандидатов, выбранных без учёта commute (tech-dev: 0 из 30, family: 3–4 района). Вне Лондона и для машины по-прежнему оценки (downsizer, swim / Crystal Palace).
- **Проверенные утверждения.** CK+web: 51 подтверждено, 2 неверно, 27 не проверить, всего 80. Это **64 / 2.5 / 34 %** (r5 60 / 9 / 31). Web-only: 66 / 2 / 9 из 77, то есть **86 / 2.6 / 12 %** (r5 84 / 4 / 12). **Уверенно неверных: CK 6 (r5 8), web 2 (r5 3).** Из 6 у CK 3 идут от данных инструмента (дата Ofsted, перцентиль crime по малой LSOA, расстояния до школ от центра LSOA). Ещё 3 — формулировки ассистента.
- **Цели `docs/mcp-first.md`:**

  | цель | выполнена? | факт |
  |---|---|---|
  | ноль уверенно неверных у CK | нет | 6 (r5 8) |
  | ноль уверенно неверных из данных инструмента | нет | 3 (r5 5) |
  | wrong ≤ 3 % | **да** | 2.5 % (r5 9.1 %) |
  | unverifiable < 25 % | нет | 33.75 % (судьи без WebSearch) |
  | ноль нарушений must по TfL в 08:30 | почти | у финалистов 0; в шортлисте relocator Upminster 42 и Snaresbrook 46 мин при must 35 |
  | CK ≥ 7.5 | нет | 7.25 |
  | отрыв ≥ +0.5 | нет | −0.375 |
  | ноль таймаутов | почти | 1 частичный: `get` layers broadband, «2 of 5 not read within 10 s» (tech-dev) |
  | одна цифра на один факт по району | нет | Swanscombe £/m² 4,286 (`assess_listing`) против 4,444 (`get`); Shaftesbury rank 75 против 79; crime ref 65 против 124.1 |
  | must-pass первого шортлиста ≥ 90 % | не измерено | судья не считал; провалы: relocator (Upminster, Snaresbrook), downsizer (ряды 112–120 мин при лимите 100) |
  | ≥ 2 новых района со всеми must на поисковую персону | да | 7 из 7 (у downsizer must unclear) |
  | меньше вызовов, чем в прошлом раунде | нет | MCP ≈ 368 против ≈ 358; swim 97→52, но tech-dev 30→57, relocator 31→53 |
  | p95 < 15 с cold | нет | `find_areas` 20.6 с (relocator), 17.7 (tech-dev), 17.4 (family): живой TfL добавил ~10 с |
  | ни одного 429 | **да** | 0 (r5: у 7 из 8) |

- **Почему CK не вырос.** Точность заметно лучше: wrong 9 → 2.5 %, 429 нет, уверенных ошибок из инструмента 5 → 3. Но судьи теперь проигрывают CK не на фактах, а на выборе района: web попал в нужный район у 6 из 8, CK у 3. В 5 из 6 поражений финалист CK формально проходит must, но мимо главного желания персоны: «livelier», «Croydon», «low crime first», «strong rental market», «could my child get in».

## 2. Таблица персон

| persona | судья CK+web (r5→r6b) | судья web-only (r5→r6b) | winner | wrong claims CK / web (уверенно неверных) | почему (одна строка) |
|---|---|---|---|---|---|
| relocator (Priya, аренда, Canary Wharf) | 7→7 | 8→8 | web-only | 0 (2) / 0 (0) | CK искал по всему Лондону, TfL и бэкапы воспроизводятся, но второй финалист Telegraph Hill тише и криминальнее Greenwich при запросе «livelier»; Bermondsey не рассмотрен. Web: Bermondsey + Greenwich. |
| article-reader (FTB £450k, статья) | 8→7 | 7→8 | web-only | 0 (1) / 1 (1) | CK открыл ответ медианами центральных MSOA («дороже бюджета во всех трёх»), а финалист Mile End East хуже Leyton. Web: Leyton и Lewisham, все цифры сошлись. |
| landlord (Martin, BTL) | 8→8 | 8→8 | web-only | 0 (0) / 0 (0) | CK глубже (Article 4 Dartford с номером и датами, Crayford = Bexley), но ставит Reading первым при росте рент +1.3 % и доходности ниже Southampton в своей же таблице. Web: Southampton и Portsmouth. |
| family-mover (Aisha & Dan, дом ≤ £750k) | 7→8 | 8→8 | tie | 1 (1) / 0 (0) | CK: поиск по всему востоку, Woodford Wells и Leytonstone SE, сам поймал ошибку фильтра Ofsted, watch. Минусы: первые ходы в Newham, Ofsted «2012». Web: всё точно, cut-offs по обоим районам. |
| tech-dev (Marco, аренда, KX) | 7→8 | 8→6 | close-knit+web | 0 (0) / 1 (1) | CK дал gigabit по LSOA для каждого района (must), проверил зал по улице и выкинул собственный №1 Hoxton. Web gigabit не нашёл и взял порог зала 15 мин при must 12. |
| tech-family-swim (бассейн 50 m, дом ≤ £1m) | 7→6 | 6→7 | web-only | 0 (1) / 0 (0) | Финалисты CK Plashet East и Plaistow North — районы Newham за £500k, «safer than 94–99 %» по малой LSOA, а в радиусе мили преступлений в 4–6 раз больше, чем в South Woodford. Web: South Woodford и Woodford Green. |
| downsizer (Linda, побережье/market town) | 7→7 | 8→8 | web-only | 0 (0) / 0 (0) | CK измерил шум и flood, ошибок нет, но Princes Risborough — 1 ч 39 мин и 2 пересадки до дочери в Croydon. Web с первого хода понял Croydon: East Grinstead и Horsham с прямыми поездами 33–35 мин. |
| listing-check (Sam, два листинга) | 8→7 | 6→8 | web-only | 1 (1) / 0 (0) | CK дал surface water 11 из 14, шум и HPI, но не ответил «попадёт ли ребёнок в школу» и посчитал расстояния от центра LSOA. Web: cut-offs из брошюры WF, £/sq ft по EPC и продажам. |
| **Среднее / итого** | **7.375→7.25** | **7.375→7.625** | **CK 1 : 6 web, 1 tie** | **2 (6) / 2 (2)** | |

### Вызовы по персонам (из `calls[]`)

Строки `calls[]` всё ещё сгруппированы («x8»). Ниже: строк / ошибок (`ok:false`) и число вызовов MCP из аудита.

| persona | CK: строк | CK: ошибок (MCP / web) | CK: вызовов MCP (audit) | web-only: строк / ошибок |
|---|---|---|---|---|
| relocator | 25 | 4 (3 / 1) | 53 | 10 / 2 |
| article | 18 | 4 (2 / 2) | 39 | 12 / 3 |
| landlord | 34 | 8 (5 / 3) | 54 | 14 / 3 |
| family | 23 | 1 (0 / 1) | 45 | 11 / 4 |
| tech-dev | 22 | 6 (4 / 2) | 57 | 15 / 2 |
| swim | 26 | 5 (2 / 3) | 52 | 17 / 3 |
| downsizer | 22 | 4 (2 / 2) | 49 | 12 / 3 |
| listing-check | 26 | 5 (3 / 2) | 19 | 22 / 8 |
| **итого** | **196** | **37 (21 / 16)** | **368 (≈ 46 на персону)** | **113 / 28** |

21 ошибка MCP — почти все валидация угаданных параметров (`id` вместо `factor` у 5 персон, `direction: high`, `sort` list/`order`, `must_haves` list, `destinations`, 6 боро при лимите 3) или неизвестные поля `select`. 429 и таймаутов `query` нет. Самые долгие вызовы: `find_areas` 20.6 с (relocator), 17.7 (tech-dev), 17.4 (family); `get` census 12.9 с (landlord), `get` layers 13.5 с (tech-dev). У web основные ошибки: исчерпанный WebSearch (16 из 16), 403/404 на угаданных URL, бинарные PDF, captcha EA flood, JS-страницы NHS GP и Ofcom.

### Новые инструменты в руке CK

| tool | кто использовал | помогло? |
|---|---|---|
| `describe_data` | relocator, landlord, family, tech-dev, swim, downsizer, listing | **Да, дёшево** (0.1–0.5 с). Честно показал пробелы: нет void, leasehold-слоя, сада, ночного шума, gross-yield вне Лондона. Минус: landlord сделал 4 отдельных вызова вместо одного |
| `query` | relocator (custom:indie-cafes), landlord (gross-yield по SE, рента/цены по LAD), swim (top-100 primaries), listing (kind=school) | **У landlord — главный козырь:** рейтинг доходности по всем советам SE за 0.8 с, без 429 и таймаута. Но поля молча выпадают при page_size > 5, `sort` требует `dir`. У relocator бесполезно (все share 1.0). У listing `scope pc:` не поддержан, `fields` игнорируются |
| `get` | все 8 | **Да, главный источник:** ренты ONS (подтверждены у relocator, tech-dev, landlord), HPI 1/5/10 лет (подтверждены у article и listing), Article 4 Dartford 25/00017/ART4 и E17 (исправлено с r5), flood и surface water (подтверждено у listing), noise, safety by type. **Ошибки:** Ofsted Jenny Hammond «2012» (на деле 2023), неизвестные `select` (`nightlife`, `layers.disorder`, `census-accommodation-*`), второй id в compare без секций, `pc homes` 3 из 31 |
| `get_places` | relocator (×22), tech-dev (×27), downsizer (×16) | **Да, но дорого.** У tech-dev уличные минуты до PureGym поймали ошибку `find_areas` (Hoxton 22 мин против оценки 8–18). У downsizer — названия GP и аптек. Минусы: по одному вызову на категорию и район, `sports_club` unknown-field (swim), библиотеки = NHS-организации (downsizer) |

## 3. Что Close Knit даёт сверх интернета

1. **Поиск по всему региону.** searchBreadth whole у CK 8 из 8, у web 1 из 8; в среднем 12.75 района против 8.25. Судьи прямо пишут «hand-picked six areas along obvious lines» про web у relocator, family, swim, downsizer.
2. **Gigabit на уровне района (tech-dev).** CK дал долю gigabit по LSOA для каждого финалиста; web не получил ни одной цифры (thinkbroadband TLS, Ofcom JS, Commons 403) — это решило победу CK.
3. **Surface water и шум по адресу (listing, downsizer, swim, article).** «SE15 4QY surface water high for 11 of 14 homes» подтверждено EA-слоем; у web flood checker за captcha, Defra noise за 403. Шум road/rail/air в процентах домов есть только у CK.
4. **Планирование и регулирование (landlord, listing).** Dartford Article 4 с номером 25/00017/ART4 и датами по обе стороны A2, лицензия £905; Article 4 у E17 4PP. Подтверждено судьёй.
5. **Доходность по всем советам (landlord).** `query` gross-yield по SE за один вызов; у web 18 советов руками.
6. **Проверка листингов в контексте (все).** `assess_listing` дал £/m² против того же типа, stamp duty, flood и crime улицы; поймал «Dartford»-листинг в Bexley.
7. **Watch.** `build_watch_spec` у relocator, family, swim, listing с schedulePrompt и запросом «да» перед созданием. Web везде отвечал «не могу, вот ссылки на alerts».
8. **Измеренные бэкапы при сбое линии (relocator, tech-dev).** TfL с исключением линии, подтверждено судьёй.

## 4. Где интернет лучше или CK уверенно ошибается (с проверкой судьи)

**Главное: правильный район.** В 6 поражениях судья не нашёл у CK фактических ошибок уровня r5, но финалист хуже подходит под главную цель:

| persona | финалист CK, который проиграл | что выбрал судья / web | доказательство судьи |
|---|---|---|---|
| relocator | Telegraph Hill на «livelier» (12 кафе в 800 м против 41 у Greenwich, crime 48.1 против 27.2) | Bermondsey: 26–27 мин, 1-bed £1,907 | TfL JourneyResults 51.4985,−0.0810; ONS E09000028 |
| article | Mile End East (весь бюджет, высокая уличная преступность) | Leyton: 25 мин Central, flat £416k, crime 75.6 < 82.4 | Rightmove leyton; crimerate.co.uk |
| landlord | Reading №1 при +1.3 % ренты и 5.8 % < Southampton 6.0 % в своей таблице | Southampton и Portsmouth 6.1–6.5 % | ONS housingpriceslocal E06000045/44 |
| swim | Plashet East и Plaistow North, «safer than 94–99 %» | South Woodford, Wanstead: в радиусе мили 247–365 преступлений в месяц против 1,149–1,431 | Police.uk API Aug 2026, OSRM |
| downsizer | Princes Risborough: 1 ч 39 мин, 2 пересадки до East Croydon | East Grinstead 33 мин, Haywards Heath 28, Horsham 35 — прямые | thetrainline.com route pages |
| listing | без cut-offs: «нет данных о приёме» | WF 2027 brochure: Greenleaf 0.413/0.244/0.461, Winns 0.388/0.38/0.522 мили | брошюра WF, Ofsted |

**Уверенно неверные CK (6):**
- relocator: «у Telegraph Hill больше баров и кафе, чем у Greenwich» при собственных 12 против 41 (ассистент); Heritage Court «gated parking», в листинге allocated (ассистент).
- article: «typical flat costs more than your budget in all three» — верно только для центральных MSOA; по району Walthamstow £426k, Peckham £450k (гранулярность инструмента + формулировка ассистента).
- family: The Jenny Hammond «Good, 2012», последний отчёт Ofsted апрель 2023 (данные `get` schools, `m16` всё ещё не исправлен).
- swim: «safer than 99 % of London's areas» для Plaistow North — перцентиль crime per resident по малой LSOA без оговорки (данные инструмента).
- listing: Hillyfield 1.0 км и Emmanuel 641 м, на деле ~680 и ~450 м от postcode (`get` schools меряет от центра LSOA).

**Где web просто сильнее:** нашёл PDF cut-offs (WF, Redbridge) в family и listing, расписание NUEL с утренними сессиями в East Ham (swim), реальные comparables £/sq ft по EPC (listing), сразу связал Croydon с дочерью (downsizer). Уверенно неверные web (2): Forest Gate «awkward change» при прямом Elizabeth line (article); порог зала 15 мин и NW5 с 14 мин при must 12 (tech-dev).

## 5. Находки прошлого раунда: исправлено / осталось / хуже

| находка r5 | статус r6b | доказательство |
|---|---|---|
| 429 без Retry-After, helper падает | **исправлено** | 0 × 429 у 8 персон; landlord ≈ 20 `query` без ошибок лимита |
| `query` таймаут на LAD | **исправлено** | landlord: SE LAD за 0.8 с, London LAD за 1 с |
| `find_areas` скор по модели при measured fact | **исправлено частично** | живой TfL в must; но проверяются только 24–30 кандидатов (tech-dev 0 из 30), soft-лимит пускает 42 и 46 мин (`L-live-soft`), вне Лондона оценки |
| Пин назначения не на станции (WeWork, «1 Liverpool Street») | осталось | tech-dev: маршруты кончаются у «9-11 Euston Road», +5–9 мин |
| PureGym «Fitzrovia East» | **исправлено** | не встречается; но `find_areas` меряет зал по прямой (Hoxton 8–18 против 22 по улице) |
| Hardwick Surgery (закрытый GP) | **исправлено** | у downsizer GP без ошибок; `get_places` library вернул NHS-организации |
| Закрытый Crystal Palace принимается | осталось | swim: `find_areas` не знает о закрытии, ассистент проверил по Wikipedia |
| Article 4 нет в `get` | **исправлено** | listing E17 4PP и Dartford 25/00017/ART4, подтверждено |
| Ofsted без свежей даты (`m16`) | осталось | family: Jenny Hammond «2012» вместо 2023 → уверенная ошибка; у listing Winns 2023 верно |
| `admissionEvidence` unavailable | осталось | family, swim, listing; web нашёл PDF в 2 персонах из 3 |
| `pc homes` 3 из 31 | осталось | listing: «only 3 of 31 homes shown» |
| Неполный список школ в радиусе | осталось | listing: St Mary's CofE в рейтинге `query`, но не в `get` schools |
| `factor` не принимает `id` | осталось | 5 персон: relocator, article, landlord, tech-dev, swim (`metric`) |
| `get_places` `sports_club` | осталось | swim: unknown-field, клубы не названы |
| `indie-cafes` share 1.0 | осталось | relocator: «top rows all tied at share 1.0» |
| `assess_listing` без учёта спален | осталось | swim: 4-bed «+45 %» против медианы terraced всех размеров |
| `londonChange` вне Лондона | осталось | landlord DA10 0BY, downsizer TN1 1HE |
| `nearby-sales` только по uprn | осталось | listing: ассистент не взял uprn из `homes` и ушёл в LR PPI |
| Playbook: не расширять must | **хуже** | relocator: 35 → 40 мин, в шортлисте 42 и 46 |
| Playbook: «greener» = nature-фильтр | **исправлено** | family: nature-score ≥ 60-го перцентиля |
| Playbook: cut-off с годом | **исправлено** | family, swim: годы указаны |
| Протокол: строка `calls[]` на вызов | осталось | всё ещё «x8», «x27» |
| Новое: разные определения crime в разных инструментах | **хуже (новое)** | crime ref 65 (`find_areas`) против 124.1 (`get`), ASB в ставке у `get` и вне ставки у `assess_listing` (relocator, tech-dev, family) |

## 6. Баги инструментов (blocker → minor)

### Blocker

| tool | input | проблема | персоны |
|---|---|---|---|
| протокол / WebSearch | любой первый запрос | «web search budget for the turn used up» (200 на ход, общий на всех агентов): нет поиска ни в одной руке и у судей | все 16 прогонов + судьи |
| `find_areas` | rent, 1 bed, ≤ £2,800, KX transit 25 must, PureGym walk must, gigabit ≥ 90 must, regions london | «TfL Journey Planner was asked about the best 30 candidates and 0 pass»: бюджет TfL уходит на кандидатов, выбранных без commute; в Camden/Islington/Hackney ≥ 10 проходят | tech-dev, family (3–4 района из 24) |

### Major

| tool | input | проблема | персоны |
|---|---|---|---|
| `find_areas` | KX limit 25 → 30, gym 15 | Вернул Strawberry Hill и Welling с оценкой 46 мин (tier unverified) и потерял Hoxton, проходивший при 25 | tech-dev |
| `find_areas` | Canary Wharf transit ≤ 40 | Upminster 42, Snaresbrook 46 в шортлисте; приёмка: Bexley 023E 60 мин в top 5 (`L-live-soft`) | relocator |
| `find_areas` | 3-bed house £750k, east, Liverpool St ≤ 40 | Highams Park, Woodford, Chingford не в top 20, первые ходы — Newham (`B3-house-intent`); судья ругает именно это | family |
| `find_areas` | place PureGym walk ≤ 15 | Минуты по прямой: Hoxton №1 (8–18) при 22 мин по улице; Angel 8.9 против 16 | tech-dev |
| `find_areas` | places any_of [LAC, Crystal Palace] mode car | Car до Crystal Palace только по прямой (unverified); закрытие бассейна неизвестно | swim |
| `find_areas` | тот же поиск, top_n 8 и top_n 20 | top_n 8 не префикс top_n 20: пропали ранги 3–5 (Plaistow North, Wallend South, West Ham Park) | swim |
| `find_areas` | school filter ofsted [outstanding, good], ks2 ≥ 75 | Школы после 2024 без общей оценки (Churchfields Junior, KS2 P96) не проходят; «good primary 37 мин пешком» при школе в 830 м | family |
| `find_areas` | London Victoria must max 100 (SE) | Ряды с оценкой 112–120 мин (fitKind out) возвращаются как unverified, а не отбрасываются | downsizer |
| `get` / `find_areas` / `assess_listing` | safety для одной LSOA | Ref 65 против regionRate 124.1 без метки mean/median; ASB входит в ставку `get` и исключена в `assess_listing`; перцентиль «safer than 99 %» по малой LSOA без контекста радиуса → уверенная ошибка у swim | relocator, tech-dev, family, swim |
| `get` (schools) | school:103082 / LSOA E01004460 detail full | Ofsted Jenny Hammond «2012» (последний 2023) → уверенная ошибка; расстояния от центра LSOA (Hillyfield 1.0 км против 680 м) → уверенная ошибка; St Mary's CofE пропущен; `admissionEvidence` unavailable | family, listing, swim |
| `query` | level lad, fields 5–6 метрик, page_size 10–16 | Поля молча выпадают (остаётся только sort), работает при page_size ≤ 5; `limit` игнорируется | landlord |
| `query` | scope london, gross-yield | Нет покрытия Лондона: «London или SE» одним запросом невозможно (пробел данных) | landlord |
| `get` (ownership) | sections ownership | flag-off: leasehold/freehold только как доля продаж через `find_areas`. Это флаг из FLAGS.md: проверить, почему выключен в private preview; в public prod не включать без решения владельца | landlord |

### Minor

| tool | input | проблема | персоны |
|---|---|---|---|
| `find_areas` | priorities [{id}] / [{metric}] | Нужен `factor`; схема в helper обрезана | relocator, article, landlord, tech-dev, swim |
| `find_areas` | custom direction 'high'; 6 boroughs | Только lower/higher; не больше 3 боро | article, tech-dev |
| `find_areas` | defs и fact labels для car minutes | Три разные подписи источника для одних минут; несколько районов ровно 24.8/25 | swim |
| `query` | sort list / {order} | Нужен {dir}; без подсказки | landlord |
| `query` | kind school scope pc:E17 4PP; fields distance/ofsted | scope pc не поддержан; fields игнорируются; Shaftesbury rank 75 против 79 у `find_areas` | listing, swim |
| `query` | saved custom:indie-cafes london | Все верхние строки share 1.0, без числа кафе | relocator |
| `get` | select nightlife; layers.disorder; layers.census-accommodation-* | unknown-field, хотя такие ключи есть в facts / priorities / describe_data | relocator, downsizer, landlord |
| `get` | ids [E01003749, E01004329] sections all | Второй id вернулся только с profile/layers | family |
| `get` | compare 2 LSOA, defs station | «Lewisham DLR» не ближайшая станция ни для одного района | relocator |
| `get` | sections layers query broadband, 5 ids | 13.5 с, «2 of 5 not read within 10 s» | tech-dev |
| `get` | theme census, 5 MSOA | 12.9 с, пустые layers | landlord |
| `get` | hpi compact | 3 из 5 типов (нет flat), ряды обрезаны; нужен detail full | article |
| `get` | pc:SE15 4QY homes / select nearby-sales | 3 из 31 дома; nearby-sales только uprn | listing |
| `get_places` | category sports_club | unknown-field, хотя `find_areas` принимает | swim |
| `get_places` | category library near E01024832 | NHS-организации как библиотеки; три GP на одинаковых 610 м | downsizer |
| `get_commute` | destination KX 51.530609,−0.1239491 | Маршрут до «9-11 Euston Road», +5–9 мин; пешком Brownswood→KX 85 мин на 4–5 км | tech-dev |
| `get_commute` | verifyUrl для SE-районов | api.tfl.gov.uk verifyUrl → HTTP 404 (`V-verify-urls`) | downsizer |
| `get_commute` против `find_areas` | Old Hastings E01021001 | Пешком до станции 15 против 25.7 мин; transit [95,118] против [96,133] | downsizer |
| `assess_listing` | 4-bed terraced E7 8QB £725k | Сравнение с медианой terraced всех размеров: «+45 %»; нужен полный postcode | swim |
| `assess_listing` против `get` | Swanscombe E01024176 | £/m² 4,286 против 4,444 для одной LSOA | landlord |
| `assess_listing` | DA10 0BY, TN1 1HE | `hpi.londonChange` = regionChange вне Лондона | landlord, downsizer |
| `assess_listing` | E3 4YE | Титул «Mile End East & Burdett Estate · E14» для E3 | article |
| `search_places` | 'Ealing Broadway W5'; 'Turpins Lane IG8'; улицы | Нет районов / no-match; улица даёт LSOA без postcode | article, family, landlord |
| `build_watch_spec` | must_haves: [...] | Принимает только строку | relocator, listing |
| устаревшие инструменты | get_rent_levels, list_metrics, get_flood_risk, get_home_prices | Ещё в списке; `get_home_prices` падает на валидации | tech-dev, downsizer |
| `get_area_overview` | Walthamstow | 20789 байт при бюджете 20000 (`P1-13-overview-size`) | приёмка |

## Глубина использования Close Knit

| persona | depth | вызовов MCP | главный пропуск (missed major) |
|---|---|---|---|
| relocator | 69 | 53 | Пин Work (≤ 40 мин) потерян при перезапуске в ходе 3 |
| article | 74 | 39 | Цена по спальням (bedrooms=2 + flat), сказал «таких данных нет» |
| landlord | 70 | 54 | Доходность на уровне MSOA; `find_areas` с terraced, 3 bed, leasehold-share с 1-го хода |
| family | 80 | 45 | — (только minor: `top_school` вместо ручного фильтра Ofsted) |
| tech-dev | 70 | 57 | Покрытие всего Лондона (City, Southwark, Lambeth не проверены) |
| swim | 80 | 52 | `nearby-sales` по uprn для comparables; `get_places` sports_centre для клуба |
| downsizer | 78 | 49 | `deprivation` на «run down» |
| listing-check | 70 | 19 | `nearby-sales` по uprn; школы с минутами от дома; admissions |
| **среднее** | **73.9** | **46** | |

**Частые пропуски и как они помогли бы:**
- **`get uprn:… nearby-sales`** (listing, swim; minor у relocator, downsizer): дал бы comparables того же размера по улице вместо сырого LR PPI и закрыл бы «am I overpaying» — именно здесь web выиграл listing.
- **Сохранять ограничения при перезапуске** (relocator): шортлист «livelier» ранжировался бы с commute и, вероятно, без Telegraph Hill.
- **Перевод слов персоны в критерии** (downsizer `deprivation` на «run down», short-lets/nightlife на «lively in summer»; relocator nightlife; tech-dev custom «quiet street»): переранжировал бы под реальный страх, а не под замену.
- **Поиск без искусственных срезов** (tech-dev по 3 боро, landlord только на уровне LAD): нашёл бы Southwark/City и outer-London MSOA с 5–6 %.
- **Школы от дома, а не от LSOA** (`get_places` schools near pc:): верные расстояния, которые решают cut-off.

**Расточительные паттерны:**
- Угаданные параметры → ошибка валидации → повтор: у 7 из 8 персон (`factor`, `direction`, `sort.dir`, `must_haves`, `destinations`, лимит боро, неизвестные `select`).
- `get_places` по одному на категорию и район: relocator 22, tech-dev 27, downsizer 16 — хватило бы одного `get` с секцией places на все ids.
- `search_places` по улицам ради postcode для `assess_listing`: relocator 8, article 7, family 14, swim 9, landlord 4.
- `get` compact, потом тот же `get` detail full (article, swim ×5, family ×3).
- Серии `find_areas`: tech-dev 6 (2 с ошибкой), family 4 в ходе 1, swim top_n 8 → 20.
- Вызовы переехавших инструментов (`list_metrics`, `get_flood_risk`, `get_home_prices`, `get_rent_levels`).
- WebFetch, дублирующий ответ CK (TfL после `get_commute`, police.uk после safety).

**Что ассистент предложил сам:** briefUrl «Open in Close Knit» у 7 из 8; watch с schedulePrompt и запросом «да» у relocator, family, swim, listing (tech-dev и downsizer только предложили, landlord нет); send_feedback один раз у 7 из 8 (swim пропустил); проверку дохода и Renters' Rights Act (relocator), stamp duty (article, landlord, family, downsizer, listing), чеклисты вопросов агенту, бэкап-маршруты, исправление собственной ошибки (family: Churchfields).

**Какие вопросы задал:** почти всё — заявленные допущения, а не вопросы: 1-bed вместо «1 or 2» (relocator), «central» = West End/City в 40 мин (article), single let в своё имя (landlord), 08:30 и «зелень» = nature ≥ 60-го перцентиля (family), gigabit = 90 % района (tech-dev), машина для бассейна (swim), Victoria и дочь у East Croydon (downsizer). Настоящих вопросов мало: relocator «what should the place feel like», article «which feel right», family «Woodford Wells и Leytonstone SE или South Woodford?», swim «фильтровать по бюджету или по способу дороги?». У landlord ни одного уточнения (дом/квартира, кэш/ипотека).

## 7. Следующий раунд

1. **Протокол до r7.** Отдельный бюджет WebSearch на каждый прогон и на каждого судью (или прогоны по очереди); без поиска сравнение нечестно и unverifiable растёт. `calls[]` — строка на вызов. Судье добавить колонки «источник ошибки: tool / ассистент», «must-pass первого шортлиста» и «главное желание персоны выполнено?». Цель r7: ноль уверенных ошибок из инструмента, unverifiable < 25 %, CK ≥ 7.75, отрыв ≥ +0.5.
2. **`find_areas` попадает в нужный район.** Кандидатов для TfL-проверки выбирать с учётом commute-оценки (tech-dev KX 25: ≥ 5 районов Camden/Islington); ряды > 1.5× лимита не в top 5 (`L-live-soft`); house-intent поднимает Highams Park/Woodford (`B3-house-intent`); top_n — префикс полного ранжирования; минуты до бренда (PureGym) по улице; вне Лондона ряды с оценкой > must отбрасываются; закрытые объекты (Crystal Palace NSC) не принимаются. Цель p95 `find_areas` ≤ 15 с.
3. **Одна метрика crime.** Одна ставка (ASB отдельно и явно), один London ref с подписью mean/median во всех инструментах, перцентиль по малой LSOA с контекстом радиуса 1 км. Приёмка: Plaistow North не «safer than 99 %» без оговорки; Woodford Wells одна ставка в `get` и `assess_listing`.
4. **Школы и приём.** Свежая дата Ofsted (`m16`: Jenny Hammond 2023), школы без общей оценки после 2024 проходят по report card/KS2, расстояния от postcode, полный список в радиусе (St Mary's CofE), `admissionEvidence` из PDF советов (WF 2027 brochure, Redbridge 2026, Newham 2027). Web нашёл их в 2 из 3 персон — у нас должно быть всегда.
5. **Эргономика data API.** Алиасы `id`/`metric` → `factor`, `order` → `dir`, `must_haves` как list; `select` принимает ключи из facts (`nightlife`, `disorder`, census из describe_data); `query` не выкидывает поля при page_size > 5; `nearby-sales` принимает pc и сам берёт uprn; `get_places` принимает `sports_club` и несколько категорий за вызов; убрать переехавшие инструменты; verifyUrl TfL работает вне Лондона; `get_area_overview` ≤ 20000 байт (`P1-13`).
6. **`assess_listing`**: сравнение с тем же типом и числом спален, без метки `londonChange` вне Лондона, один £/m² с `get` для одной LSOA, предупреждение о смене postcode district (E3 → E14).
7. **Playbook skill.** Не расширять must (35 не становится 40). При перезапуске сохранять пины и must. Сразу пинить места из контекста (дом в Croydon → East Croydon для дочери). Слова → критерии: «livelier» → nightlife/indie custom, «run down» → deprivation, «low crime first» → crime must + violence by type. Перед показом финалистов сверить их с главным желанием персоны. Один `get` со всеми ids и секциями вместо серии `get_places`/`search_places`.
8. **Пробелы данных.** gross-yield для Лондона (landlord сейчас считает руками), тип bungalow, флаг ownership (проверить по FLAGS.md, почему flag-off в private preview; в public prod не включать без решения владельца).
