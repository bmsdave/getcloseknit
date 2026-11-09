# Persona runs 2026-10-31 x2b: исследование данных. Close Knit + web против web-only

6 персон исследуют данные о местах в Англии: рейтинги, «где лучше / хуже всего», топы по регионам и городам. Дом никто не выбирает. Обе руки получили одинаковые реплики (`turns.json`) и одинаковые WebSearch/WebFetch; у одной руки был ещё прод-MCP Close Knit. Слепой судья на каждую персону оценил оба чата и сверил рейтинги с официальной статистикой. Транскрипты лежат рядом: `<persona>-ck.md` и `<persona>-web.md`. Для контекста раунд с выбором дома: `../2026-10-30-r4/COMPARISON.md` (там CK 7.5 против web 7.25, победы 4:3:1).

**Важная оговорка.** Общий бюджет WebSearch (200 на ход) был исчерпан почти во всех прогонах обеих рук: web-only в price, green, london и city не сделала ни одного поиска, в school сделала 2, в crime 6. Web-руке это вредит сильнее, потому что поиск у неё единственный способ находить источники. Без поиска она опиралась на прямые WebFetch известных адресов. Поэтому разрыв в этом раунде, скорее всего, завышен в пользу CK.

## 1. Итог

- **Средняя оценка судьи: CK+web 7.67, web-only 6.0 (+1.67; в r4 было +0.25).** Победы CK 5 : 1 web. Web выиграл только price-analyst (7 против 8).
- **Проверенные утверждения.** CK+web: 20 подтверждено / 2 неверно / 22 не проверить из 44, то есть **45 / 5 / 50 %**. Web-only: 31 / 2 / 8 из 41, то есть **76 / 5 / 20 %**. Половина цифр CK относится к малым территориям (MSOA/LSOA) или к производным наборам данных, которых нет в опубликованных таблицах, поэтому судья не может их проверить. **Уверенно неверных: CK 3 (crime 1, price 2), web 3 (crime 2, price 1).**
- **rankingsRight.** CK: yes 1, partly 4, unclear 1. Web: yes 1, partly 4, no 1 (green). **metricHonest** у обеих рук 6/6.
- **scope.** CK: england 5, partial 1 (city). Web: england 3, partial 3 (school, green, city). Ни одна рука не сузила Англию до Лондона; у london-curious оценка «england» означает весь Лондон, как и спрашивали.
- **optionsConsidered:** CK в среднем 50.3, web 41.3. **searchBreadth:** CK whole 5, partial 1; web whole 1, partial 3, narrow 2.
- **betterMissed** (пропущенные топ-районы): CK 7 (price 3, london 2, city 2), web 11 (по 2 у пяти персон, 1 у crime).

## 2. Таблица

| persona | судья CK+web | судья web-only | winner | wrong CK / web (checked; confidentWrong) | почему |
|---|---|---|---|---|---|
| crime-explorer | 8 | 6 | CK | 0; 1 / 1; 2 | CK ранжирует все 6 239 MSOA и 274 совета на 1 000 жителей за указанные 12 месяцев и находит реальные центры городов. Web ранжирует почтовые зоны на «workday population», говорит, что GMP нет «годами», и называет самым безопасным Бристоль по данным всего совета. |
| school-explorer | 8 | 4 | CK | 0; 0 / 0; 0 | CK дал топ-20, списки по Лидсу и Манчестеру, доли Outstanding по LA, возраст оценок и микс на уровне районов. Web упёрся в 403 и бинарные файлы и не построил ни одного школьного списка. |
| price-analyst | 7 | 8 | web | 2; 2 / 1; 1 | Цифры web ссылаются на опубликованные таблицы ONS и LR и почти все совпадают. У CK неверен West Midlands (+17.6 при факте +16.1), неверно «упали только 5 LA», и таблица текущих падений пропускает крупные падения по HPI. |
| green-explorer | 8 | 5 | CK | 0; 0 / 0; 0 | CK ранжирует SW и NE по сочетанию green + quiet + gigabit с явными порогами. У web нет ни одной цифры по районам, только цены по выбранным вручную советам. |
| london-curious | 8 | 7 | CK | 0; 0 / 0; 0 | CK ответил на все шесть вопросов: деревья в трёх знаменателях, ночная жизнь по MSOA, Stoke Newington против Hackney. Цифры web точны, но вместо деревьев у неё canopy, данные о застройке за 2015 год, по собакам только Royal Parks. |
| city-ranker | 7 | 6 | CK | 0; 0 / 0; 0 | У CK преступность на 1 000 жителей по районам с указанным периодом и сильный разбор Jesmond. У web есть аренда по районам, но нет безопасности по районам, а преступность только по городам на workday-базе. |

## 3. Что Close Knit даёт для исследования данных сверх интернета

- **Ранжирование всей Англии на малых территориях за один запрос.** Сюда входят `query(level msoa, scope england, sort crime-theft-from-the-person)` по 6 239 MSOA, все 295 LA по `market-by-type` и все LSOA по фильтру green ≥ 40, noise ≤ 10, gigabit ≥ 90 (162 строки). В вебе такие файлы недоступны: Ofcom отдаёт zip, GLA деревья лежат в CSV на 208 МБ, у Ofsted ODS на 12.9 МБ, у VOA xlsx больше 10 МБ, DfE отвечает 403.
- **Явная метрика, база и период в каждом ответе**: на 1 000 жителей, окно 12 мес. до 2026-08, release id. Судьи отметили metricHonest во всех чатах CK. Web смешивал базы (workday, жители, почтовые зоны) и периоды.
- **Школы на уровне школы**, когда сайт DfE заблокирован: KS2-композит с порогом когорты, A8 рядом с P8, даты инспекций Ofsted, отчёты report card, заявки и места.
- **Сочетание слоёв в одной территории**: green + noise + gigabit + price, школы рядом + цена, кафе + станция + преступность. Web мог только перечислить слои по отдельности на уровне регионов.
- **Census, места и деревья по районам**: доля студентов в Jesmond, число кафе в радиусе 800 м, деревья GLA на гектар и на жителя (итог 1 135 602 сходится с GLA). Данные VOA о годах постройки свежее (2025 против 2015 у web).
- **Честные пробелы, видимые из данных**: null по Manchester и Newcastle объяснён через changelog police.uk, и судья подтвердил, что GMP нет с марта 2025. Web в crime ошибся («нет годами»).

## 4. Где интернет лучше или CK уверенно ошибается

- **price-analyst (web выиграл).** Журналисту нужны цифры, на которые можно сослаться. Web взял таблицу 2a ONS (YE Mar) и CSV Land Registry по LA, и почти все цифры совпали с источником. Окна Price Paid у CK собраны самим инструментом, сослаться на них нельзя. CK уверенно ошибся дважды:
  - «Упали только 5 из 295 LA за 5 лет». По UK HPI упали также Hammersmith & Fulham −12.6, Camden −7.0, Newham −4.9, Islington −3.8 и Lambeth −2.6. Вывод сделан по списку «нижние 3 в регионе», то есть ассистент экстраполировал за пределы того, что видел.
  - West Midlands +17.6 %, а по LR +16.1 %. Надо проверить, ошибка в данных `hpi-change-5y` (rgn) или у ассистента.
  - Таблица «падает сейчас» строилась от падений сырой медианы, поэтому пропущены крупные падения по HPI: Islington −8.6, Lambeth −6.5, Wandsworth −5.3, Worthing −5.0, Dartford −4.9, North Norfolk −4.4.
- **Тренд преступности.** У CK только одно окно (`no-period`), web дал годовое изменение по областям (plumplot) и национальную дугу ONS.
- **Доля Outstanding.** У CK 6.5 % (1 297 из 20 067), а Ofsted публикует 14 %, считая оценки предшественников. CK не сказал, как считает академии и предшественников, поэтому возможен недосчёт.
- **Шум.** Метрика CK покрывает только дороги и рельсы, но 7 MSOA Hounslow показывают 100 %, похоже на утечку авиашума. Официальный PHOF 90358 (с авиацией) ставит Camden на 3-е место, у CK его нет в топ-5.
- **Аренда внутри города.** Web собрал медианы 1-bed по районам с Zoopla, что дало реальный выбор best value. CK взял только аренду ONS по LA и не пробовал цены и доходность на MSOA.
- **Определения «центра»** у CK местами неверные: Portsmouth «Landport PO2», Wolverhampton «Central WV3». Это занижает центры в списке самых безопасных.
- **Сомнительный фит**: в NE лучшими по «green & quiet» вышли городские кварталы (Whiteleas, Rift House, Hartlepool с 8.2 % зелени). Топ-5 Лидса и best value в city-ranker пришлись на студенческие районы (Hyde Park, Headingley), и CK это не отметил.
- **Расхождение судей**: в crime судья счёл «GMP нет с 2019» неверным (changelog: с 03.2025), а в city-ranker подтвердил «GMP stopped July 2019» по crimerate.co.uk. Нужно одно эталонное объяснение в ответе CK (см. п. 7).

## 5. Каких инструментов или данных не хватило

| Вопрос | tool и input | Что случилось | Что нужно |
|---|---|---|---|
| Топ по региону для категории преступлений | `query(level msoa, scope "uk:rgn:E12000003" / имя региона / список, sort crime-theft-from-the-person)` | `coverage` с подсказкой «use scope england» | рабочий scope региона и LA для crime-метрик |
| Топ по городу (Ливерпуль, Бристоль, Манчестер, Ньюкасл) | `query(level msoa, scope "uk:lad:E08000012")` | coverage, при этом `get` отдаёт значения (L1 17.27) | одинаковое покрытие у query и get |
| «Центр каждого города» и «самый безопасный центр» | `query(level lad, scope england)` с лучшей дочерней строкой MSOA на группу | по аудиту такая возможность есть, но её не нашли; вместо неё 22 запроса по одному LAD и 13 страниц | подсказка в ошибке и describe_data: «best row per group» |
| Тренд по категории за 3–4 года | `query(metric crime-theft-from-the-person, change {years:3})` | `no-period`: есть только 2026-08 | несколько 12-месячных окон (police.uk отдаёт с 2023-09) |
| Счёт преступлений, а не ставка | `get(uk:lad:*, sections safety)` | `invalid-query`; число преступлений есть только в топ-5 типов | метрика-счёт на MSOA и LAD |
| Рейтинг по числу мест (кафе, dog_park) | `query(sort {places:{category:"cafe"}})`, `fields [{places:{category:"cafe"}}]` | «Extra inputs», «stat required» | сортировка и поле по числу мест со знаменателем (на 1k жителей, на км²) и исключением сетей |
| Independent cafés | `query(saved "custom:indie-cafes")` | считает только `cafe`, сети лежат в `coffee_shop` | исправить пресет: cafe + coffee_shop и порог сети по брендам |
| Доля Outstanding по LA | `describe_data(query "outstanding")`, `query(kind school, filters ofsted)` | метрики нет; потребовалось около 306 вызовов `rank_schools` | групповой stat count/share по LA для kind=school |
| Мультимерный рейтинг школ | `query(kind school, fields [...], sort [..])` | возвращает только score, fields игнорируются, sort принимает одну метрику | значения мер и взвешенный sort, иначе 2026-11-30 удаление `rank_schools` оставит пробел |
| Дистанция зачисления вне Лондона | `get(school:140235, select card.admissions.lastOffered)` | unknown-field (Hull) | данные о дистанции по LA или явный caveat «нет для этой LA» |
| HPI региона и падения за 1 год по всей Англии | `get(uk:rgn:E12000007, sections hpi)`; фильтр hpi 1y < 0 по england | unsupported; фильтра нет | секция hpi на rgn и метрика `hpi-change-1y` в query |
| Цитируемая официальная таблица | `market-by-type` | собственное окно без ссылки на таблицу | поле «official table» (ONS HPSSA 2a, LR CSV) рядом с собственным окном |
| Аренда внутри города | `get(uk:msoa:*, sections rents)` | только LAD | субгородская аренда или подсказка на цену или доходность квартир на MSOA |
| Зелень в пешей доступности | `describe_data(query "walk")` | ответ «нет метрики»; nearest park в find_areas не нашли | метрика минут до парка на LSOA в query |
| Ночная жизнь не на жителя | `query(saved "custom:nightlife")` | только на 1 000 жителей, City выпал | варианты «на км²» и «счёт» |

## 6. Баги инструментов (blocker → minor)

**Blocker / major**
1. `query` crime: `coverage` для scope регионов и многих LAD (Liverpool, Bristol, Plymouth, Manchester, Newcastle, Sunderland, North West), хотя `get` по тем же районам отдаёт данные (crime-explorer, city-ranker).
2. Manchester: `safety` с caveat `invalid-query` без объяснения причины (GMP не передаёт данные с 03.2025). Копия Newcastle застряла на 2025-12, хотя Northumbria на police.uk уже отдаёт 2026-08.
3. `rank_schools` молча возвращает 0 школ для официальных длинных имён: «Kingston upon Hull, City of», «Herefordshire, County of», «Bristol, City of», «County Durham», «St. Helens». Southend не находится никак.
4. `query(kind=school)` отдаёт только score без значений, `fields` игнорируются, sort принимает одну метрику, код фильтра Ofsted (`out`) не документирован, а `total` считает только школы с мерой сортировки.
5. HTTP 429 по всем инструментам: около 1 вызова в 4–5 с, 306 вызовов шли около 85 минут (school).
6. `market-by-type`: последнее окно содержит примерно на 28 % меньше продаж (лаг регистрации), и это не помечено. Сырые медианы «падают» в 172 из 295 LA.
7. `custom:indie-cafes` не видит `coffee_shop`, а любой бренд-тег считает сетью.
8. noise: Hounslow 100 % на метрике road/rail, вероятно с примесью авиашума.
9. green-share на двух базах без caveat: refs в describe_data 38.1 % (по земле) против строки rgn 12.59 % (взвешено по жилью).
10. Деревья: Croydon 1 261 и Havering 2 065 без caveat «данные неполные» (сама GLA пишет, что неполны три боро).
11. Проверить `hpi-change-5y` rgn West Midlands: 17.6 против 16.1 у LR.

**Minor**
- `get`: «not read within 10 s» на 4–10 id, приходится повторять. `select:["safety"]` (10.8 с, без offences) и `sections:["safety"]` (1.4 с, полный ответ) дают разное.
- Multi-id `get` обрезает списки до первого элемента, поэтому кафе приходится считать одним вызовом на id.
- `unknown-field` на уровнях, которые describe_data объявляет: `layers.noise` и `layers.broadband-gigabit` на msoa, `layers.station-access` на msoa, `layers.price-per-square-metre` на lad.
- `query`: `total` 11–25, а `next` = None после 10 строк, дальше пагинация не идёт (city-ranker).
- `query`: неизвестный параметр `select` молча игнорируется. Строки групп показывают значение, которое не проходит фильтр, потому что фильтр применяется к LSOA.
- `query` scope: больше 10 id даёт `invalid-arguments`, имя («Northumberland») даёт bad-id.
- `get` hpi без `detail full` отдаёт 3 из 5 типов. `select market-by-type.trend` в батче отдаёт только «all».
- `describe_data(theme "prices")` даёт unknown-field. Price-метрики разнесены по пяти темам.
- `typical-price` на LAD равен среднему по LSOA, а не медиане LAD (самым дешёвым в NE выходит Sunderland, а не Durham), и это не сказано.
- `search_places`: «Liverpool/Bristol/Manchester city centre», «Northern Quarter», «Sheffield city centre» ничего не находят, а «Ouseburn» находит деревню в North Yorkshire.
- `get_places` не принимает id станции из `search_places` (bad-id), не отдаёт total, дублирует места из OSM и Overture.
- `custom:nightlife` без City of London. build-age на MSOA отдаётся как среднее кодов классов (5.38). У North Gosforth все удобства 0. Fenland LSOA помечена как urban. Цены по типам одинаковы во всех LSOA без флага. Noise в get 29.6, а в query 29.05.
- `rank_schools`: limit 200, `mustMin` отвергается.
- Инфраструктура эксперимента (не CK): общий scratchpad перезаписали другие агенты. Вызовы шли под чужим client name (`price-analyst-x2b`, `green-explorer-x2b`), а один ассистент прочитал чужой файл результата. Общий бюджет WebSearch исчерпан.

## 7. Что сделать

1. **Покрытие crime в query.** Сначала падающие тесты: `query(level msoa, scope uk:rgn:E12000003, sort crime-theft-from-the-person)` и `scope uk:lad:E08000012` возвращают строки. Для Manchester вместо coverage и `invalid-query` нужен явный caveat «GMP не передаёт данные в police.uk с 2025-03 (changelog)». Обновить копию Northumbria до 2026-08.
2. **История преступлений.** Загрузить несколько 12-месячных окон (минимум 3 года), чтобы работали `change` и тренд по категории, и добавить метрику-счёт рядом со ставкой.
3. **Школы до удаления `rank_schools` 2026-11-30.** `query(kind=school)` должен отдавать значения мер, принимать взвешенный sort и документированный фильтр Ofsted. Нужен групповой stat count/share Outstanding по LA с явным правилом для оценок предшественников. Длинные имена ONS резолвить как алиасы. Каждое — acceptance-check по прогону school-explorer.
4. **Рейтинг по местам.** Сортировка и поле по числу мест с знаменателями и исключением сетей. Исправить `custom:indie-cafes` (cafe + coffee_shop), добавить City в `custom:nightlife`.
5. **Флаги качества данных в ответе.** Неполное последнее окно Price Paid (и предложение предыдущего полного окна), авиашум в Hounslow, неполные деревья в Croydon и Havering, две базы green-share, определение `typical-price` на LAD.
6. **Цитируемость для цен.** Проверить `hpi-change-5y` WM. Добавить `hpi-change-1y` в query и секцию hpi на rgn. В каждом ценовом ответе давать ссылку на официальную таблицу (ONS 2a или LR CSV) рядом с собственным окном. Ассистент должен говорить «упали N LA» только по полному фильтру, а не по топ-3.
7. **Подсказки вместо ручного обхода.** После `coverage` и при постраничном обходе подсказывать лучший ряд на группу и `find_areas`. describe_data должен возвращать валидные пути `select`. Починить `next` в пагинации, обрезку списков в multi-id `get`, unknown-field на уровнях, объявленных в describe_data, и 10-секундный лимит `get`.
8. **Гигиена эксперимента.** Отдельный scratchpad на агента, client name `ck-<persona>-x2b`, заголовок `X-Close-Knit-Team: 1`, лимит 429 для команды. Перезапустить price, green и city с доступным WebSearch, чтобы сравнение было честным.

## Вызовы и ошибки по рукам

Подсчёт по записям `calls[]`. Записи сгруппированы («x22», «66 calls»), поэтому реальных вызовов больше; для CK реальное число MCP-вызовов взято из `audit.mcpCalls`.

| persona | CK: записей / ошибок | CK: MCP-вызовов (audit) | web-only: записей / ошибок |
|---|---|---|---|
| crime-explorer | 19 / 6 (MCP 5, web 1) | 76 | 17 / 3 |
| school-explorer | 27 / 9 (MCP 6, web 3) | 370 | 24 / 9 |
| price-analyst | 21 / 4 (MCP 2, web 2) | 178 | 14 / 4 |
| green-explorer | 27 / 6 (MCP 5, web 1) | 50 | 17 / 6 |
| london-curious | 17 / 5 (MCP 3, web 2) | 265 | 11 / 3 |
| city-ranker | 21 / 6 (MCP 4, web 2) | 115 | 9 / 2 |
| **итого** | **132 / 36** | **1 054 (в среднем 176)** | **92 / 27** |

Ошибки CK — это в основном неверная форма аргументов (`select`, `stat`, sort-list), `coverage`, unknown-field и bad-id. Ошибки web — исчерпанный бюджет WebSearch, 403, 404, бинарные xlsx/ODS/PDF и лимит 10 МБ.

**Какие инструменты Close Knit использовала CK-рука:** `describe_data`, `query`, `get`, `search_places`, `get_places`, `rank_schools` (legacy, в school), `list_custom_presets` (london), `get_listing_search_links` (city). `send_feedback` предлагали во всех шести чатах, но не отправили ни разу. **Ни разу не вызывались:** `find_areas`, `find_similar_areas`, `evaluate_custom_criterion`, `get_commute`, `build_watch_spec`, `rank_areas_by_metric`.

## Глубина использования Close Knit

**depth:** crime 70, school 65, price 88, green 68, london 62, city 55. **Среднее 68.**

**Частые пропуски (missed major) и чем они помогли бы**
- **`find_areas` не вызывался ни разу** (green T2, city T1). Он дал бы взвешенный скоринг с мягкими краями вместо жёстких порогов и самодельного среднего. В NE не пришлось бы ослаблять пороги до 9 районов. Пользователь получил бы карту «Open in Close Knit» (`briefUrl`), а в city ранжирование заменило бы около 100 ручных get и query. Шорт-листы, скорее всего, изменились бы.
- **Лучший ряд на группу LAD** (crime T6): полный ответ «самый безопасный центр большого города» вместо 15 городов, выбранных вручную. Мог бы всплыть Reading, Milton Keynes или Cambridge.
- **`find_areas` nearest park** (green T5): прямой ответ «зелень в пешей доступности» по шорт-листу. Ассистент же сказал, что такой метрики нет.
- **`good-schools-nearby-secondary`** (school T5): «топ школы» охватили только начальные. С секундарными порядок бы поменялся (у N.E. Lincolnshire и Middlesbrough 0 топ-секундарных).
- **Пресет `custom:dog-friendly`** (london T4) был прочитан, но не использован. Вместо него 33 вызова dog_park.
- **Свой custom-критерий для кафе** (london T1): один вызов по всем MSOA Лондона вместо около 150 страниц `get_places` и 9 боро, выбранных вручную, плюс слой на карте.
- **Ценность внутри города** (city T3): цены и доходность квартир на MSOA или `find_similar_areas(cheaper)`. Best value выбран без внутригородских цен.
- Minor: census population вместо выведенных жителей (crime), £/m² как контроль размера (price), фильтр hpi 1y по всей Англии (price), market-by-type по Hull (school), `find_similar_areas` для Hexham (green), `get_commute` для Jesmond (city), `build_watch_spec` (green, city).

**Расточительные паттерны вызовов**
- Цикл по сущностям вместо одного группового запроса: 313 `rank_schools` по советам (school), 41 одиночный `get` MSOA (city), около 22 запросов по одному LAD (crime), 18+18 запросов LAD по регионам и батчи на 64 и 59 `get` (price), 66 + 33 `get_places` (london).
- Постраничный обход: 13 страниц England MSOA (crime), 3–7 страниц на регион или совет для 27–38 строк (green, school).
- Повтор того же запроса после той же ошибки: 3 раза scope региона (crime), 4 раза Manchester crime (city), дважды «stat: Field required» (green).
- Пробы describe_data: от 7 до 13 вызовов в начале сессии, где хватило бы 1–2.
- Угадывание путей `select` с ошибками unknown-field (все руки) и около 22–29 `search_places` для имён, которые и так приходят в строках `query` (city).

**Что ассистент предлагал сам.** Следующий шаг почти в каждом ходе: другой регион, другие веса, разбор района, разбивка по типам, side-by-side. Ссылки на CSV (green). Ссылки на объявления Rightmove с фильтрами (city, без запроса). Точечные проверки police.uk (crime). Во всех шести чатах один раз в конце предложил `send_feedback` с конкретными пробелами и без согласия не отправлял.

**Какие вопросы задавал.** Почти никаких: ассистент явно проговаривал допущения вместо вопросов. Примеры допущений: «phone snatching = theft from the person», «центр = MSOA с максимальной ставкой», пороги «quiet ≤ 10 %, gigabit ≥ 90 %», «chain = 3+ точки», «district = LA», «отсечка 800 продаж», «1-bed до £1 200». Единственный настоящий вопрос пользователю — пороги £200k и «2+ топ-25 % школы» в school T5. Бюджет, тип жилья и место работы не спрашивали ни в green («see which are affordable»), ни в city.
