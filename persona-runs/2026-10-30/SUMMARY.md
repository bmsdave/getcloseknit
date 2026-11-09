# Persona runs 2026-10-30: сводка

8 симулированных чатов с прод-MCP, 8–9 ходов у каждого. Транскрипты лежат рядом (`relocator.md`, `article-reader.md`, `landlord.md`, `family-mover.md`, `tech-dev.md`, `tech-family-swim.md`, `downsizer.md`, `listing-check.md`).

## 1. Короткий итог

- **Средняя оценка 5.9/10** (от 4 до 7). Никто не поставил выше 7.
- **Что работает:** `get_area_overview` (данных много, отвечает за 1–1.5 с), `assess_listing` (SDLT, вопросы агенту, ловит соседнюю LSOA), `get_commute` (быстрый, даёт диапазоны), честные caveats, `get_listing_search_links` и `build_watch_spec`. Глубокий разбор одного района хвалят все 8.
- **Что ломает опыт:** первый шортлист из `find_areas`. Без зон он игнорирует must-place (3 персоны получили места в 45–114 мин при лимите 25–40). Score у всех 100, поэтому шортлист ничего не ранжирует (6 персон). Brand- и sports_club-места падают по таймауту через 120–165 с. Ещё мешают цены, которые расходятся между инструментами, и отсутствие National Rail.
- Персоны верят району, но не подбору: «полезно, чтобы проверить уже выбранный город, не чтобы выбрать».

## 2. Баги (от blocker к minor)

### Blocker

| # | Инструмент | Вход | Что произошло | Персоны |
|---|---|---|---|---|
| B1 | `find_areas` | `places=[{…, mode transit, max_minutes 25–40, must: true}]`, без `boroughs`/`stations` | Must не работает как фильтр. Все 8 (или 7 из 8) результатов на 45–114 мин, `fitKind 'out'`, при этом score 96–100, `emptiedBy null`, в `criteria` у must стоит weight 0. Примеры: Bexley для Canary Wharf ≤35, Coulsdon 108 мин для Liverpool St ≤40, Crayford 84 мин для KX ≤25. С заданными boroughs must соблюдается. | Priya, Aisha & Dan, Marco |
| B2 | `find_areas` | места с `brand` (Waitrose/M&S, category supermarket) или `category: sports_club, sport: swimming`, с boroughs и без | `query-timeout: canceling statement due to statement timeout` через 120–165 с (4 из 6 таких вызовов). Без этого места тот же запрос выполняется за 4.5–8 с. «Waitrose или M&S» и «плавательный клуб» не посчитать. | Marco, tech-family |

### Major

| # | Инструмент | Вход | Что произошло | Персоны |
|---|---|---|---|---|
| M1 | `find_areas` | любой запуск | Score насыщается. Почти все результаты получают одинаковый score: 100 (Martin, Aisha, Marco, tech-family), 96/97 (Priya) или 0 при percentile 94–100 в borough-прогонах (Linda). Порядок фактически «дешевле первым», и одна дешёвая зона занимает все 8 мест: Bexley, Medway. Areas B&D £320k–£349k укладывались в бюджет, но не показались. У crime fit = 1.0 для всего, что ниже лондонской медианы (52.6 и 26.7 считаются одинаково). | Priya, Martin, Aisha & Dan, Marco, tech-family, Linda |
| M2 | `get_commute` | например `uk:lsoa:E01004394` → Liverpool St; `E01001747` → KX; `E01000069` → CW | Заголовок и example route расходятся. Legs дают в сумме 23 мин (walk 3 + Weaver 16 + walk 4, все `waitMinutes 0`), а `totalMinutes` и медиана равны 38. Stoke Newington: transit 24, маршрут 41. Peckham: 40 против 46. Longbridge: 62 против 48. Маршрут стартует из центра MSOA и идёт к дальней станции: 15–18 мин пешком до Cutty Sark и Deptford Bridge, хотя overview пишет 3–4 мин. Из-за этого Overground выглядит медленнее Central line. | Aisha & Dan, Sam, Marco, Martin, Priya |
| M3 | `get_area_overview` / `assess_listing` / `find_areas` | estimate для одного района | Цены расходятся и не учитывают тип жилья. E17: £710k (overview, 12 мес.), £748k (assess_listing, 36 мес.), £641k (street median), £755k (terraced band). Highams Park: estimate £5,801/m² против resale median £6,397/m² в одном ответе. В Leytonstone используется MSOA fallback, хотя у LSOA 44 продажи. `property_type=house` ничего не меняет: дом за £1.03m (Lambeth semi) показан как £603k. Peckham «2-bed» £661k против медианы по квартирам £520k. | Tom & Jess, Aisha & Dan, tech-family, Sam |
| M4 | `assess_listing` | SE15 4QY, £525k, flat, 689 sqft | Если продаж того же типа с площадью меньше 10, verdict считается по медиане всех типов. Получилось `below-local -14.4%`, хотя квартира стоит ровно по медиане квартир (£520k, n=30 в `get_home_prices`). | Sam |
| M5 | `find_areas` (вне Лондона) / `get_commute` | Clapham Junction из Eastbourne/Worthing/Hastings | `find_areas` считает transit по прямой: 200–234 мин против реальных ~75–90 мин поездом, поэтому fit 0 у всех прибрежных городов. `get_commute` возвращает null по всем режимам, включая car и walk (`outside-coverage`). Минуты до Crystal Palace NSC тоже считаются по прямой, но к ним применяют must ≤25 как к маршруту. | Linda, tech-family |
| M6 | `find_areas` / `evaluate_custom_criterion` | `custom=[{preset_id: indie-cafes}]` в Лондоне | «no data» у 8 из 8 районов в обоих прогонах. `evaluate_custom_criterion` насчитал 0 кафе в Greenwich Town & Park, Brockley, Silvertown, Leytonstone и Shadwell: подсчёт в границах LSOA не отвечает на вопрос про high street. | Priya |
| M7 | `find_similar_areas` | `cheaper=true, bedrooms=2` (E01004462, E01004063) | «Cheaper» значит всего на 0–15% дешевле за m². Все ballparks выше бюджета или цены листинга. Параметров budget и places нет, поэтому результаты разбросаны по SW15/EN4/SW17/N4/W6. Сходство считается и по crime, так что после жалобы на преступность находится LSOA с crime 542/1,000. `title` равен null у всех. | Tom & Jess, Sam |
| M8 | `find_areas` | без boroughs, «London/South East» | Нет region filter, зон не больше 3. По умолчанию поиск идёт по всей Англии: Martin получил Cumbria/Durham/Teesside, Linda получила Croydon, из которого уезжает. | Martin, Linda |
| M9 | `find_areas` | два pinned места (LAC и NSC), transit 25 | Нет OR / «ближайшее из». Наверх попадают районы между бассейнами со score 90, хотя ни одна цель не достигнута. | tech-family |
| M10 | `get_flood_risk` | `uk:lsoa:E01035295` | `riversSea.highestBand='very-low'` при `shares.high=0.0082` и `medium=0.0004`. На Longbridge поле считается правильно. | Martin |
| M11 | `search_places` | 'London Aquatics Centre', 'Crystal Palace National Sports Centre', 'E20 2ZQ' | `no-match` и `unknown-postcode`: известные площадки не находятся ни по названию, ни по индексу. | tech-family |

### Minor

| # | Инструмент | Что произошло | Персоны |
|---|---|---|---|
| m1 | `build_watch_spec` | В slug тройное тире (`greenwich---deptford-…`, `first-home-2-bed-e4---se15`, `n4---n1-1-bed-rent`, `meads---heene-2-bed`), в тексте «at least 1 bedrooms» | Priya, Tom & Jess, Marco, Linda |
| m2 | `get_rent_levels` | Поле называется `medianMonthlyRent`, а caveat и `find_areas` говорят borough average (PIPR). `confidence 'high'` стоит у borough-цифры для LSOA. В sources нет title, URL и licence. | Priya, Martin, Marco |
| m3 | `evaluate_custom_criterion` | `mapUrl` несёт устаревший v1-профиль (buy £500k–£650k, 2-bed). У ссылок на районы `layer=crime`. best/worst ищутся по всей Англии (North Lincolnshire, Otley, Wigan). `londonMedian == regionMedian`. У value 1.0 стоит `regionPercentile 32`, легенда идёт 1.0 → 1.001 → 1.002. | Priya, Marco |
| m4 | `search_places` | Шумные адреса: 'Liverpool St' → «489 Liverpool Street, N7 8NY» (паб). На 'Pretoria Avenue E17' пришли только 3 квартиры в одном доме. На Walthamstow/Peckham нет строки с borough, хотя `find_areas.boroughs` требует `uk:lad`. | Tom & Jess, Aisha & Dan, Sam |
| m5 | схемы / ошибки валидации | `tools/list` обрезан, поэтому имена полей не видны (`q`, `factor`). Ошибки приходят сырым pydantic-текстом. `get_commute` хочет `label/latitude/longitude`, а `search_places` отдаёт `center [lng,lat]`. `rank_schools` хочет `measure: 'ks2-rwm-expected'`, а `find_areas` хочет `ks2RwmExpected`. | Marco, tech-family, Sam, Aisha & Dan |
| m6 | `get_area_overview` | Для арендатора приходит цена покупки (£425k), параметра market=rent нет. У MSOA `deprivation null` без причины. У района South East есть ключи `londonChange/londonPercentile`. Для одной LSOA ответ занял 7.9 с. Growth совпадает у соседних LSOA (вероятно, взят от MSOA без пометки). | Priya, Marco, Tom & Jess, Linda, Aisha & Dan |
| m7 | `get_area_overview` / `get_commute` | Nearest park указан неверно: «Beckenham Cricket Club» вместо Kelsey Park. Для Peckham «Holly Grove Shrubbery» и «Warwick Gardens», а Peckham Rye Park не упоминается. | tech-family, Sam |
| m8 | `get_flood_risk` | Внутри `value` вложен второй envelope, `sources[].sourceName null`, ссылки на проверку EA нет, хотя описание её обещает | Linda, Sam |
| m9 | `rate_previous` | Битый или обрезанный callId ('8cadb96', '36ed') принимается молча | Martin, Aisha & Dan |
| m10 | `find_areas` против `get_area_overview` | Leasehold share 16.7% против 50% для Barking East, окна не указаны | Martin |
| m11 | `find_areas` | station-access: 23–24 мин пешком засчитаны как fit 1.0 'in'. Default «quiet» поставил Euston NW1 (28% домов ≥55 dB) на #1. | Martin, Marco |
| m12 | `find_areas` | Haringey в boroughs дал 0 районов без причины (`emptiedBy` нет). Commute почти везде заканчивается на .2 (30.2, 35.2, 38.2). | Aisha & Dan |
| m13 | `get_home_prices` | 'Bellenden Road SE15 4QY' без номера дома даёт `value null`, хотя все кандидаты в одной LSOA. `displayAddress` 'London, London'. | Sam |
| m14 | `find_similar_areas` / `assess_listing` | Нет friendly title ('Wandsworth 014B', 'Waltham Forest 007C') | Tom & Jess, Sam |
| m15 | `rank_schools` | Нет дистанции до школы, unscored-школа не названа | Aisha & Dan |

## 3. Что плохо / путает (по числу персон)

1. **Медленно (6):** `find_areas` 9–14 с в обычном случае, 50.5 с по всей Англии, 120–165 с с таймаутом (Priya, Tom & Jess, Martin, Aisha & Dan, Marco, tech-family, Linda).
2. **Score не различает районы (6):** при одинаковом score ассистенту приходится пересортировывать вручную (см. M1).
3. **Commute (6):** нет National Rail (Southeastern, Thameslink, c2c), заголовок расходится с маршрутом, маршрут стартует из центра MSOA. Peckham, Barking и Beckenham выглядят на 10–20+ мин дальше, чем на самом деле (Priya, Tom & Jess, Martin, tech-family, Linda, Sam).
4. **Ссылки на порталы и watch без типа жилья (5):** покупатель дома получает квартиры. Bungalow и freehold тоже не выбрать (Martin, Aisha & Dan, tech-family, Linda, Sam).
5. **Цены «typical» разные в каждом инструменте (5):** нет пояснения, какой цифре верить (Tom & Jess, Aisha & Dan, tech-family, Sam, Martin в части assess_listing all-types).
6. **Бюджет перевешивает (4):** у affordability 46–52% веса по умолчанию, даже когда юзер ставит safety первым. В аренде borough-ренты плоские, поэтому выигрывает самый дешёвый borough (Priya, Tom & Jess, Marco, Martin). У ranges без явного importance минимальный вес, flood «deal-breaker» получил 0.0156 (Linda).
7. **Названия и поля не совпадают между инструментами (4):** имена параметров, id мер, title есть в одном инструменте и null в другом (Marco, tech-family, Aisha & Dan, Sam).
8. **У `regionPercentile` нет направления (3):** crime p7 и councilTax p8 читаются одинаково. Неясно, выше значит лучше или хуже (Priya, Tom & Jess, Sam).
9. **Rent слабая (3):** только borough average под именем median. Overview для арендатора показывает цену покупки. Asking rent не с чем сравнить (Priya, Martin, Marco).
10. **Flood разрознен (3):** в `find_areas` это % домов (0.8%), в `get_flood_risk` % земли (5.65%), в overview и `assess_listing` flood нет (Linda, Martin, Sam).
11. **Шум в `search_places` (3):** нерелевантные адреса, улица сводится к одному дому (Tom & Jess, Aisha & Dan, Sam).
12. **Названия районов вводят в заблуждение (2):** «Brockley East & St Johns» оказался новостройками у Deptford Bridge. «Lloyd Park · E17» и «Waltham Forest 014B» обозначают одно и то же (Priya, Tom & Jess).
13. **Watch ищет по всему outcode (2):** не фильтрует листинги по шортлисту. `outcodes_per_area=1` теряет SE8 (Tom & Jess, Aisha & Dan, Priya).
14. **Тяжёлые ответы (2):** overview 44–45 KB (120 точек priceTrend), координатные массивы в `get_commute` (Tom & Jess, Aisha & Dan).
15. **Nearest park не тот (2):** клубная площадка или pocket-сквер вместо главного парка (tech-family, Sam).
16. **Единичные случаи:** в `crime.topTypes` первым идёт ASB при пометке «ASB excluded» (Aisha & Dan). Article 4 только householder, `article4Share 0.0` читается как «Article 4 нет» (Martin). Плейбук противоречит сам себе: `interview.md` пишет «find_areas does not compute commute times», `listings.md` пишет «no rental evidence» (Priya). Нет способа узнать, какая top-100 школа засчитана (tech-family).

## 4. Чего не хватает (ранжировано)

1. **National Rail в commute**, а также маршруты вне Лондона и выходные (6): Priya, Tom & Jess, Martin, tech-family, Linda, Sam.
2. **Фильтр по типу жилья в ссылках и watch**: house, flat, bungalow, freehold (5): Martin, Aisha & Dan, tech-family, Linda, Sam.
3. **Цена по типу и спальням**, «like-for-like» по умолчанию в `assess_listing`, ballpark для дома (4): tech-family, Sam, Aisha & Dan, Tom & Jess.
4. **Rent ниже borough**: LSOA/MSOA или asking-rent evidence, rent в overview, rent-путь в `assess_listing` (3): Priya, Martin, Marco.
5. **Flood внутри overview и `assess_listing`** плюс ссылка на проверку EA по адресу (3): Martin, Linda, Sam.
6. **Гибкая география в `find_areas`**: region filter (London / South East / «не Лондон» / побережье), больше 3 зон, OR-места («ближайший из»), несколько брендов в одном месте (4): Martin, Linda, tech-family, Marco.
7. **Безопасность и шум ночью**: crime по времени суток, освещение, шум ночью или на уровне улицы (2): Priya, Marco.
8. **`find_similar_areas` с budget и commute**, где «дешевле» реально дешевле, а crime не хуже (2): Tom & Jess, Sam.
9. **Школы**: last distance offered по admissions, название и ранг засчитанной top-N школы, дистанция в `rank_schools` (2): Aisha & Dan, tech-family.
10. **High street / town centre**: кафе в пешей доступности, а не внутри LSOA, и привязка LSOA к своему high street (1): Priya.
11. **Для лендлорда**: yield как priority, ренты house/flat, voids и days-to-let, HMO Article 4 (C3→C4), selective и additional licensing, landlord-вопросы в `assess_listing` (1): Martin.
12. **Для первой покупки**: mortgage и borrowing, Help to Buy, shared ownership и First Homes, прогноз цен, ответ «тот Ealing, который вы имеете в виду» (1): Tom & Jess.
13. **Для даунсайзера**: bungalow, холмы и step-free, pharmacy в overview, GP «accepting new patients» (1): Linda.
14. **Улица по адресу в стиле Rightmove** (улица + postcode без номера): area band и продажи на улице по типам, briefUrl или доска для сравнения двух листингов (1): Sam.
15. **Площадки и клубы**: поиск плавательных клубов, venues как pinned places (1): tech-family.
16. **Прочее**: broadband по зданию или провайдеру (Marco), предпочитаемая линия или вид транспорта (Aisha & Dan).

## 5. Что хорошо (продолжать)

- **`get_area_overview`** хорош у всех 8: crime с offence mix, Defra noise road/rail, станции с линиями и минутами, Ofsted с годом, HPI по типу против London/региона, leasehold share, build era, council tax по band. Отвечает за 1–1.5 с.
- **`assess_listing`** — главная сильная сторона (Tom & Jess, Aisha & Dan, Martin, Sam). SDLT посчитан верно: FTB £6,750, обрыв на £500k, надбавка 5% = £26,500. Вопросы агенту правильные: lease <80y, service charge, EWS1. Инструмент поймал, что постcode лежит в соседней LSOA с crime 143/1,000: такое предотвращает плохую покупку.
- **`get_commute`** отвечает за 0.1–0.8 с, даёт медиану и диапазон p10–p90, линии и пересадки, TfL attribution и честный caveat про National Rail. Вне покрытия он честно падает, а не выдумывает время.
- **Caveats** честные и конкретные: «ballpark is not a valuation», fallback на все типы ниже 10 продаж, Renters' Rights Act, правило 30×, отсутствие гарантии места в школе.
- **`search_places`** мгновенно резолвит станции (с линиями и зоной) и councils в `uk:lad`.
- **`find_areas` с зонами** работает как жёсткий фильтр. Факторы на район (минуты до школы и парка, crime, flood, GP) совпадают с тем, как думает персона. Минуты сходятся с `get_commute`. Flood-range показал проблему Hastings (61.7% домов). Подбор честно развенчал статью: на £450k «Walthamstow» оборачивается Highams Park.
- **`get_listing_search_links` и `build_watch_spec`** отвечают мгновенно, ничего не хранят, включают OpenRent и /go-ссылки вместе с raw. `schedulePrompt` готов к вставке.
- **`get_rent_levels`** одним вызовом отвечает на «1-bed или 2-bed share» и показывает разрыв в рентах между boroughs.
- **`get_flood_risk`** разделяет rivers/sea и surface water, даёт band по UPRN и EA attribution.
- **`get_home_prices`** даёт same-type band p10–p90 с размером выборки и ссылками на Land Registry. Это самая полезная цифра для «is it fair».
- **`rank_schools`** с KS2 и `admissions-first-choice-not-offered` прямо отвечает родителю на «попадём ли».
- `rate_previous` и `intent` работали без ошибок.

## 6. Таблица персонажей

| Персона | Оценка | Вердикт |
|---|---|---|
| Priya, relocator, rent ≤£2,300, Canary Wharf | 6 | Commute, ренты и alert снимают страх перед Лондоном, но Bexley при лимите 35 мин и 0 кафе в Greenwich подрывают доверие к «vibe». |
| Tom & Jess, FTB £450k, читатели статьи | 7 | Честно развенчал статью, SDLT и вопросы про lease — «gold». «Like Walthamstow but cheaper» дал £500k+, нет mortgage и прогноза. |
| Martin, landlord BTL ≤£350k | 6 | Затраты и данные по району на уровне платного агента, но yield пришлось считать самому. Начал с Cumbria, спрятал Barking, ничего не знает про HMO и licensing. |
| Aisha & Dan, семья, 3-bed ≤£750k | 6 | Первый список с Coulsdon чуть не закрыл вкладку. Дальше SATs и «на соседней улице crime ×4» — то, что советуют друзьям. |
| Marco, tech dev, rent ≤£2,800, KX | 4 | Глубокий разбор хорош, но must не фильтрует, два таймаута и 24 против 41 мин. Коллегам не порекомендует, пока hard filters не фильтруют. |
| Tech family, дом ≤£1m, 50m pool | 5 | Overview и commute хороши. Цены домов оказались ценами квартир, swim club дал таймаут, шортлист оказался между бассейнами. |
| Linda, downsizer ≤£350k, побережье | 6 | GP, flood и цены помогли, но показывает Croydon, Clapham «в 3.5 часах», bungalow нет. Годится проверить уже выбранный город. |
| Sam, проверка двух листингов | 7 | Лучший listing check, каким пользовался. Но «-14% ниже рынка» для квартиры по медиане и четыре разных «typical» для E17. |

**Среднее: 5.9/10.**