# Прямые рейсы в My match: план (2026-10-30)

Критерий My match «рядом аэропорт с прямыми рейсами в <город>» (Пальма PMI, Барселона BCN, Малага AGP, Аликанте ALC…). Минуты = дорога до аэропорта + запас на аэропорт + время в полёте. Потолок `PLACE_CEILING_MINUTES = 120` (`api/area_api/match_model.py`) действует только на наземное плечо. Код не пишется: сначала борд и решение владельца по лицензии CAA.

## 1. Источники (проверено 2026-10-30)

| Источник | URL | Формат, период | Лицензия | Решение |
|---|---|---|---|---|
| CAA UK airport data, **Table 12.1 «Intl Air Pax Route Analysis»** | годовой: https://www.caa.co.uk/data-and-analysis/uk-aviation-market/airports/uk-airport-data/uk-airport-data-2025/annual-2025/ (CSV https://www.caa.co.uk/Documents/Download/24007/87fb7670-4e10-4aeb-942d-509238aa25a1/17509, 340 KB); месячный: https://www.caa.co.uk/data-and-analysis/uk-aviation-market/airports/uk-airport-data/uk-airport-data-2026/august-2026/ (CSV …/26836/b61a64e5-6594-4741-9e56-8dd672c053dd/17878, 217 KB) | CSV (+PDF). Годовой: 2025 (rundate 25/02/2026). Месячный: последний **2026-08** (rundate 14/10/2026), сентябрь 2026 ещё 404. Лаг ≈ 6 недель | Сайт CAA: «you may not reproduce them for publication»; иное использование «subject to the approval» CAA (https://www.caa.co.uk/about-us/request-information/copyright-information/). OGL не заявлен: CAA не Crown body | **Основной**, но за флагом до письменного разрешения CAA (Aviation.Intelligence@caa.co.uk) |
| CAA Table 12.2 / 12.3 | там же | внутренние UK-маршруты | то же | Не нужен (только заграница) |
| Eurostat `avia_par_<cc>` (напр. `avia_par_es`): маршруты партнёрский аэропорт ↔ главные аэропорты страны ЕС | https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/avia_par_es | JSON/SDMX API; месяцы по **2024-12**, годы по 2024 (обновлено 2025-11-19). UK-аэропорты есть как партнёры (`ES_LEPA_UK_EGKK`) | CC BY 4.0: «licensed under the Creative Commons Attribution 4.0 International licence» (https://ec.europa.eu/eurostat/web/main/help/copyright-notice) | **Запасной** при выключенном флаге CAA (только направления в ЕС/ЕЭЗ, данные на 1,5–2 года старше); сверка CAA |
| OurAirports `airports.csv` | https://davidmegginson.github.io/ourairports-data/airports.csv (12,7 MB, обновляется каждую ночь; описание https://ourairports.com/data/) | CSV; поля `ident, type, name, latitude_deg, longitude_deg, iso_country, iso_region, municipality, scheduled_service, icao_code, iata_code, gps_code` и др. | «All data is released to the Public Domain» | **Да**: IATA/ICAO, координаты, поиск по городу |
| OpenFlights `routes.dat` | https://openflights.org/data.php | CSV | ODbL; маршруты «ceased providing updates in June 2014» | **Нет**: данные 2014 г. |
| Wikidata P521 «scheduled service destination», P113 «airline hub» | https://query.wikidata.org/ | SPARQL | CC0 | **Нет**: у LGW всего 2 значения P521; P113 — хабы авиакомпаний, не маршруты |
| OAG, Cirium, Aviation Edge, FlightAware, расписания авиакомпаний | — | платно / закрытые условия | — | Вне рамок |

### Доказательство (файлы в scratchpad `flights/`)

| Маршрут | Период | Всего | Регулярные | Чартер | Прошлый период |
|---|---|---|---|---|---|
| Gatwick → Palma de Mallorca | 2025 (Table 12.1 annual) | **683 890** | 571 253 | 112 637 | 725 857 (2024, −5,8 %) |
| Gatwick → Palma de Mallorca | 2026-08 (monthly) | 123 962 | 96 570 | 27 392 | 109 020 (2025-08) |
| Сверка: Eurostat `ES_LEPA_UK_EGKK` | 2024 | 725 184 | — | — | совпадает с CAA 2024 (725 857) в пределах 0,1 % |

В Пальму в 2025 г. летали 30 UK-аэропортов (Manchester 735 711, Gatwick 683 890, Bristol 483 310 …).

### Поля CSV

| Файл | Поля |
|---|---|
| annual | `rundate, report_period, region_num, foreign_region, foreign_country, uk_group, uk_apt, foreign_apt, ty_t_pax, ty_s_pax, ty_c_pax, ly_t_pax, ly_s_pax, ly_c_pax, pc_change` |
| monthly | `rundate, this_period (YYYYMM), foreign_region, foreign_country, UK_airport, foreign_airport, total_pax_this_period, total_pax_scheduled_this_period, total_pax_charter_this_period, total_pax_last_period, …, total_pax_percent` |

Аэропорты в CAA — **названия, не коды** (`GATWICK`, `PALMA DE MALLORCA`, `TENERIFE (SURREINA SOFIA)`, два написания `CASTELLON`). Нужен ручной справочник `deploy/flights/caa_airport_iata.csv` (`caa_name, iata`): 534 зарубежных названия в 2025, черновик автоматом по OurAirports (`name`/`municipality` + `iso_country`), остаток руками; новое название без кода валит загрузку.

## 2. Выбор направления

| Шаг | Правило |
|---|---|
| Поиск | По городу, названию аэропорта или IATA: OurAirports `municipality`, `name`, `iata_code`, только `scheduled_service = yes` и `type ∈ {large_airport, medium_airport}` |
| Город с несколькими аэропортами | «Barcelona» = BCN; Girona GRO и Reus REU предлагаются отдельно. Группа «любой аэропорт города» — по `municipality` + ручной список (London, Milan, Paris) |
| Только достижимые | В подсказках только аэропорты с активным маршрутом из Англии (раздел 3) |
| Значение в профиле | IATA направления (`PMI`); в ссылке `#profile` — тот же код |

## 3. «Прямой рейс»

| Параметр | Значение по умолчанию | Зачем |
|---|---|---|
| Окно | последние 12 опубликованных месяцев (сейчас 2025-09 … 2026-08), сумма месячных Table 12.1 | годовая таблица отстаёт до 14 мес. |
| Прямой маршрут | ≥ 3 месяцев полёта за 12 мес. (решено 2026-10-30: «раз в неделю или чаще») | отсекает разовые чартеры и бизнес-джеты |
| Месяц полёта | ≥ 1 200 пассажиров в месяце (≈ рейс туда-обратно в неделю, ~150 мест) | маска месяцев `months_flown` |
| Сезонный | летали < 10 из 12 месяцев | метка «сезонный: май–окт» |
| Возможно закрыт | 0 пассажиров в последних 3 месяцах, хотя раньше круглый год | метка «рейс мог прекратиться» |
| Чартер | хранить доли регулярных и чартерных; маршрут только из чартеров помечается «в основном чартер / турпакеты» | чартерное место может не продаваться отдельно |

Оценка 2025 по годовой таблице: 2 374 строки по 22 английским аэропортам, 1 551 маршрут ≥ 5 000 (Gatwick 218, Heathrow 211, Stansted 200, Manchester 193 …).

## 4. Из чего минуты

`total = ground + buffer + block`, все в минутах, округление до 5.

| Часть | Как считается | Потолок |
|---|---|---|
| `ground` | p50 из сборки `deploy/routing/` (`travel_time_hub`) от области до хаба аэропорта; режим из профиля (машина / общественный транспорт); вне часа пик, если есть такой `arrival_band` | **120** (`PLACE_CEILING_MINUTES`); дальше аэропорт не считается |
| `buffer` | по умолчанию **120** (регистрация, досмотр, посадка, выход в пункте назначения); настраивается 60–180 | нет |
| `block` | `40 + 0,075 × d_km`, `d_km` — дуга большого круга (haversine, R = 6 371 км) по координатам OurAirports. 0,075 мин/км ≈ 800 км/ч, 40 мин — руление, набор и снижение | нет |

| Пример | `d_km` | `block` | Реально по расписанию |
|---|---|---|---|
| LGW → PMI | 1 309 | 138 | ≈ 2 ч 15 |
| LGW → BCN | 1 109 | 123 | ≈ 2 ч 05 |
| LGW → AGP | 1 645 | 163 | ≈ 2 ч 45 |
| MAN → ALC | 1 681 | 166 | ≈ 2 ч 45 |

Из нескольких аэропортов с маршрутом берётся минимум `total`. Нет аэропорта с маршрутом в пределах 120 мин наземного плеча → критерий исключает область (как правило «out of any route's reach»).

## 5. Аэропорты-хабы (Англия)

Координаты и коды — OurAirports (`latitude_deg`, `longitude_deg`, `iata_code`); точка — центр аэродрома, привязка к сети как у прочих хабов (`HUB_SNAP_KM` = 2,0; для ж/д-аэропортов `station_id` станции аэропорта). `hub_id = apt:<IATA>`, `commute_hub.kind = airport`, `major = true`.

| IATA | ICAO | Аэропорт (CAA `uk_apt`) | Ж/д или метро | Маршрутов ≥ 5 000 (2025) |
|---|---|---|---|---|
| LGW | EGKK | GATWICK | Gatwick Airport | 218 |
| LHR | EGLL | HEATHROW | Elizabeth line, Piccadilly | 211 |
| STN | EGSS | STANSTED | Stansted Airport | 200 |
| MAN | EGCC | MANCHESTER | Manchester Airport | 193 |
| BHX | EGBB | BIRMINGHAM | Birmingham International | 124 |
| LTN | EGGW | LUTON | Luton Airport Parkway + DART | 120 |
| BRS | EGGD | BRISTOL | автобус | 109 |
| NCL | EGNT | NEWCASTLE | Tyne and Wear Metro | 66 |
| LBA | EGNM | LEEDS BRADFORD | автобус | 64 |
| LPL | EGGP | LIVERPOOL (JOHN LENNON) | автобус | 62 |
| EMA | EGNX | EAST MIDLANDS INTERNATIONAL | автобус | 54 |
| BOH | EGHH | BOURNEMOUTH | автобус | 32 |
| LCY | EGLC | LONDON CITY | DLR | 24 |
| SEN | EGMC | SOUTHEND | Southend Airport | 19 |
| EXT | EGTE | EXETER | автобус | 18 |
| NWI | EGSH | NORWICH | автобус | 14 |
| SOU | EGHI | SOUTHAMPTON | Southampton Airport Parkway | 7 |
| NQY | EGHQ | NEWQUAY | автобус | 6 |
| MME | EGNV | TEESSIDE INTERNATIONAL AIRPORT | Teesside Airport (редкие поезда) | 6 |
| HUY | EGNJ | HUMBERSIDE | автобус | 3 |

Не хабы: BIGGIN HILL (бизнес-авиация), BLACKPOOL (1 маршрут), Doncaster DSA и Carlisle CAX (нет в 2025). Аэропорт появляется в хабах автоматически, когда у него есть маршрут ≥ N. Cardiff CWL и шотландские — позже, когда сеть выйдет за Англию.

## 6. Хранение

| Таблица | Поля | Размер |
|---|---|---|
| `airport` | `iata PK, icao, name, municipality, iso_country, lat, lon, ourairports_id, source_release_id` | только аэропорты из маршрутов + английские, ≈ 600 строк |
| `airport_route` | `source_release_id, uk_iata, foreign_iata, period_start, period_end, pax_12m int, pax_scheduled_12m int, pax_charter_12m int, months_flown smallint` (битовая маска 12 мес.), `seasonal bool, maybe_ended bool, source text` (`caa` / `eurostat`); PK `(source_release_id, uk_iata, foreign_iata)` | ≈ 1 600 строк |
| `deploy/flights/caa_airport_iata.csv` | `caa_name, iata` (в репозитории) | ≈ 550 строк |

ETL: `deploy/tools/etl_flights.py` (качает 12 месячных CSV, OurAirports, при флаге off — Eurostat), миграция `airport` + `airport_route`, `source_release` как у остальных источников. В API отдаются только флаги маршрута (есть / сезон / месяцы) и минуты; число пассажиров не показывается.

## 7. Обновление

| Что | Когда |
|---|---|
| CAA monthly Table 12.1 | раз в месяц, после ~15-го числа (август 2026 вышел 14/10/2026); окно сдвигается на месяц |
| OurAirports | вместе с CAA (ночной дамп) |
| Eurostat (запас) | раз в квартал |
| Охрана | загрузка падает, если маршрутов < 80 % прошлого релиза или есть `caa_name` без IATA (как data-refresh guards) |

## 8. Что видит пользователь (оговорки)

| Оговорка | Текст (кратко) |
|---|---|
| Данные прошлые | «По пассажирам CAA за сен 2025 – авг 2026; не расписание» |
| Сезон | «Сезонный: май–окт» |
| Мог закрыться | «Летом не летал — проверьте у авиакомпании» |
| Чартер | «В основном чартер / турпакеты» |
| Время | «Время полёта оценено по расстоянию; запас на аэропорт 2 ч» |
| Источник | атрибуция ниже |

## 9. Флаг

Сайт публичный с 2026-10-27, значит неуказанные флаги выключены. Строка для `FLAGS.md`, раздел **Licence**:

| Flag | Default | Status | What it unlocks | Blocker |
|---|---|---|---|---|
| `CLOSE_KNIT_FLIGHTS_CAA` | off | planned (`api/area_api/feature_flags.py`, `docs/flights-2026-10/plan.md`) | Direct-flight routes from CAA Table 12.1 (last 12 months, all destinations); off, the criterion runs on Eurostat routes (EU/EEA only, older period) and says so | CAA written approval to publish derived route facts (copyright page: no reproduction for publication; ask Aviation.Intelligence@caa.co.uk) |

С флагом off ключи `routeSource`, `period` остаются, CAA-маршруты = null, клиент показывает Eurostat-вариант или «нет данных по направлению».

## 10. Строки для `DATA-LICENCES.md` (не правлю, только список)

| Source | Publisher | Licence | Used for | Attribution / conditions |
| --- | --- | --- | --- | --- |
| UK airport data, Table 12.1 International Air Passenger Traffic Route Analysis (monthly, last 12 months) | UK Civil Aviation Authority | CAA copyright, [site terms](https://www.caa.co.uk/about-us/request-information/copyright-information/): no reproduction for publication without CAA approval | Which English airports fly direct to a destination, months flown, seasonal flag (`airport_route`, `deploy/tools/etl_flights.py`); passenger counts are not served | "Source: UK Civil Aviation Authority, UK airport data." Behind `CLOSE_KNIT_FLIGHTS_CAA` (off) until CAA approves. |
| Air passenger transport routes between partner airports and main airports (`avia_par_es`, `avia_par_pt`, …) | Eurostat | [CC BY 4.0](https://ec.europa.eu/eurostat/web/main/help/copyright-notice) | Fallback direct-flight routes to EU/EEA airports while the CAA flag is off; cross-check of CAA | "Source: Eurostat (avia_par_*), CC BY 4.0; aggregated by Close Knit." |
| OurAirports `airports.csv` | OurAirports (David Megginson and contributors) | Public domain | Airport names, IATA/ICAO codes, coordinates for hubs, destination search and great-circle flight time | "Airport data: OurAirports (public domain)." |

## 11. Другие страны потом

| Что | Как переносится |
|---|---|
| Модель | та же: `airport_route` с `uk_iata` → обобщить в `origin_iata`; `ground + buffer + block` не зависит от страны |
| Маршруты из ЕС | Eurostat `avia_par_<cc>` по каждой стране (CC BY 4.0) — одна загрузка на все страны ЕС/ЕЭЗ |
| Маршруты вне ЕС | национальные статистики (US BTS T-100 — public domain; у других — проверять лицензию отдельно) |
| Аэропорты | OurAirports глобальный |

## 11a. Решения 2026-10-30 (по исследованию, что ищут люди)

| Вопрос | Решение | Основание |
|---|---|---|
| Лимит | **A**: минуты до аэропорта, по умолчанию 60, слайдер 15–120 | «аэропорт в пределах часа» хотела половина из 1 255 покупателей (Overseas Guides, 2013); семья-релокант: «аэропорт с рейсами в CDG не дальше 2 ч» (docs/research/london-housing-criteria-2026-10) |
| Запас на аэропорт | фиксированные 2 ч, только в строке «от двери до места» | рекомендация Gatwick (gatwickairport.com, checking-in FAQ); Which?: большинство аэропортов отказались от 3 ч |
| Сезонные рейсы | считаются, месяцы показываются | на Пальму зимой до −90% рейсов (A Place in the Sun): без сезонных пропадает большинство вариантов |
| Прямой рейс | раз в неделю или чаще (месяц ≥ 1 200 пассажиров; маршрут ≥ 3 таких месяцев; круглый год ≥ 10) | для покупателей частота рейсов важнее (A Place in the Sun) |

## 12. Открытые вопросы владельцу

| Вопрос | Предложение |
|---|---|
| Писать в CAA за разрешением | да, письмо с описанием: публикуем только «есть маршрут / месяцы», не числа |
| Порог и запас `buffer` | решено 2026-10-30: месяц ≥ 1 200, маршрут ≥ 3 месяцев; запас 120 мин фиксирован |
| Пускать на Eurostat, пока CAA молчит | да, с подписью периода |
