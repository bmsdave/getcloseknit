# Persona runs 2026-10-31 x2a: исследование данных, Close Knit + web против web-only

6 персон, которые не выбирают дом, а исследуют данные по Англии: рейтинги, «где лучше / хуже всего», топы по регионам и городам. Обе руки получили одни и те же реплики (`turns.json`) и одни и те же WebSearch/WebFetch; у одной руки был ещё MCP Close Knit. Слепой судья на каждую персону оценил оба чата и сверил рейтинги с официальной статистикой. Транскрипты лежат рядом: `<persona>-ck.md` и `<persona>-web.md`. Для сравнения с поиском дома: `../2026-10-30-r4/COMPARISON.md` (там CK 7.5 против web 7.25, 4:3:1).

**Главная оговорка прогона:** WebSearch не работал **ни в одном из 12 прогонов** («web search budget used up», общий лимит 200 на ход у параллельных агентов). Обе руки читали страницы только по известным URL через WebFetch. Web-only от этого пострадал сильнее: без поиска он не находит сторонние таблицы и упирается в XLSX/ODS. Отрыв CK в этом раунде частично объясняется этим. Нужен повторный прогон с рабочим поиском (п. 7).

## 1. Итог

- **Средняя оценка судьи: CK+web 7.5, web-only 6.17 (отрыв +1.33; в home-search r4 было +0.25).** Победы **CK 5 : 1 web**. Web выиграл только price-analyst, при равных 7:7, из-за одной уверенной ошибки CK.
- **Проверенные утверждения.** CK+web: 19 подтверждено / 1 неверно / 20 не проверить из 40, то есть **48 / 2.5 / 50 %**. Web-only: 34 / 1 / 8 из 43, то есть **79 / 2.3 / 19 %**. Уверенно неверных (confidentWrong): **CK 2** (price: «упали только 4 совета из 295»; school: Hull как лучший северный микс), **web 0**. Половина цифр CK не проверяется: это MSOA/LSOA-агрегаты, у которых нет официального аналога.
- **rankingsRight:** CK yes 1 (crime) / partly 5; web yes 1 (london) / partly 5. **scope:** у обеих рук одинаково: england 4, partial 1 (school), mostly-london 1 (london). **metricHonest:** true во всех 12 чатах.
- **optionsConsidered (среднее): CK 45.7, web 35.5.** **searchBreadth:** CK whole 5 / partial 1 (school, 38 из 153 советов); web partial 6 / whole 0. Это главное преимущество CK: рейтинг по всей Англии, а не по шорт-листу из знакомых названий.
- **Пропущенные топ-районы (betterMissed):** у CK 8 записей. Это Newcastle centre; Trafford; Tower Hamlets/H&F/Camden как пятилетние фоллеры; Worthing/Dartford/N Norfolk/N Devon как текущие падения индекса; Forest of Dean/Teignbridge; K&C/City/Camden по ночному шуму; Levenshulme; Walkley/Nether Edge. У web 12 записей: City of London, Bradford; London boroughs по outstanding; Rutland; New Forest, Forest of Dean, Plymouth/Swindon/Gloucester; Westminster/Soho nightlife, Newham, Hackney/Islington; Meanwood, Crookes/Sharrow Vale. У CK это промахи метрики или агрегации. У web это промахи охвата: не нашёл данные, взял прокси.
- **Глубина использования CK** (аудит): в среднем **60.5** (50–82). Лучше всех price-analyst (82), хуже всех city-ranker (50).

## 2. Таблица

| persona | судья CK+web | судья web-only | winner | wrong CK / web | почему |
|---|---|---|---|---|---|
| crime-explorer | 8 | 7 | CK | 0 / 0 | CK: рейтинг per resident по всем LAD и 6 239 MSOA, честные дыры (GMP, Newcastle). Web: тренд лучше (одни и те же месяцы + ONS), но центры по сырым count в кругах, без City of London |
| school-explorer | 7 | 6 | CK | 0 (+1 cw: Hull) / 0 | CK ответил на все 6 вопросов на данных DfE и Ofsted, но Q3 только 38/153 советов из-за 429. Web не ответил на Q3, а top-20 взял с коммерческого сайта |
| price-analyst | 7 | 7 | web | 1 (+1 cw: «4 фоллера») / 1 (Rutland) | CK ранжировал все 295 советов по медиане, но уверенно занизил число пятилетних фоллеров (4 вместо ≥12) и пропустил индексные падения вне Лондона. Web дал верный список из 12, fixed-mix и таблицу asking vs sold |
| green-explorer | 8 | 5 | CK | 0 / 0 | CK: green+noise+gigabit по всем 296 LAD и MSOA. Web не смог получить gigabit и noise по районам и ранжировал по плотности населения |
| london-curious | 8 | 6 | CK | 0 / 0 | CK: данные на все 6 вопросов, деревья GLA и build age VOA 2025 совпали. Web: без данных по кафе, nightlife и dog parks, build age 2015 |
| city-ranker | 7 | 6 | CK | 0 / 0 | CK: crime per 1 000 по MSOA с периодом для 3 из 4 городов. Web: свой asking rent по каждому району, но безопасность только по городу и со стороннего сайта |

## Вызовы по рукам

`calls[]` — это сгруппированные записи (одна строка может покрывать 20–57 вызовов). Реальное число вызовов MCP взято из аудита (`mcpCalls`).

| persona | CK: записей / с ошибкой | CK: вызовов MCP | web-only: записей / с ошибкой |
|---|---|---|---|
| crime-explorer | 17 / 6 | 52 | 15 / 4 (~100 WebFetch) |
| school-explorer | 23 / 8 | 125 (+262 ретрая HTTP 429) | 18 / 7 |
| price-analyst | 15 / 3 | 159 | 13 / 3 (~40 SPARQL) |
| green-explorer | 27 / 7 | 39 | 21 / 6 |
| london-curious | 13 / 3 | 88 | 26 / 12 |
| city-ranker | 18 / 7 | 66 | 11 / 4 (~25 Zoopla, ~15 Overpass) |
| **итого** | **113 / 34** | **529 (среднее 88)** | **104 / 36** |

- **Ошибки CK-руки:** 34 записи с ok:false. Из них 6 приходятся на WebSearch и WebFetch, одна на собственный скрипт ассистента (KeyError), остальные на ошибки Close Knit: `coverage` на скоупах регионов и списков LAD, `unknown-field` в `select`, `stat: Field required`, `invalid-arguments` у `query(kind=school)`, `no-period`, валидация `find_areas` и устаревший `get_rent_levels`.
- **Медленные вызовы:** у `get` таймаут «not read within 10 s» на нескольких id (crime: 6 вызовов на 67 с). `rank_schools` под 429 шёл до 148 с за вызов. `find_areas` по 4 городам занял 38 с.
- **Какие инструменты Close Knit использовала CK-рука:** `describe_data` (все 6), `query` (все 6), `get` (все 6), `search_places` (crime, green, london, city), `get_places` (green, london, city), `rank_schools` (school; помечен как moved), `find_areas` (только city), `get_rent_levels` (city, ошибка). `send_feedback` ассистент предлагал, но не отправлял. Не использовались `find_similar_areas`, `evaluate_custom_criterion`, `get_listing_search_links` и `build_watch_spec`.

## 3. Что Close Knit даёт для исследования данных сверх интернета

1. **Рейтинг по всей Англии одним вызовом.** `query(level=lad|msoa, scope=england, sort=<metric>)` выдаёт полный рейтинг с опорными значениями England и региона (`defs.refs`). Web собирает то же из шорт-листа знакомых имён: searchBreadth whole 5 у CK против 0 у web.
2. **Небольшие районы со знаменателем.** Crime per 1 000 по MSOA (LS1 32.9, 37-е место из 6 239), green-share и noise по MSOA, gigabit по LSOA. В вебе такого нет без GIS или XLSX (Defra noise, Ofcom ZIP, ONS CSP xlsx).
3. **Готовые агрегаты, которые web не читает.** Price Paid median + count по всем 295 советам (`market-by-type`), build age VOA 2025 по боро, деревья GLA по боро, Ofsted с датой и фреймворком по школе. Web упирался в XLSX/ODS, файлы >10 MB и ответы, обрезанные на 100k символов.
4. **Комбинированные критерии.** `group_filters` по green + gigabit + noise на уровне LAD и MSOA (green-explorer, 7 советов и 36 MSOA). Web такое не построил вообще.
5. **Честные метаданные.** Период, источник, метод (weighted mean против median), дыры (GMP не публикует, Newcastle null, London на месяц позже). Судья отметил metricHonest и прозрачные «Counted / Period / Level / Scope / Source» под таблицами.
6. **Кастомные пресеты из OSM.** `custom:indie-cafes`, `lens:nightlife`, `lens:good-coffee` и dog_park через `get_places` закрыли вопросы london-curious, где у web не было данных совсем.

## 4. Где интернет лучше или CK уверенно ошибается

- **price-analyst, уверенная ошибка.** «Только 4 из 295 советов упали за 5 лет». На деле упали ≥ 12: Tower Hamlets −19.4%, H&F −12.6%, Camden −7.0%, Newham, Islington, Hackney, Lambeth, Barnet. Причина — 18 отдельных запросов по регионам с top-3/bottom-3: ассистент считал только видимые строки. Фильтра «change < 0 на уровне LAD» нет: change-фильтр применяется к LSOA внутри LAD.
- **price-analyst, текущие падения.** CK ранжировал по сырой медиане и назвал центральный Лондон единственным крупным падением индекса. Он пропустил Worthing −5.0%, Dartford −4.9%, N Norfolk −4.4% и N Devon −4.2%: годовое изменение HPI по всем LAD одним запросом он не получил.
- **school-explorer, Hull.** Метрика `good-schools-nearby` (число школ верхнего квартиля в 1.5 км) поднимает плотные города. Hull вышел лучшим «микс школ + цена», хотя его A8 43.4 в нижней трети Севера. Web использовал LA-level A8 по 51 authority и получил честнее.
- **school-explorer, доля outstanding.** 6.5% по Англии не сведено с официальными 14% (Aug 2024). Разница — переход на report cards, но официальную цифру CK не привёл.
- **crime-explorer, тренд.** У CK только последнее 12-месячное окно (`no-period`), поэтому тренд пришлось брать из police.uk по одиночным разносезонным месяцам. Web сравнил одни и те же месяцы (Jun–Aug 2024 против 2026) и дал национальную дугу ONS.
- **london-curious, шум.** Noise в CK — это только road/rail Lden. Официальный OHID 90358 (ночью, с авиацией) ставит в топ K&C, City и Camden. Web это нашёл, CK — нет, и 100% у Hounslow остались «надо проверить».
- **city-ranker, аренда.** Аренда в CK только на уровне совета (ONS PIPR). «Best value по самой низкой аренде» держится на £/m² продаж, и пик Manchester (New Islington) слабый. Web дал asking rent каждого района из Zoopla, пусть и с маленькими выборками.
- **green-explorer.** Equal-weight децили на уровне LAD подняли в топ SW Plymouth, Torbay и Gloucester с green ниже среднего по Англии. Ошибка в агрегации ассистента, а не в данных, но инструмент её не предотвратил.
- **Проверяемость.** У web 79% подтверждено против 48% у CK. Для журналиста (price-analyst) ссылка на linked-data URL, который можно перезапустить, ценнее агрегата без внешнего аналога.

## 5. Каких инструментов или данных не хватило

| Нужно | Где сломалось | tool / input, который должен работать |
|---|---|---|
| Рейтинг по подтипу преступлений в регионе, городе или списке районов | `coverage` «use scope england» | `query {level:"msoa", scope:["uk:rgn:E12000002"], sort:"crime-theft-from-the-person"}` и `scope:[список LAD]` |
| Лучший район каждого совета в одной строке | 16–19 вызовов листания страниц | `query {level:"lad", scope:"england", sort:"crime-theft-from-the-person", group:{best_child:"msoa"}}` |
| Мульти-годовой тренд crime | `no-period` | `query {filters:[{metric:"crime-theft-from-the-person", change:{years:3}}]}`; `get(sections:["safety"], detail:"full")` с помесячным рядом за 3 года по подтипу |
| Все 16 типов crime против England | `safety.types` даёт только top-5 | `get(id, theme:"crime")` с полями всех `crime-*` и `vs england` |
| Число и доля outstanding по каждому совету | метрики нет; 76 вызовов + 262 ретрая на 429 | `query {kind:"school", scope:"england", filters:[{ofsted:["out"]}], group_by:"lad", stat:"count"}` плюс знаменатель |
| Значения мер в `query(kind=school)` | `fields` игнорируется, приходят только ранги | `query {kind:"school", phase:"primary", sort:"ks2-rwm-expected", fields:["ks2-rwm-expected","ofsted"]}` |
| Распределение дат инспекций по всем outstanding | только по 2 советам | `query {kind:"school", filters:[{ofsted:["out"]}], fields:["ofsted.date","ofsted.framework"]}` |
| Фильтр по изменению на уровне самого LAD | change-фильтр применяется к LSOA внутри (fit 37/94) | `query {level:"lad", filters:[{metric:"hpi-change-1y", max:0, apply_to:"self"}]}` |
| Годовое изменение HPI по всем LAD одним списком | 18 запросов по регионам | `query {level:"lad", scope:"england", sort:"hpi-change-1y", fields:["rgn","sales-count"]}` |
| Аренда на уровне района | только совет | `typical-rent-1-bed` на MSOA (asking rent) или `get_listing_search_links` в исследовательском режиме |
| Ночной шум с авиацией | только road/rail Lden | метрика `noise-night-all` (OHID 90358) рядом с `noise` |
| Пешком до парка | `describe_data` «нет такой метрики» | `query {level:"msoa", fields:[{nearest:{category:"park"}, stat:"walk-min"}]}`; в `describe_data` нужно указывать на nearest-of-kind |
| Число мест по району (кафе, dog_park) | `sort places:cafe` → `unknown-field`; `get_places` отдаёт ≤ 10 без `total` | `query {level:"lad", fields:[{places:{category:"cafe"}, stat:"count"}], sort:...}` |
| Население и возраст района | `get select layers.census-age-25-44` → `unknown-field` | `get(id, theme:"census")`, общий `select`-путь как в `query` |

## 6. Баги инструментов (blocker → minor)

**Blocker для этих вопросов**
1. `query` с подтипом crime на скоупе региона, его имени или списка LAD возвращает `coverage` «use scope england», хотя скоуп целиком в Англии. Для GMP/Northumbria ошибка вводит в заблуждение: на деле данных нет у полиции (crime, city: ~8+4 вызовов впустую).
2. HTTP 429 на `rank_schools` и других инструментах: 262 ретрая на 76 вызовов, отдельные вызовы до 148 с. Скан советов урезан со 153 до 38.

**Major**
3. `get` по 10 id: «not read within 10 s» на части id. Нужны повторы (crime: 6 вызовов, 67 с).
4. `rank_schools(council:"Kingston upon Hull, City of")` молча возвращает 0 школ, без ошибки и didYouMean (~170 с впустую).
5. `query(kind=school)`: `fields` игнорируются, приходят ранги без значений. Ассистент вынужден идти в устаревший `rank_schools`.
6. `filters` на уровне `lad` применяются к LSOA внутри (fit 56/57, 37/94), а не к самому совету. Совет по агрегату фильтрует только `group_filters` со `stat`.
7. `find_areas`: неизвестное поле `local_authorities` молча игнорируется, и поиск идёт по всей Англии (для Manchester вернулись Wirral и Redcar). Схема в helper-листинге обрезана, и поле `boroughs` не видно.
8. `query(saved custom:good-coffee, fields:[crime, station-access, …])` молча выбрасывает запрошенные поля (Leeds, Sheffield).
9. `custom:indie-cafes` на LSOA: тысячи ничьих на 1.0. Значение на боро — dwelling-weighted mean долей LSOA, а не собственная доля боро.

**Minor**
10. `get select` не принимает пути, которые принимает `query`: `layers.broadband-gigabit`, `layers.noise`, `layers.typical-price`, `layers.census-age-25-44`, `ks2-rwm-expected`, `card.admissions.lastOffered`. При этом `didYouMean` пустой.
11. `get select safety.rate`: весь вызов падает, если у одного id нет пути (Manchester), вместо null для этого id.
12. `stat: Field required` без списка допустимых значений.
13. `describe_data(theme:"prices"|"environment")` → `unknown-field` с пустым `didYouMean`.
14. Newcastle: `safety` до 2025-12 есть, а `layers.crime-*` для 2026-08 null, хотя в police.uk есть август 2026.
15. `get_places`: при пустом ответе нет `total:0`; не больше 10 элементов без `total`; дубликаты (The Sele дважды).
16. `lens:nightlife` на уровне `lad` без City of London (его MSOA на 4-м месте).
17. Расхождения между инструментами: noise Hexham 29.6 против 29.05; gigabit LAD в `describe_data` — «median», а в `defs.method` — «weighted mean»; K&C 1y −13.7 против −13.8 на gov.uk.
18. Два национальных порядка школ: `rank_schools` (cohort 30+) против `get nationalRank` (St Walburga's 1 против 67).
19. Все 7 LSOA Hexham называются одинаково; Metro-станции Tyne and Wear помечены `national-rail`; `search_places("Coventry city centre")` → no-match, хотя outcode проходит.
20. `get(uk:rgn:E12000007)` отдаёт только список районов, без фактов.

## 7. Что сделать

1. **Скоупы ниже England для crime.** Разрешить регион, имя региона и список LAD/MSOA. Если у полиции нет данных, ответ должен называть force и период, а не `coverage`. Acceptance: crime-explorer T2 одним `query` по 8 регионам за пределами London.
2. **Group-by и top-N по родителю в `query`.** `group:{by:"lad"|"rgn", stat:"count"|"best_child"}` и полный ответ без лимита топ-200, с CSV. Закрывает «outstanding по 153 советам», «лучший район каждого города», «топ-3 и боттом-3 советов по регионам» и «все фоллеры»: каждое одним вызовом. Acceptance: school T3 ≤ 3 вызовов на 153 совета; price T2 ≤ 2 вызовов, и найдены все 12 фоллеров.
3. **Rate limit и таймауты.** Убрать 429 для командного трафика (`X-Close-Knit-Team`) или дать батч-эндпоинт. `get` по 10 id должен отвечать до 10 с без частичных отказов. Цель: ноль ретраев 429 в прогоне.
4. **`query(kind=school)` возвращает значения мер, дату и фреймворк Ofsted**, со скоупом council по typed id и ошибкой not-found с didYouMean на неточное имя. После этого вывести `rank_schools` из употребления.
5. **Исторические окна crime и подтипы.** Хранить ≥ 3 года помесячно по подтипам, чтобы работал `change years`. В `get(theme:"crime")` отдавать все 16 типов против England.
6. **Метрики, которые меняли ответ:** ночной шум с авиацией (OHID 90358), годовое изменение HPI по LAD рядом с медианой, `walk-min` до ближайшего парка, счётчик мест по `places` в `query`, asking rent на MSOA. Добавить строки в FLAGS.md, если источник лицензионно ограничен.
7. **Единый путь полей для `get select` и `query fields`**, непустой `didYouMean`, null по id вместо падения всего вызова, явная ошибка на неизвестное поле `find_areas`, список значений `stat` в ошибке.
8. **Перепрогнать x2 с рабочим WebSearch** (бюджет на агента, а не общий на 200) и чеклистом персон: «ноль уверенно неверных счётных утверждений» (фоллеры) и «метрика-прокси не берёт верх над прямой» (good-schools-nearby против A8).

## Глубина использования Close Knit

| persona | depth | вызовов MCP | главный пропуск |
|---|---|---|---|
| crime-explorer | 60 | 52 | T6: не прогнал theft-rate по CV1, SO14, HU1, NE1 списком id. «Самый безопасный центр» остался неподтверждённым |
| school-explorer | 58 | 125 | T3: одного запроса по Англии с группировкой по совету нет, вышло 38 из 153. T5: нет MSOA или `find_areas` по Северу |
| price-analyst | 82 | 159 | мелкие: `hpi.types` по типам, £/m² change, один england-wide запрос вместо 19 |
| green-explorer | 58 | 39 | T3/T4: `find_areas` с regions и упорядоченными критериями вместо ручных децилей. T5: nearest-of-kind park объявлен «отсутствующим» |
| london-curious | 55 | 88 | T1: count независимых кафе = доля × число по 33 боро (Westminster, скорее всего, обходит Hackney). T5: pre-1900 на MSOA (SN North 67.7% > K&C) |
| city-ranker | 50 | 66 | T2/T3: топ-5 и best value взяты из знакомых названий, а не из ранжирования всех MSOA совета; выдача `find_areas` отброшена, `custom` не передан |
| **среднее** | **60.5** | **88** | |

**Частые пропуски (missed major) и чем бы они помогли**
- **Запрос по всему скоупу вместо выборки** (crime T6, school T3, city T2/T3, london T1/T5). Ответ мог бы поменяться: другой «самый безопасный центр», другие лидеры по outstanding, Westminster вместо Hackney по числу кафе, MSOA старее K&C. Частично ассистента блокируют баги 1, 2 и 9, частично он сам не догадался, например про список id как скоуп.
- **`find_areas` для многокритериальных рейтингов** (green T2–T4, city T1/T3). Мягкие края и веса по порядку вместо ручных порогов 35/70/15 и equal-weight децилей: не было бы Hartlepool первым по «зелени» и Plymouth/Gloucester в топе SW, а была бы ссылка `briefUrl` на карту. Для исследовательских вопросов ассистент не видит `find_areas` своим инструментом: он «для поиска дома».
- **Полная разбивка по одному району** (crime T5: все 16 типов против England; london T6: standouts; green T6: «all of it» без HPI-тренда, flood band, planning).
- **Ошибочное «у Close Knit этого нет»** (green T5 про walk-to-park; city T6 про census age после одной `unknown-field`). Ассистент сдаётся после одной ошибки.

**Расточительные паттерны вызовов**
- Листание страниц вместо фильтра, группировки или CSV: crime 19 страниц, green 3+2, school T5 7 страниц, london T6 3 страницы ради 3 строк.
- Перебор вариантов скоупа или синтаксиса после ошибки: crime 4 скоупа подряд, city ~8 `coverage`, school 4 + 4 `invalid-arguments`, green `stat` дважды.
- N вызовов по одному объекту вместо одного запроса: london 33× `get_places dog_park` и 7× café, school 76× `rank_schools limit 1`, price 19 региональных запросов и повторный 64-вызовный свип тех же 295 советов, city 6× `search_places`.
- Ретраи из-за таймаутов и 429: crime 6 `get` за 67 с, school 262 ретрая, ~170 с на Hull с неверным именем.
- 4–10 разведочных `describe_data` подряд, включая несуществующие темы `prices` и `environment`.

**Что ассистент предложил сам**
- Следующий шаг в каждом ходу: разрез по регионам и пересчёт весов, полный список 295 советов или CSV, MSOA внутри лучшего совета, ссылки на объявления (city), список outstanding по Hackney и Hertfordshire, пересчёт без устаревших оценок Ofsted, улицы внутри другого центра, сравнение South Gosforth с Jesmond.
- `send_feedback` предложен в school, price, green и city, ни разу не отправлен без согласия. В crime и london не предложен, хотя ошибок инструментов было много.

**Какие вопросы задал**
- Уточняющих вопросов почти нет: все 6 ассистентов действовали по явным допущениям и проговаривали их. Примеры допущений: «best» = KS2 RWM expected w5 + higher w3, cohort 30+; «areas» = LAD; gigabit «most homes» > 50%; median = `market-by-type`, а не `typical-price`; аренда 1-bed до £1 200 (city, без вопроса о бюджете, спальнях и работе); население Leeds из общих знаний.
- Для исследовательских персон это в целом уместно. Минусы два: допущения о метрике прямо меняли победителя (Hull, Hartlepool), и у green и city не было вопроса о бюджете или типе жилья перед словами «доступно» и «best value».
