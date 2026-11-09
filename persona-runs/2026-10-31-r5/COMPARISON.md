# Persona runs 2026-10-31 r5: Close Knit + web против web-only (data API)

8 персон, те же реплики пользователя, что в раундах 2–4 (`turns.json`), те же WebSearch/WebFetch в обеих руках. У одной руки ещё прод-MCP Close Knit на 5ada4344 (PR #521, #522, #523, #525): `describe_data`, `query`, `get`, `get_places`, levels и facts в `find_areas`. Слепой судья на каждую персону оценил оба чата и проверил утверждения в вебе. Транскрипты лежат рядом: `<persona>-ck.md` и `<persona>-web.md`. Раунд 4: `../2026-10-30-r4/COMPARISON.md`.

Приёмка на момент прогона: 73 PASS, 7 FAIL (`persona-checks-cold-2.json`). Падают `M2-one-commute`, `M3-budget-fit-typed`, `m16-ofsted-dated`, `m11-puregym-seven-sisters`, `B3-house-intent`, `L-live-musts`, `V-verify-urls`.

## 1. Итог

- **Средняя оценка судьи: CK+web 7.375 (r4 7.5, −0.125), web-only 7.375 (r4 7.25, +0.125).** Отрыв 0.0 (в r4 было +0.25). Побед: CK 3, web 4, ничья 1 (в r4 4:3:1). CK выиграл article, swim и listing-check, web выиграл relocator, family, tech-dev и downsizer, landlord вничью.
- **mustsMet.** CK: all 4, some-fail 3 (relocator, tech-dev, downsizer), unclear 1 (swim). Web: all 6, some-fail 2 (tech-dev, swim). **beyondNamed:** CK 23 (2+10+2+2+3+2+2+0), web 17 (2+4+2+2+5+0+2+0).
- **Живой TfL включён частично.** `get_commute` отдаёт минуты, измеренные по TfL (relocator, article, tech-dev, family). `find_areas` по-прежнему ранжирует по модели: `L-live-musts` FAIL («KX 25 musts not measured or over: Haringey 032B modelled 24.1…»). У relocator это поставило на 1-е и 2-е место районы с 65 мин по замеру.
- **Проверенные утверждения.** CK+web: 46 подтверждено, 7 неверно, 24 не проверить, всего 77. Это **60 / 9 / 31 %** (r4 65 / 5 / 31). Web-only: 65 / 3 / 9 из 77, то есть **84 / 4 / 12 %** (r4 85 / 0 / 15). **Уверенно неверных: CK 8 (r4 8), web 3 (r4 3).** Из 8 ошибок CK 5 идут от данных инструмента: `get_places` дважды, `get` трижды.
- **Цели `docs/mcp-first.md`:**

  | цель | выполнена? | факт |
  |---|---|---|
  | ноль уверенно неверных у CK | нет | 8 |
  | ноль уверенно неверных из данных инструмента | нет | 5 |
  | wrong ≤ 3 % | нет | 9.1 % |
  | unverifiable < 25 % | нет | 31.2 % |
  | ноль нарушений must по TfL в 08:30 | нет | 2 финалиста (Leyton East 36 и 43–44 мин; Euston: 14 мин пешком до PureGym) и Sidcup/Welling на 65 мин в выдаче |
  | CK ≥ 7.5 | нет | 7.375 |
  | отрыв ≥ +0.5 | нет | 0.0 |
  | ноль таймаутов | нет | 2 (`query` на уровне LAD, 8000 мс) |
  | одна typical-цена на район | почти | `M3-one-price` PASS, но `M3-budget-fit-typed` FAIL: B&D 018B «out» при 400000 |
  | must-pass первого шортлиста ≥ 90 % | нет | судья не считал; провалы у relocator (Sidcup), swim (закрытый Crystal Palace), tech-dev (Paddington 27), downsizer (Victoria не посчитана) |
  | ≥ 2 новых района со всеми must на поисковую персону | нет | у 3 из 7 (article, landlord, family) |
  | меньше вызовов, чем в прошлом раунде | смешанно | landlord: было 192 `get_area_overview`, стало ≈ 37 страниц `query`; у swim ≈ 97 вызовов MCP |
  | p95 в пределах лимита (`DA-*`) | да | все `DA-W3` PASS, самый долгий 6.3 с |

- **Почему CK не вырос.** Новый data API дал то, чего у web нет: таблицу доходности по всем советам South East, официальное направление HPI и продажи по UPRN. Но три финала из восьми сломаны на must: Leyton East у relocator, Euston у tech-dev, Banbury у downsizer. 5 уверенных ошибок пришли из `get_places` и `get`. 429 был у 7 персон из 8.

## 2. Таблица персон

| persona | судья CK+web (r4→r5) | судья web-only (r4→r5) | winner | wrong claims CK / web (уверенно неверных) | почему (одна строка) |
|---|---|---|---|---|---|
| relocator (Priya, аренда, Canary Wharf) | 8→7 | 8→8 | web-only | 0 (0) / 0 (0) | Глубина у CK больше: crime по типам, таблица отказов линий, watch. Но финалист Leyton East идёт 36 мин, а от Francis Rd 43–44, при must 35. У web оба финалиста в 20 и 27 мин. |
| article-reader (FTB £450k, статья) | 8→8 | 7→7 | close-knit+web | 0 (0) / 1 (1) | CK через `get` hpi дал верное падение цен на квартиры Newham (−6.4 %, LR −6.3 %). Web написал «rising gently» на главный вопрос «покупаем на пике?». |
| landlord (Martin, BTL) | 8→8 | 8→8 | tie | 0 (0) / 0 (0) | CK: like-for-like доходность через `query` по всем советам SE, Article 4 в Ashford на 15 Oct 2026, flood и leasehold по LSOA. Web: реальные days to let от OnTheMarket. Силы уравновешены. |
| family-mover (Aisha & Dan, дом ≤ £750k) | 7→7 | 6→8 | web-only | 1 (1) / 1 (1) | У CK cut-offs за сентябрь 2026 и правило 11 Feb, но West Ham Park не «green», и CK ошибся, что WF меряет по пешему маршруту. Web: Highams Park и Chingford у Epping Forest, cut-offs за 2024. |
| tech-dev (Marco, аренда, KX) | 7→7 | 8→8 | web-only | 2 (2) / 0 (0) | У CK все районы в 22–25 мин при лимите 25. До PureGym от Euston 14 мин по маршруту, а `get_places` дал «Fitzrovia East» в 540 м. У web Angel и Finsbury Park в 10–12 мин, всё воспроизводится. |
| tech-family-swim (бассейн 50 m, дом ≤ £1m) | 8→7 | 7→6 | close-knit+web | 0 (0) / 1 (1) | CK перезапустил поиск с машиной как must, проверил cut-off, дал flood, шум и планирование. Web оставил Hornchurch с 29–31 мин езды. Первый шортлист CK весь у закрытого Crystal Palace. |
| downsizer (Linda, побережье/market town) | 6→7 | 7→8 | web-only | 1 (2) / 0 (0) | CK нашёл реальные 2-bed бунгало. Но финалист Banbury: «Hardwick Surgery 490 м» (вероятно, закрыта) и 2 пересадки до Croydon. У web GP из NHS search в 0.1–0.3 мили и прямые поезда. |
| listing-check (Sam, два листинга) | 8→8 | 7→6 | close-knit+web | 3 (3) / 0 (0) | CK ответил на всё: rail-шум, surface water 11 из 14, cut-offs 2024 по PDF совета, SDLT, watch. 3 мелкие уверенные ошибки из `get`: Article 4, число домов, даты Ofsted. У web нет шума и surface water. |
| **Среднее / итого** | **7.5→7.375** | **7.25→7.375** | **CK 3 : 4 web, 1 tie** | **7 (8) / 3 (3)** | |

### Вызовы по персонам (из `calls[]`)

Строки `calls[]` сгруппированы («x12»). Ниже: число строк / ошибок (`ok:false`) / сколько вызовов примерно стоит за строками.

| persona | CK: MCP | CK: web | CK: ошибок (из них 429) | web-only: строк / ошибок / ≈ вызовов |
|---|---|---|---|---|
| relocator | 22 строки, ≈ 31 | 6 строк, ≈ 12 | 4 (2) | 28 / 4 / ≈ 50 |
| article | 19, ≈ 48 (10 `get_commute`, 8 `assess_listing`) | 6, ≈ 8 | 4 + несколько 429 при повторах; 2 по вине ассистента | 18 / 5 / ≈ 50 |
| landlord | 9, ≈ 55 (≈ 37 страниц `query`) | 5, ≈ 15 | 3 (≈ 19 × 429, helper упал с traceback) | 37 / 6 / ≈ 55 |
| family | 18, ≈ 34 | 5, ≈ 15 | 4 (3 × 429 на `find_areas`) | 19 / 4 / ≈ 45 |
| tech-dev | 13, ≈ 30 (12 `get_places`) | 8, ≈ 15 | 2 (0) | 22 / 6 / ≈ 90 (28 точек Defra WMS) |
| swim | 15, ≈ 97 (≈ 40 `query` kind=school, 16 `search_places`, 21 `get_commute`) | 6, ≈ 16 | 2 (7 × 429, 5 не восстановлены) | 28 / 7 / ≈ 45 |
| downsizer | 15, ≈ 42 | 2, ≈ 20 | 3 (2 × 429) | 46 / 9 / ≈ 46 |
| listing-check | 20, ≈ 21 | 9 (+1 Read) | 4 (1 × 429) | 42 / 14 / ≈ 55 |
| **итого** | **131 строка MCP** | **47 строк web** | **26 ошибок; 429 у 7 из 8** | **240 / 55** |

Самый долгий одиночный вызов в CK — `find_areas`: 11.2 с (family), 10.8 (relocator), 10.5 (landlord). Таймауты `query`: 8.2 с (landlord). У web основные ошибки — 403, 404, 410, 429, бинарные PDF, captcha EA и порталы, которые игнорируют фильтры.

### Новые инструменты в руке CK

| tool | кто использовал | помогло? |
|---|---|---|
| `describe_data` | relocator, landlord, swim, downsizer, listing | **Да, дёшево** (0.1–1.4 с). Подсказал темы и поля; landlord по нему построил запросы, listing нашёл `nearby-sales` |
| `query` | relocator (custom:indie-cafes), article (lsoa в msoa), landlord (≈ 37 страниц по LAD), swim (≈ 40 school near) | **У landlord — главный выигрыш:** доходность like-for-like по всем 64 советам SE (у web 13 вручную). Но таймаут на 6 полях, 10 строк на страницу, ≈ 19 × 429. У swim дорогой перебор школ с 429. У relocator бесполезно: сотни районов с share 1, без числа кафе. Подсказка из nav у article падает без metric |
| `get` | все 8 | **Да, главный источник:** ренты ONS за сентябрь (relocator, tech-dev, landlord совпали с ONS), market-by-type и hpi (article: верное направление по Newham), safety/noise/flood/pipeline (swim, article, listing), `nearby-sales` по uprn (listing: продажи на Bellenden подтверждены). **Но 3 уверенные ошибки:** нет Article 4, 3 дома на SE15 4QY, Ofsted 2012/2018. Ещё: 10 ids обрезают списки, flood не на LAD, `similar` invalid-query, `admissionEvidence` везде unavailable |
| `get_places` | relocator, family, tech-dev, swim, downsizer | **Смешанно.** Дал названия кафе, пабов и залов, но **2 уверенные ошибки:** PureGym «Fitzrovia East» в 540 м и Hardwick Surgery в 490 м, вероятно закрытая. Ещё: «Forest Business Park» как парк, M&S Café как супермаркет, не больше 10 результатов без total, `sports_club` unknown-field, `id` не принимается |
| levels и facts в `find_areas` | relocator, family, swim | **Вредно в одном месте:** fact «65 мин measured» стоит в той же строке, что и скор по 35.2 мин rail-estimate. Tier-caveat противоречит tier (swim) |

## 3. Что Close Knit даёт сверх интернета

1. **Таблица по всему региону одним инструментом.** landlord: `query` по LAD дал 3-bed ренту против цены terraced по каждому совету SE, перцентили 5-летнего роста ренты и crime. Web собрал 13 районов вручную, а судья отметил, что это «not a full scan». В r4 на это ушло 192 `get_area_overview`.
2. **Официальная динамика цен, а не рекламная.** article: `get` hpi дал Newham flats −6.4 % и Hackney −3.2 %, судья по UK HPI CSV подтвердил −6.3 % и −2.3 %. Web на тот же вопрос «на пике ли мы» ответил «rising gently» (уверенная ошибка). Это решило победу.
3. **Данные по соседству.** Crime по типам (relocator: drugs 9.5 против 5.4), доля домов в шуме ≥ 55 дБ, flood по полосам и surface water по postcode (listing: 11 из 14 High), leasehold share, стройки в 1 км (article: ~1,650 домов), конфликт Article 4 / HMO (landlord). У web по шуму и surface water почти везде пусто: Defra viewer, captcha EA, paywall FloodRadar.
4. **Продажи по адресу.** listing: `get uprn nearby-sales` дал ряд сделок на Bellenden Road, Rightmove и Housemetric подтвердили.
5. **Проверка листинга одним вызовом.** `assess_listing` у relocator, landlord, family, swim, article и listing дал £/m² против местной медианы того же типа и SDLT. Web считал вручную по продажам на улице: хорошо, но дольше.
6. **Watch.** `build_watch_spec` у relocator, family, swim и listing. Web везде ответил, что фоновый поиск сделать не может.
7. **Свежий месяц.** Ренты за сентябрь 2026 теперь совпадают с ONS у relocator, tech-dev и landlord (`m2-rent-fresh` PASS). В r4 web здесь выигрывал.

## 4. Где интернет лучше или CK уверенно ошибается (с проверкой судьи)

**Уверенно неверное у CK (8):**

| персона | утверждение | что на самом деле (судья) | источник |
|---|---|---|---|
| tech-dev | Euston NW1: «PureGym, Fitzrovia East W1T: 540 m, 9 min» | ближайший PureGym (Tottenham Court Road) в 14 мин по маршруту, «Fitzrovia East» не найден; must 12 мин провален | **tool**: `get_places` brand PureGym, по прямой |
| tech-dev | адрес PureGym TCR — Cavendish Mews North | это Great Portland Street (W1W 6LA), TCR на 145 Tottenham Court Rd | ассистент (WebSearch) |
| downsizer | «Doctor: Hardwick Surgery, about 490 m (8 minutes)» в ходах 2–3 | закрытие обсуждали в 2018, в планировании 2023 — «former Hardwick Surgery»; `get` health сам даёт 1,610 м | **tool**: `get_places` doctors против `get` health |
| downsizer | Chiltern до Marylebone 51 мин | из Banbury 56–57; 51 — обратное направление | ассистент |
| family | «the councils measure the walking route» | Newham — да, Waltham Forest — по прямой до ворот | ассистент |
| listing | «There is no Article 4 direction recorded there» (E17 4PP) | planning.data: 3 зоны Article 4 (A4D768–770) | **tool**: `get` planning |
| listing | в SE15 4QY только 3 дома (101/103/105) | на Rightmove 21 адрес, много квартир | **tool**: `get pc sections homes` |
| listing | The Winns «Good (2012, old)», Belham «Good 2018» | инспекции 25 Jan 2023 и 11 Jun 2024 | **tool**: `get` schools, Ofsted без свежей даты (`m16-ofsted-dated` FAIL) |

**Где web лучше:**
- **Must в финале.** relocator: web заложил 35 мин, оба финалиста по 20 и 27 мин. CK сам расширил лимит до 45 и взял Leyton East. tech-dev: у web запас 10–12 мин и проверенные запасные маршруты; у CK все 22–25. downsizer: у web прямые поезда через East Croydon; у CK Banbury с 2 пересадками и ~2.5 ч.
- **Бриф с первого раза.** family: «greener» дал у web край Epping Forest; у CK West Ham Park на 11-м перцентиле nature. swim: первый шортлист CK весь у закрытого Crystal Palace.
- **Официальные сервисы, которые проверяются.** downsizer: NHS service search — GP с приёмом новых пациентов. landlord: OnTheMarket days to let, то есть voids, о которых спрашивал Martin; у CK этих данных нет. tech-dev: police.uk, Defra WMS Lnight, ONS — всё воспроизвелось.
- **Проверяемость.** У CK не проверить 31 %, у web 12 %. Почти все «unverifiable» у CK — «specialist small-area data».

**Уверенные ошибки web (3), для честности:** Newham «rising gently» против −4.6 % по UK HPI (article); «2025–26 таблиц нет», хотя брошюра WF 2027 вышла в окт 2026 (family); Ilford 15 мин на машине до LAC при 18 мин free-flow (swim).

## 5. Находки раунда 4: исправлено / осталось / хуже

| # | Находка r4 | Статус | Доказательство r5 |
|---|---|---|---|
| B1 | районы с проваленным must в выдаче | **Частично** | `B1-clear-fails-out` PASS. Но relocator: Sidcup East и Welling на 1-м и 2-м месте при лимите 40, скор по rail-estimate 35.2, а fact в той же строке — 65 мин measured |
| 429 | rate limit | **Хуже** | 7 персон из 8 (в r4 — 4). landlord ≈ 19, helper упал с traceback; swim 7, из них 5 не восстановлены; Retry-After по-прежнему не виден |
| Verifiability | 30.7 % unverifiable | **Осталось** | 31.2 %; `V-verify-urls` FAIL (Redbridge 029C school 137418: None) |
| M1 | standing не по fit | **Осталось** | tech-dev: noise 4 не меняет порядок, budget держит вес 0.61; family: Leyton South 84.4 при «meets 1 of 6» |
| M2 | модель против TfL | **Осталось, разошлось в обе стороны** | `M2-one-commute` FAIL (Newham 004B 33 против 36, 017A 32 против 28); tech-dev Paddington 22 → 27; relocator Haggerston 34 у `get_commute` против 27 у TfL live; `L-live-musts` FAIL |
| M3 | одна цена, цена по типу | **Частично исправлено** | `M3-one-price` и `M3-within-first` PASS; `M3-budget-fit-typed` FAIL (B&D 018B). Цены по числу спален нет (swim) |
| M4/M5 | `assess_listing` от медианы | **Осталось** | article: без площади берёт 70 m² × £/m² всех типов; Sebert Rd «below −15.8 %», хотя £400k выше типичной квартиры £355k. С площадью (listing) работает |
| B3 | house intent | **Осталось** | `B3-house-intent` FAIL (нет Highams Park и Woodford в топ-20) |
| M6 | `indie-cafes` | **Хуже** | relocator: сотни LSOA/MSOA делят share 1, числа кафе нет |
| M7 | `find_similar_areas` | **Исправлено** | article: `cheaper` дал Tooting West, New Cross Gate, Ladywell, Hornsey East |
| M8 | имена советов | **Исправлено частично** | `m8-borough-names` PASS; лимит в 3 совета остался (downsizer — 3 захода) |
| M10 | flood по postcode | **Держится** | listing SE15 4QY 11 из 14; swim и article по LSOA |
| M11 | места | **Хуже** | `get_places` дал 2 уверенные ошибки (Fitzrovia East, Hardwick Surgery), бизнес-парк как парк, M&S Café; Crystal Palace NSC снова принят без флага закрытия; `m11-puregym-seven-sisters` FAIL (11.8 мин) |
| Пешие минуты | по прямой | **Осталось** | tech-dev: Euston 9 мин по прямой против 14 по маршруту |
| GP из одного источника | | **Осталось** | downsizer: `get` health 1,610 м против `get_places` 490 м, а `find_areas` берёт второе |
| `assess_listing` | нужен полный postcode | **Осталось** | tech-dev проверил 3 листинга, downsizer 1; relocator: 333 Kingsland Rd ушёл в соседний De Beauvoir без предупреждения |
| Рента | август, нет квартилей | **Месяц исправлен** | `m2-rent-fresh` PASS (2026-09); квартилей нет (tech-dev) |
| Admissions | год и cut-off | **Лучше у ассистента, инструмент без изменений** | family взял сентябрь 2026 из PDF Newham и WF; `admissionEvidence` unavailable у всех школ (family, listing) |
| Клубы | | **Лучше у ассистента** | swim нашёл таймтейбл NUEL 05:30; `get_places sports_club` по-прежнему unknown-field |
| £/sq ft по сделке | | **Частично** | listing: `nearby-sales` по uprn плюс Housemetric 257 Bellenden £992/sq ft |
| Ofsted без даты | | **Хуже** | теперь уверенная ошибка (Winns 2012, Belham 2018); `m16-ofsted-dated` FAIL |
| m5 | имена полей | **Осталось** | `priorities.id/criterion` вместо `factor` у 6 персон; `property_type terraced` отклонён; схема в helper обрезана на 1,500 символов |
| Lnight | | **Осталось** | listing: только Lden |
| Тайминги, размер | | **Размер исправлен, таймауты вернулись** | `P1-13` PASS (19,599 B); `query` LAD 8000 мс timeout ×2 |
| Crystal Palace (blocker r4) | | **Осталось** | swim: весь первый шортлист снова у закрытого бассейна |

## 6. Баги инструментов (blocker → minor)

### Blocker

| tool | input | проблема | персоны |
|---|---|---|---|
| MCP transport / helper | ≈ 10 вызовов подряд; ≈ 37 страниц `query` LAD; ≈ 40 `query kind=school` | HTTP 429 без Retry-After; helper падает с traceback; 5 запросов у swim потеряны | 7 из 8 (кроме tech-dev) |
| `find_areas` | rent 2300, 1 bed, Canary Wharf transit max 40 soft | Скор по rawValue 35.2 мин (rail-estimate), а fact в той же строке — 65 мин measured TfL; Sidcup East и Welling на 1-м и 2-м месте | relocator |
| `find_areas` / `search_places` | places any_of [LAC, Crystal Palace NSC] | Закрытый бассейн принят (poolLengthM null, facilitiesVerified false); весь первый шортлист на нём | swim |

### Major

| tool | input | проблема | персоны |
|---|---|---|---|
| `get_places` | near Euston NW1 (51.52723,−0.14309), brand PureGym | «PureGym Fitzrovia East W1T» в 540 м / 9 мин; реальный ближайший в 14 мин по маршруту → уверенная ошибка | tech-dev |
| `get_places` против `get` health | uk:lsoa:E01028444 category doctors | Hardwick Surgery в 490 м (вероятно, закрыта), а `get` health — ближайшая полная практика 1,610 м; `find_areas` взял 490 м → уверенная ошибка | downsizer |
| `get` (planning) | E17 4PP, Lloyd Park | «нет Article 4», а planning.data даёт 3 зоны | listing |
| `get` (schools) | uk:lsoa:E01004460, E13/E17 LSOAs sections schools full | `admissionEvidence.kind` unavailable у всех школ; Ofsted без свежей даты (Winns 2012 против 2023) | family, listing |
| `query` | level lad, scope london, 6 полей rent/price | Таймаут 8000 мс (и с 2 полями) | landlord |
| `query` / custom | saved custom:indie-cafes, scope london и 7 боро | Сотни районов с share 1, без числа мест; 1 кафе = «fully independent» | relocator |
| `get_commute` | places [{lat 51.5159715, lng −0.1305125, label Tottenham Court Road}] | Маршрут кончается 10-минутной прогулкой до «WeWork, LONDON»: +10 мин к door-to-door | article |
| `assess_listing` | E7 0NQ, asking 400000, 2 bed, без площади | Берёт 70 m² × £/m² всех типов: «below −15.8 %» при цене выше типичной квартиры | article |
| `find_areas` | places с soft Waitrose 10 мин, top_n 8 | «Every listed area scores 0», вернулось 3 района | tech-dev |
| `find_areas` | South East, London Victoria transit | «not scored (no data)» у 7 из 10; rail-estimate Deal 123–158 против реальных ~85 | downsizer |
| `find_areas` против `get_commute` | `M2-one-commute`; uk:lsoa:E01033593 | Две цифры на один вопрос: Paddington 22 → 27 (must 25), Newham 004B 33 → 36 | tech-dev, приёмка |

### Minor

| tool | input | проблема | персоны |
|---|---|---|---|
| `query` | level lad scope South East | 10 строк на страницу: 7 вызовов на поле | landlord |
| `query` | {level: lsoa, scope: uk:msoa:E02000910} из nav `get` | «name a metric to filter or sort by» | article |
| `get` | 10 lad ids, market-by-type detail full | Списки обрезаны до первого элемента, секция home выброшена (лимит 40 секций) | landlord |
| `get` | ids 3 MSOA, sections [similar] | «similar: invalid-query», хотя nav сам предлагает этот вызов | article |
| `get` | uk:lad:E07000105 select flood | flood не поддержан на LAD; ownership выключен флагом; hmo/pipeline пустые вне Лондона | landlord |
| `get` | pc:SE15 4QY sections homes | 3 дома при 31 в summary → уверенная ошибка | listing |
| `get` | pc:SE15 4QY select nearby-sales | Только uprn; нужен лишний `search_places` | listing |
| `get` | select layers.census-age-65-plus; rgn/lad census | unknown-field (didYouMean rent), census layers пустые для rgn/lad | downsizer |
| `get` (schools) | uk:lsoa:E01003563 radius 1500 | 3 primaries, пропущен Elmhurst, который `query kind=school` нашёл в 800 м | swim |
| `get` (hpi) | Hackney Jul 2026 | £605,729 −2.7 % против LR £611,321 −1.7 % (ревизия) | article |
| `get_places` | near uk:lsoa:E01001773 category cafe | Максимум 10, total нет; `id` не принят, нужен `near` | relocator |
| `get_places` | near uk:lsoa:E01004448 category park | «Forest Business Park», «Wembley Park» в E17 | family |
| `get_places` | brand M&S | M&S Café и ресторан как супермаркет | tech-dev |
| `get_places` | category sports_club | unknown-field, хотя `find_areas` его принимает | swim |
| `find_areas` | priorities [{id}], property_type terraced | Схема требует `factor`; terraced отклонён; в helper схема обрезана на 1,500 символов | 6 персон |
| `find_areas` | noise 4 | Порядок не меняется, budget держит вес 0.61 | tech-dev |
| `find_areas` | ranges census-accommodation-flat | invalid-profile, хотя `list_metrics` слой отдаёт | family |
| `find_areas` | LAC transit 25 must | Caveat «tier unverified» при tier met у всех; borough fits 0 | swim |
| `find_areas` | Addiscombe East, top_school 100 | 46-минутная прогулка названа «coverage gap» | swim |
| `find_areas` | 10 LAD ids | Не больше 3 боро | downsizer |
| `get_commute` | Liverpool Street pin | +7–8 мин пешком до «1 Liverpool Street» | family |
| `get_commute` | uk:lsoa:E01001773 → Canary Wharf | 34 мин с 2 пересадками против TfL live 27 мин с 1 | relocator |
| `assess_listing` | ME16 8DQ, OX16 9QX | `hpi.londonChange` и `londonPercentile` равны regionChange для South East | landlord, downsizer |
| `assess_listing` / `search_places` | 333 Kingsland Road E8 | Ушёл в LSOA De Beauvoir (crime 132 против 40.5) без предупреждения | relocator |
| `get_listing_search_links` | uk:lsoa:E01001773; bungalow | Титул «· E2», а поиск по E8; OnTheMarket игнорирует bungalow | relocator, downsizer |
| `search_places` | St Marys Road Burgess Hill; Marlborough Road, Forest Gate | Leatherhead; town-mismatch; улица без postcode | downsizer, swim |
| `rate_answer` | rating 5 по последнему callId | received:false, callId unknown; ratePrevious «not-stored» | listing |

## 7. Следующий раунд

1. **Rate limit до r6.** Бюджет на сессию под паттерны landlord (≈ 40 страниц `query`) и swim (≈ 40 school-запросов). Retry-After должен доходить до клиента. Helper ждёт, а не падает. Страница `query` — 50 строк, мультиполе на LAD — меньше 3 с. Приёмка: 200 вызовов подряд и 20 параллельных без 429 и таймаута.
2. **`find_areas` ранжирует по замеру, если он есть.** Если в строке есть measured TfL fact, скор и must считаются по нему. Включить живой TfL в `find_areas` (`L-live-musts`, `M2-one-commute`). Пины назначения ставить на станцию: без WeWork у TCR и без «1 Liverpool Street». Приёмка: Sidcup East и Welling не проходят Canary Wharf ≤ 40; Paddington W2 не проходит KX ≤ 25; Haggerston у `get_commute` в пределах 2 мин от TfL live.
3. **Места: один проверенный источник.** GP только из действующих практик NHS ODS: Hardwick Surgery out, E01028444 → 1.6 км, и тот же ответ в `get`, `get_places` и `find_areas`. PureGym по списку филиалов: нет «Fitzrovia East», Seven Sisters ≤ 10 мин. Флаг закрытия у Crystal Palace NSC. Парки без «Business Park». M&S Café не супермаркет. Пешие минуты по маршруту. Приёмки — входы из раздела 6.
4. **Факты в `get`, которые дали уверенные ошибки.** Article 4 из planning.data (E17 4PP → 3 зоны). Ofsted с датой последней инспекции (`m16`, Winns 2023). `pc homes` со всеми адресами (SE15 4QY ≥ 21). `admissionEvidence` из PDF советов: Newham 2027 guide, WF 2027 brochure с cut-offs 2024–2026. Полный список школ в радиусе (Elmhurst).
5. **Эргономика data API.** `factor` принимает алиас `id`; `property_type` принимает terraced. Приходит полная схема, без обрезки на 1,500 символов. `get` на 10 ids без обрезки списков. flood на LAD. `similar` и nav-подсказки рабочие. `get_places` с total и `sports_club`. `indie-cafes` с минимальным числом мест (null, если меньше 5). `rate_answer` принимает callId из ответа.
6. **`assess_listing` без площади** сравнивает с typical-ценой того же типа и числа спален, а не с 70 m² × все типы. Предупреждает, если postcode ушёл в соседнюю LSOA. Метка `londonChange` вне Лондона заменена. Приёмка: E7 0NQ £400k не «below-local».
7. **Playbook skill.** Не расширять must пользователя (35 не становится 45). «Greener» = фильтр по nature. Минуты от места называть только с маршрутом. Факт из `get_places` о GP или зале перед рекомендацией сверить с официальным источником (NHS search, сайт сети). Cut-off называть с годом.
8. **Протокол.** Реплики, слепой судья и KPI оставить. Судье добавить колонки «источник ошибки: tool / ассистент» и «must-pass первого шортлиста». В `calls[]` писать по строке на вызов, чтобы считать вызовы на ответ. Цель r6: ноль уверенных ошибок из данных инструмента, wrong ≤ 3 %, CK ≥ 7.75, отрыв ≥ +0.5.
