# Exploration run 2026-10-31 x1: Close Knit + web против web-only

6 персон исследуют данные о местах в Англии: рейтинги, «где лучше / хуже», топы по региону и городу. Дом никто не выбирает. Обе руки получили одни и те же реплики (`turns.json`) и одинаковые WebSearch/WebFetch, у одной руки дополнительно был прод-MCP Close Knit. Слепой судья на каждую персону оценил оба чата и сверил рейтинги с официальной статистикой. Транскрипты: `<persona>-ck.md` и `<persona>-web.md`. Раунд с поиском дома для сравнения: `../2026-10-30-r4/COMPARISON.md` (CK 7.5 против web 7.25, wrong 5 % против 0 %).

## 1. Итог

- **Средняя оценка судьи: CK+web 7.0, web-only 6.17** (отрыв +0.83, в r4 было +0.25). **Победы 3 : 3.** CK выиграл school, price и london (у london разрыв 8 против 3), web выиграл crime, green и city, каждую с перевесом в 1 балл.
- **Проверенные утверждения.** CK+web: 23 подтверждено, 6 неверно, 18 не проверить, из 47 → **49 / 13 / 38 %** (в r4 было 65 / 5 / 31). Web-only: 37 / 1 / 3 из 41 → **90 / 2 / 7 %**. **Уверенно неверные ответы: у CK в 4 персонах из 6 (crime, school, price, green), у web в 1 (city).**
- **rankingsRight.** CK: yes 1, partly 3, unclear 2. Web: yes 2, partly 2, no 1 (london), unclear 1.
- **scope.** CK отвечал по всей Англии во всех 6 персонах; london-curious спрашивала только про Лондон, и обе руки остались в Лондоне. Web: england 5, partial 1 (school: нет P8/A8 и нет таблицы по советам).
- **metricHonest = true у обеих рук во всех 6 персонах.** Метрики и периоды названы, пробелы раскрыты. Ошибки CK — это устаревший релиз, медиана по LSOA вместо доли помещений и одна неверная оговорка про BTP, а не скрытые подмены.
- Вывод: CK даёт ответы там, где интернет выдаёт только ссылки (london, school), но точность фактов у него хуже. Каждое шестое проверяемое число у CK оказывается неверным или устаревшим, и почти все такие числа взяты из производных данных инструмента.

## 2. По персонам

| persona | судья CK+web | судья web-only | winner | wrong CK / web | почему |
|---|---|---|---|---|---|
| crime-explorer | 7 | 8 | web | 1 / 0 | В CK нет метрики по типу преступления: топ собран из top-5 типов у 50 LSOA. Нет ставки для Лидса и сравнения с Англией. Оговорка «BTP не входит в police.uk» неверна. У web — district-таблица count и per 1,000, а числа police.uk совпали с перепроверкой судьи один в один. |
| school-explorer | 7 | 5 | CK | 1 / 0 | CK ответил на все 6 вопросов числами: top-20 KS2, P8/A8 по Лидсу и Манчестеру, доля Outstanding по советам, ранжир Севера. Web подтвердил только 12 из 20 школ и не дал ни P8/A8, ни таблицы. Ошибка CK: A8 за 2024/25 назван последним, хотя KS4 2025/26 вышел 15.10. |
| price-analyst | 8 | 7 | CK | 3 / 0 | Ответ CK на «падает сейчас» свежее: Price Paid по Aug 2026, падение подтверждено и медианой, и HPI, порог 500+ продаж, Rightmove Oct. Но CK взял HPI из релиза July, а не Aug, и 3 числа по советам разошлись на 0.5–2 п. |
| green-explorer | 6 | 7 | web | 1 / 0 | В CK «зелень» = OSM-парк в LSOA, поэтому в топе города, а персоне нужна сельская местность. Gigabit «по совету» — это медиана LSOA (Northumberland 94.8 % против 82.1 % у Ofcom). Web: density-прокси, все числа ONS ELS сошлись. |
| london-curious | 8 | 3 | CK | 0 / 0 | CK дал рейтинг с цифрами на каждый вопрос: кафе, деревья трёх видов (count / per ha / per 1,000), шум против ночной жизни, dog parks, возраст жилья. Сумма деревьев совпала с GLA. У web ни одного рейтинга: поиск был недоступен с первого запроса. |
| city-ranker | 6 | 7 | web | 0 / 1 | Crime per resident у CK на уровне MSOA правильная, пробел GMP взят из changelog. Но фильтр поставил в топ Garforth, Guiseley, Morley (187/1000) и Darnall, а «best value» посчитан по цене за м², а не по аренде. Web дал районы для молодых специалистов и реальные asking rents, но ошибся с годом остановки GMP (2019). |

## Вызовы по рукам (из `calls[]`)

Записи в `calls[]` — это группы вызовов («x30», «pages 1-15», «x48 councils»), а не отдельные вызовы. Ошибкой считается `ok: false`.

| persona | CK+web: записи (CK / web) | ошибки CK / web | web-only: записи | ошибки |
|---|---|---|---|---|
| crime-explorer | 18 (14 / 4) | 7 / 1 | 12 | 3 |
| school-explorer | 27 (19 / 8) | 4 / 4 | 21 | 9 |
| price-analyst | 15 (10 / 5) | 2 / 1 | 16 | 3 |
| green-explorer | 18 (14 / 4) | 4 / 2 | 19 | 4 |
| london-curious | 12 (8 / 4) | 0 / 2 | 23 | 10 |
| city-ranker | 27 (23 / 4) | 5 / 1 | 17 | 6 |
| **итого** | **117 (88 / 29)** | **22 (25 %) / 11** | **108** | **35 (32 %)** |

- **HTTP 429 не виден в ok/fail.** Почти у каждой «успешной» CK-записи были ретраи. london-curious: около 380 отказов из примерно 600 попыток, и 15 ответов 429 пришли с exit 0, как успешные. school: 429 держался около 70 минут. crime: группы lad/rgn ждали по 107 с, затем фейл.
- **WebSearch почти не работал.** Общий бюджет в 200 поисков на ход был исчерпан. В CK-руке не прошёл ни один поиск. В web-only прошло 6 поисков на всех: crime 2, school 2, price 1, green 1, london 0, city 0. Остальное получено через WebFetch по известным URL.
- **Какие инструменты CK использовал:**
  - `describe_data`, `query`, `get` — все 6 персон;
  - `search_places` — crime, green, london, city;
  - `get_places` — green, london, city;
  - `rank_schools` (legacy) — school;
  - `find_areas` (legacy) — city.

  Не использовались `get_area_metric`, `rank_areas_by_metric`, `get_home_prices`, `get_rent_levels`, `evaluate_custom_criterion`.

## 3. Что Close Knit даёт для исследования данных сверх интернета

1. **Ранжирование по всей Англии одним запросом.** `query(level lad|msoa|lsoa, scope england, sort …)` выдаёт таблицу, которую в вебе пришлось бы собирать из десятков страниц или из XLSX больше 10 MB. Примеры: 295 советов по HPI 5y и типам жилья (price), 62 северных совета по школам и цене (school), 33 боро по деревьям и build-age (london).
2. **Школьные данные на уровне школы.** `rank_schools` даёт KS2 и P8/A8, minCohort, Ofsted с датами, долю Outstanding по советам и admissions «first choice not offered». У web DfE CSCP отвечает 403, findmyschool — 429, Ofsted MI больше 10 MB, и в итоге у него только сторонний топ Telegraph.
3. **Малые территории.** Crime per 1,000 на LSOA и MSOA с разбивкой по типам против региона (Leeds City Centre 825.5 против 108.3), шум Defra 55 dB по домам, gigabit по LSOA, деревья GLA per ha. В вебе таблиц такого уровня нет.
4. **Подсчёт мест.** `get_places` с полным пейджингом позволил посчитать независимые кафе по брендам, dog parks, пабы и бары в MSOA. В вебе ни одного такого числа не нашлось (london: 8 против 3).
5. **Готовые декомпозиции.** `market-by-type` вместе с `hpi.types` раскладывает изменение на mix shift и реальное изменение цен (County Durham: медиана −1.7 %, HPI +4.8 %). Отделение «настоящих» падений с 500+ продаж — то, что нужно журналисту.
6. **Честные caveats в конверте:** registration lag (72 % объёма), региональный слой как медиана боро, период и уровень территории. Судья везде отметил metricHonest.

## 4. Где интернет лучше или CK уверенно ошибается

- **Свежесть релизов.** CK отдаёт HPI July 2026, хотя Aug вышел 21.10, поэтому K&C −14.1 против −12.4, Westminster −20.7 против −19.4, Hastings −1.0 против −1.6, Durham +4.8 против +4.4. Школьный ответ не знает о KS4 2025/26 (15.10). Web берёт последний релиз прямо с gov.uk.
- **Медиана LSOA выдаётся за число по совету.** Gigabit Northumberland 94.8 % против 82.1 % у Ofcom, и «почти весь NE 95–100 %». Групповые значения в `query` с фильтрами считаются только по LSOA, прошедшим фильтр (Morley 97.5 против 187.0). На уровне совета web с ONS ELS точнее.
- **Прокси не совпадает с намерением персоны.** «Green» как наличие OSM-парка поднимает наверх города. Механический фильтр city-ranker выбирает пригороды и районы с высокой преступностью. «Best value» посчитан по цене за м², а не по аренде.
- **Официальная цитируемость.** Медианы CK — его собственный расчёт из Price Paid. Журналисту нужны ONS-таблицы (YE Mar 2026), и web их дал.
- **Неверная оговорка из общих знаний:** «BTP не входит в police.uk». Источник этой ошибки — модель, а не данные.
- **Нет данных у CK, есть у police.uk.** Theft from the person по типу, Leeds-wide rate и сравнение с Англией web посчитал сам из police.uk и ONS-населения.
- Web сильнее и там, где CK покрывает тему слабо: district-level crime с count и per 1,000 (scOS), asking rents по районам (Zoopla), population density.

## 5. Каких инструментов или данных не хватило

| Нужно | Где упёрлись (tool + input) | Что добавить |
|---|---|---|
| Рейтинг по типу преступления | `describe_data(query "theft from the person")` пусто; `query(sort crime-theft-from-the-person)` unknown-field; `get(select safety.types.theft-from-the-person)` unknown-field | Метрики `crime-<type>` (count, per 1,000) на lsoa/msoa/lad, сортируемые в `query`; полный список типов в `safety.types`, а не top-5 |
| Crime по городу или региону | `query(level msoa, scope uk:lad:E08000003 / "North West" / uk:lad:E08000012, crime)` → error coverage | Разрешить любой scope внутри Англии; `coverage` только там, где данных реально нет (GMP) |
| Crime на уровне LAD, региона, Англии | `get(uk:lad:E08000035, sections safety)` → invalid-query; `query(level lad/rgn, crime)` → 429 и timeout | Агрегаты crime на lad, rgn и england, чтобы сравнение «Лидс против Англии» шло одним вызовом |
| История crime дольше 12 мес | `query change` → no-period | Ряды за 36 мес (окно police.uk) на lad/msoa |
| Школы в `query` со значениями | `query(kind school, fields [...])` → только rank и percentile; `get(school, select ks2-rwm-expected)` unknown-field | Значения измерений в строках и в `get` школы; фильтр `ofsted` и `level lad` (группировка по совету) |
| Доля Outstanding по советам | 48 вызовов `rank_schools(council X)`; `saved school:legacy-outstanding` без поля council | `query(kind school, level lad, group count/share by ofsted)` |
| Официальный регион | `query(level rgn, sort hpi-change-5y)` → timeout 8 s; `get(rgn, select hpi)` unsupported | Официальный региональный HPI в слое rgn вместо медианы боро; `hpi` для kind rgn |
| Свежий HPI | Релиз `src-hmlr-uk-hpi-2026-07` при уже вышедшем Aug | Ингест HPI в день выхода и поле `release`/`latestAvailable` в ответе |
| Изменение цены с фильтром | `query(filter price-per-square-metre change {years 1, max 0})` → 295 из 296 «подходят», в строках нет значений change | Корректный фильтр по change и значения в строках |
| Зелень вне Лондона | `nature-score` только London; `query(places park within_m 800, scope england)` → too-broad (5,000) | Доля зелёной площади (Sentinel-2) по Англии; ONS park access; категория woodland |
| Gigabit по совету | `query(level lad, gigabit)` даёт медиану LSOA | Доля помещений Ofcom на lad, взвешенная по premises |
| Аренда по районам | `get(4 LADs, rent layers)` — только council-wide PIPR | Asking rents и новые аренды по msoa или почтовому сектору |
| Поиск города | `search_places("Manchester city centre M1" / "Leeds city centre")` → no-match | Алиасы «<city> city centre» к MSOA центра |
| Старые коды | `query(scope uk:lad:E08000019)` → not-found | Redirect со старых кодов LAD (Sheffield E08000019 → E08000039) |

## 6. Баги инструментов (blocker → minor)

**Blocker**
1. **HTTP 429 на проде под одновременными прогонами.** Лимит 2000, Retry-After 1–3 s, у school около 70 мин отказов, у london около 380 из 600 попыток. Часть 429 приходит как JSON-тело с exit 0, и вызов выглядит успешным (london, city).

**Major**
2. `query` crime с любым scope кроме `england` → `error coverage`, хотя у LSOA в Liverpool L1 и Bristol BS1 значения crime есть (crime, city).
3. `query(kind school)` молча игнорирует `ofsted` и `level`: total остаётся 9,491, Good тоже попадают. Без sort падает с «rank schools by a measure», даже если передан phase. `fields` игнорируются.
4. `get(school)` не отдаёт значений результатов ни в одной секции; `select <measure>` → unknown-field.
5. `find_areas(local_authorities [...])` принимается, но игнорируется: поиск идёт по всей Англии (city).
6. Региональный слой `hpi-change-5y` — медиана боро (London 6.2 %), а в том же ответе `hpi.regionChange.5y` — официальное значение (3.9 %). Два разных числа под одним именем.
7. `query` с `filter … change {years:1, max:0}` возвращает 295 из 296 «подходящих», значения change в строках нет.
8. `query scope "South West"` (по имени) → timeout 8 s два раза; по `uk:rgn:E12000009` ответ приходит за 0.5 s. `query(level rgn, sort hpi-change-5y)` тоже timeout.
9. Групповые значения `query` с фильтрами — медиана только по прошедшим LSOA, а в defs об этом не сказано. Из-за этого искажены и gigabit, и crime (Morley 97.5 против 187.0).
10. Crime для Newcastle только за период 2025-12, а для Leeds и Sheffield за 2026-08. Города сравниваются на разных окнах без явного предупреждения.

**Minor**
11. `get(select layers.crime)` → unknown-field, хотя `describe_data` указывает `get: layers.crime`. `layers.typical-price` для lad → unknown-field.
12. `get(uk:lad:…, sections safety)` → unavailable, invalid-query.
13. `safety.types` содержит `anti-social-behaviour`, хотя метрика crime его исключает. MSOA с `sections:safety` даёт 3 типа, с `select` — 5.
14. Multi-id `get` в compact-режиме обрезает build-age до 3 эпох, нужен `detail=full`. Батч из 9–10 id упирается в бюджет 10 s, и регион или LSOA выпадают с «not read within 10 s».
15. `query(page_size 50, 3 fields)` выбрасывает `typical-price` («Facts outside the filters and sort were left out»).
16. Шум Stoke Newington North: 51.0 % в `get` summary и 57.4 % в строке `query`, обе подписаны как noise %.
17. `get_places`: дубли OSM и Overture (The Sele дважды), `total` лежит вне `value` и пропадает при 0 результатов; дистанции считаются от центроида MSOA.
18. `custom:indie-cafes` считает только `amenity=cafe`, а сети в основном в `coffee_shop`, поэтому у 15 боро ничья на 100 %.
19. `search_places`: city centre → no-match; у Jesmond нет станций Metro.
20. `rank_schools` limit не больше 200 (у Lancashire 563 школы); у `saved school:legacy-outstanding` нет поля council.
21. Старый LAD-код Sheffield → not-found без redirect.

## 7. Что сделать

1. **Rate limit (blocker).** Дать отдельную квоту трафику команды (`X-Close-Knit-Team: 1`, клиенты `ck-*`), чтобы параллельные persona-прогоны не душили друг друга. Helper `ckmcp.py` должен падать на 429 с ненулевым exit, а не отдавать JSON-тело. Приёмка: прогон 6 персон параллельно без единого 429.
2. **Crime по типу и по любому scope.** Метрики `crime-<offence>` (count, per 1,000) на lsoa/msoa/lad/rgn/england и сортировка в `query`. Убрать `error coverage` для scope внутри Англии. Агрегаты на lad/rgn. Failing-тест: `query(level lad, scope uk:rgn:E12000002, sort crime-theft-from-the-person)` возвращает строки, а Manchester помечен как без данных.
3. **Свежесть релизов.** Ингест HPI, KS4 и KS2 в день публикации. В каждом ответе поле `release` и флаг «есть новее». Acceptance-check: price-analyst отвечает по Aug 2026, school знает KS4 2025/26.
4. **Число по территории = официальная доля.** Для lad и rgn отдавать взвешенные доли (gigabit по premises Ofcom, официальный региональный HPI) вместо медианы LSOA. Медиану подписывать как `median of LSOAs`. В defs явно сказать, что групповые значения с фильтром считаются только по прошедшим строкам, или отдавать whole-area рядом.
5. **Школы в `query`.** Значения измерений в строках, рабочие `ofsted`-фильтр и `level lad` (count и share по совету), `get(school, select …)`. Иначе снятие `rank_schools` 30.11 оставит school-explorer без ответа.
6. **Тихие игноры → ошибки.** `find_areas.local_authorities`, `query(kind school).ofsted/level`, `filter change` должны либо работать, либо возвращать `invalid-arguments`. Scope по имени региона должен резолвиться так же быстро, как по коду. Добавить redirect со старых LAD-кодов.
7. **Зелень и аренда по Англии.** Green share (Sentinel-2) за пределами Лондона и ONS park access на lad/msoa. Asking rents по msoa. Это закрывает слабые места green и city.
8. **Промпт и навык для режима «исследование».** Без запроса не подменять намерение прокси (парк как «зелень», цена за м² как «аренда»). Проверять, что фильтр не тянет в топ районы, противоречащие персоне. Не писать оговорки об источниках из общих знаний (BTP). Добавить персону-чек: ноль уверенно неверных в exploration-прогоне.
