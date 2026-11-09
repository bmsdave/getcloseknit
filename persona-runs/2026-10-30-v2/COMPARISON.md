# Persona runs 2026-10-30 v2: Close Knit + web против web-only

8 персон, по два чата в каждой, оба с чистым контекстом: `close-knit+web` (прод-MCP после c121e343 плюс WebSearch/WebFetch) и `web-only`. Транскрипты лежат рядом (`<persona>-ck.md`, `<persona>-web.md`). Прогон «до» (`../2026-10-30/SUMMARY.md`) шёл только через Close Knit, без web.

Как читать сравнение. Реплики симулированного пользователя в двух руках расходятся: Tom & Jess в web-руке ездят в Canary Wharf и King's Cross, Sam смотрит дом на Ardleigh Road и ездит в Old Street. Поэтому это сравнение качества ответов, а не A/B на одинаковых репликах. Web-рука работала «по-инженерному»: curl к TfL Journey API, к data.police.uk и в `__NEXT_DATA__` Rightmove, разбор PDF через pdftotext, от 16 до 50 вызовов. Обычный ассистент, у которого есть только WebFetch, до такого уровня не дойдёт.

## 1. Итог

- **Средние оценки: CK+web 6.5/10, web-only 6.25/10, до фиксов 5.9/10** (тогда CK без web). Рост с 5.9 до 6.5 частично даёт сам web, а не только фиксы.
- По моей оценке ответов CK+web выиграл 6 персон из 8 и ни одной не проиграл; ещё в 2 ничья. По самооценкам разрыв меньше (+0.25): web-рука получила честные 6–7 за то, что каждая цифра у неё со ссылкой.
- **Главное, что Close Knit даёт сверх интернета:** crime на жителя на уровне LSOA с составом преступлений, Defra noise, flood по источникам и по UPRN, `assess_listing` с той же категорией жилья и поимкой соседней LSOA, KS2 и first-choice-not-offered по школам, и всё это за 1–2 с. Web не смог получить flood (капча GOV.UK) в 6 руках из 8 и не нашёл никакого источника по шуму. Crime у него везде остался сырыми счётчиками в радиусе.
- **Главное, где CK мешает:** он уверенно отдаёт неверные сигналы, которые ассистенту приходится перебивать web-данными. Rail-estimate проходит must (Bexley «43 мин» при реальных 67–69), «within budget» стоит при медиане дома £1.24–1.39m, `indie-cafes` даёт 1.0 при нуле кафе, Crystal Palace показан как работающий 50m-бассейн, улица в Истборне резолвится в Кент. Скорость починена: таймаутов нет, самый медленный вызов шёл 12.9 с.

## 2. Таблица персон

| Персона | CK+web | web-only | Было (до фиксов, CK only) | Кто выиграл и почему |
|---|---|---|---|---|
| Priya, relocator, аренда, Canary Wharf | 7 | 7 | 6 | Ничья. CK сильнее в её главном страхе: он поймал Crosslet Vale с crime ×3.7 и «SE10», который на деле Lewisham. Но итоговая квартира у CK-руки едет 36 мин при лимите 35, и шортлист тянуло в Bexley/Bromley. Web нашёл Adolphus St за £1,900 во всех лимитах, маршрут домой в 23:30 и ловушку room-only. |
| Tom & Jess, FTB £450k, читатели статьи | 7 | 7 | 7 | CK+web. Конкретнее: crime по улицам (QRP 47 против центра Peckham 120), шум для Sweden Gate, Evan Cook Close с lease/SC/EPC и £/m² против local. Первый шортлист CK при этом опасен: 10 rail-only пригородов, «43 мин» при реальных 61–72. LISA-ловушку нашли обе руки. |
| Martin, landlord BTL | 6 | 6 | 6 | Ничья. CK дал HPI по типу и borough-ренты, то есть защитимый like-for-like yield, а также flood surface water и crime-rate. Web дал licensing B&D и Article 4 в Medway, net yield и flood zone. Обе руки yield посчитали вручную. CK испортил доверие оценкой «70 мин» до Gillingham при реальных 36. |
| Aisha & Dan, семья, дом ≤£750k | 6 | 6 | 6 | CK+web, с оговоркой. rank_schools (KS2 и first-choice miss) вместе с PDF Redbridge ответили на «попадём ли». Crime на жителя сработал, а web со счётчиками в круге чуть не выбрал Chingford, потому что половина круга приходится на лес. Но CK отсёк Highams Park оценкой 47 мин при реальных ~35, а web сделал его фаворитом. |
| Marco, tech dev, аренда, KX | 6 | 6 | 4 | CK+web. Из жёстких требований CK закрыл шум (Defra) и gigabit (доля по LSOA). Web не закрыл ни то, ни другое, зато нашёл закрытие PureGym Farringdon по выходным. Ранжирование CK было непрозрачным: Angel пропал из-за ошибки в данных по M&S. |
| Tech family, 50m pool, дом ≤£1m | 7 | 6 | 5 | CK+web. Проверить «top-100 primary» смог только CK (rank_schools, 1,265 школ, #100 = 88%); у web DfE отдаёт 403, Sunday Times за paywall. Но CK сам построил первый список вокруг закрытого Crystal Palace, и спас только web. |
| Linda, downsizer, побережье | 6 | 6 | 6 | CK+web. Flood (её deal-breaker), шум и нагрузка на GP закрыты; у web flood остался непроверенным из-за капчи, а шум не нашёлся вообще. Web лучше справился с бунгало и назвал GP, которые принимают пациентов. CK завёл её улицу в Кент, а must до Victoria выкинул все 193 прибрежных района. |
| Sam, проверка двух листингов | 7 | 6 | 7 | CK+web. Вердикт по квартире теперь сравнивается с квартирами (−2%, n=36), есть p25/p50/p75, flood по UPRN, шум ж/д, KS2. Web дал хорошую цифру для торга (оффер £490–500k под порог SDLT £500k), но flood и шум ж/д остались неизвестны. CK не увидел прямой Thameslink: 40 мин вместо ~20. |
| **Среднее** | **6.5** | **6.25** | **5.9** | CK+web: 6 побед, 2 ничьи, 0 поражений |

## 3. Что Close Knit добавляет сверх интернета (по частоте)

1. **Crime на 1,000 жителей на уровне LSOA с перцентилем и составом (8 из 8).** Web во всех 8 руках имел только сырые счётчики police.uk в радиусе 1 мили или в боксе 1 км, и сам называл это ненадёжным: Bermondsey завышен London Bridge, Chingford занижен лесом. Сравнение «выбирай улицу, а не postcode» (Peckham Rye 120 против Queens Road 47) web дать не может.
2. **`assess_listing` (7 из 8).** Сравнение с той же категорией жилья по £/m², SDLT (FTB, additional и порог £500k везде посчитаны верно), вопросы агенту. Главное: он ловит, что адрес лежит в другой LSOA. Примеры: Crosslet Vale (crime ×3.7), Acer Heights («SE10» на деле в Lewisham), Remington St (91-й перцентиль), Kings Ave (Woodford Wells), Regent Rd (Gillingham Central), Broadview Close (Willingdon, 5,900 пациентов на GP).
3. **Flood по источникам и по дому (6 из 8).** `get_flood_risk` с UPRN снял «high» в headline у Sam (дом very-low/low). Web в 6 руках упёрся в капчу или в форму GOV.UK, у EA только названия warning areas.
4. **Шум (Defra round 4) по доле домов (6 из 8).** Web не нашёл ни одного читаемого источника по шуму (tech-dev, listing-check, downsizer). Почти все решения про «quiet» у CK-руки опираются на эти цифры.
5. **Один вызов вместо ручной сборки шортлиста (6 из 8).** `find_areas` совмещает бюджет, must-commute, парк, школу и crime. В web-руке «one combined score» записан как missing (family, tech-dev, swim). Web тратил 25–50 вызовов на то, что CK делает за 3–6.
6. **Школы (3 из 3, где важны).** KS2 RWM, `admissions-first-choice-not-offered`, место в London-wide ранге. У web DfE compare-school-performance отдаёт 403, рейтинги противоречат друг другу.
7. **Пакет района из `get_area_overview`.** HPI по типу против региона, leasehold share, build era, council tax по band, GP на 1 км и пациенты на GP, gigabit share, NO₂, conservation area. Для landlord HPI по типу разоблачил flat-mix в «yield-сайтах» (3.4% против 6.7% на один город).
8. **Ссылки на порталы с фильтрами и `build_watch_spec`.** Готовые URL, которые WebFetch читает (тип house теперь проходит), и schedulePrompt.

## 4. Где интернет лучше или Close Knit мешает

**Где web лучше:**
1. **National Rail (6 из 8).** Gillingham → Bromley South 31–44 мин против 70 у CK. Eastbourne/Worthing → Victoria 79–93 против 106–118. Peckham Rye → Farringdon через Thameslink ~20 против 40. Highams Park 24–25 мин в поезде против «47». Bexley/Thornton Heath 61–72 против rail-estimate «43–45». Время отправления (смена в 06:00, возврат в 23:30) есть только в TfL API.
2. **Факты о конкретном объекте.** Бассейн Crystal Palace закрыт с 2020. PureGym Farringdon закрыт на выходных. M&S стоит на 3-7 Liverpool Rd. Лот на аукционе, «room only» вместо 1-bed. Lease, service charge, EPC и floor area берутся только из листинга.
3. **Правила и деньги.** Порог LISA £450k (с 29.10.2026 штраф 20%), Renters' Rights Act, licensing и Article 4 вне Лондона, GOV.UK SDLT как подтверждение.
4. **Admissions.** Last distance offered есть только в PDF советов, и обе руки шли за ним в web.
5. **GP по названию и «accepting new patients»** (NHS).
6. **Реальные ставки новой аренды** с Rightmove: N1 1-bed с медианой £2,250 против borough-средней CK £2,178 для любой LSOA Islington.

**Где CK активно мешает (ассистент, слепо доверившийся ему, ошибся бы в 6 из 8 прогонов):**
- Tom & Jess: первый список прошёл must 45 мин по rail-estimate, реальность 61–81 мин.
- Aisha & Dan: Winchmore Hill «within budget» при медиане дома £1.241m. Wanstead и Snaresbrook так же. Highams Park отсечён ошибочно. Stanley Rd «+21.7%» при реальных ~+2%.
- Tech family: первый шортлист построен вокруг закрытого бассейна. SE3 «within» при £1.389m. Crime как must опустил самые безопасные районы вниз.
- Linda: must до Victoria выкинул всё побережье. Улица в Истборне ушла в Кент без предупреждения. Tunbridge Wells получил время до «Victoria», куда его поезда не ходят.
- Marco: Angel пропал из топ-10 из-за M&S «17.5 мин» (на деле ~100 м от Waitrose) и непрозрачного порядка.
- Sam: Peckham «40 мин», а это фактически ~20.

**Неподкреплённые утверждения в ответах:**
- CK-рука Marco заявила «There's no exclude this borough». Это неверно: `exclude_boroughs` есть, family и relocator им пользовались. Значит, параметр плохо находится.
- CK-рука Tom & Jess объяснила расхождение QRP фразой «planner starts from the area's centre point, while Close Knit counts from the neighbourhood's centre». Это бессмыслица.
- Web-рука: сводки поиска выдумали «E17 8HN £368k, −13%» и «Crystal Palace Q1 2029», но агент сам их пометил. Остальное в web-руках помечено как general knowledge честно.

## 5. Старые находки: статус

| # | Было | Статус | Доказательство |
|---|---|---|---|
| B1 | must-place не фильтрует без зон | **Частично.** Для TfL-районов must работает, для National Rail нет | relocator: Bexley на #3–4 с «31–32 min (estimate)». article-reader: «all 10 picks 'met' 45 min… get_commute 73–81, TfL 61–72», во 2-м раунде 9 из 10 так же. Проверка B1-priya: «Bexley… none verified:true» |
| B2 | brand/sports_club таймаут 120–165 с | **Исправлено** | Marco: brand Waitrose 8.9 с, Waitrose+M&S 3.7 с. Swim: any_of двух бассейнов 1.5 с. Максимум по всем прогонам 12.9 с |
| M1 | score насыщается, порядок «дешевле первым» | **Осталось в новой форме** | Marco: «rankBasis says 'standing'… #1 has standing 36 and #4 has 76». Linda: rank 1 при 50.5 и rank 2 при 34.1 стоят выше 75.5/68.7. Priya: после custom rankBasis переключился на score, Shortlands со score 0 и standing 86.7 на #8. Неявный affordability берёт 0.41–0.61 веса (Marco, family) |
| M2 | headline commute ≠ example route | **Осталось** | Priya: 36 против 28. Marco: 22 против 26, Gillespie 16 против 26 при `legs []`. Swim: 47 против 31. Roding: 42 при example с 19 мин пешком от центра MSOA, хотя overview пишет 7 мин. Sam: 40 при маршрутах 49/56 с `legs []`. Проверка M2 прошла на одном маршруте и проблему не ловит |
| M3 | цены расходятся, тип жилья не учтён | **Частично.** Одна typical-цена между тремя инструментами есть (M3-one-typical-price ok) | Swim: typicalPrice в overview £567k (все типы), в find_areas £756k (дома). Family: Roding £975k (LSOA, все типы, n=11) против £717k (MSOA дома, n=67). Проверка M3-house-over-flat FAIL (Lambeth 024E/034E) |
| M4 | assess_listing сравнивал со всеми типами | **Исправлено для исходного случая, появился новый** | Sam: «in-line −2% vs £8,371/m² (36 flat sales)», было −14.4%. Новое: без floor area verdict считается от ballpark 90 m², хотя в том же ответе есть медиана того же типа. Stanley Rd +21.7% против ~+2%, Moorland Rd «in line» при +10% к медиане, Grassington +52.8% при 70 m² |
| M5 | вне Лондона commute null или по прямой | **Частично.** Теперь estimate с `nationalRailNotModelled`, а не null, но цифры неверные | Martin: Gillingham → Bromley South 70 против 36. Linda: 106–118 против 79–93, `emptiedBy place:london-victoria` на 193 районах. Проверка M5-eastbourne FAIL (116 мин) |
| M6 | indie-cafes «no data» | **Хуже: теперь маскирует отсутствие данных** | Priya: «value 1.0 / percentile 51… counts a:0 b:0 (zero cafés counted, yet '100% independent')». Tom & Jess: тот же 1.0/51 у всех. Проверка M6 «5 of 5 valued» зелёная, но значения бессмысленные |
| M7 | find_similar_areas cheaper не дешевле, разброс по Лондону | **Частично.** «Cheaper» теперь строгий, география не учитывается | Tom & Jess: 1 район, «50 dropped as cheaper». Family: «West Hendon, Brixton, Hanwell, Sudbury… ignores commute». Sam: W3, SW4, KT1, SE8 |
| M8 | нет region filter | **Исправлено** | Martin: `regions london+south east` дал Portsmouth/Medway. Linda: South East без Croydon. Остаётся: нет «coast/east/NE», семье понадобились 20 `exclude_boroughs` |
| M9 | нет OR между местами | **Исправлено** | Swim: `any_of[LAC, CPNSC]` работает. Но Waitrose OR M&S в одном месте всё ещё нельзя: «places.2.brand Input should be a valid string» |
| M10 | flood highestBand неверный | **Частично** | Проверка M10 FAIL (нет sourceName). В транскриптах UPRN-band работает (Sam). Headline «rivers and sea high» строится по 1.55% земли (Sam). find_areas пишет 2.5% домов, overview 11.75% земли (Linda) |
| M11 | площадки не находятся | **Исправлено для площадок, новые промахи** | LAC и CPNSC находятся (LAC с типом «gym»). no-match: «St Thomas' Hospital», «Surrey House, Rotherhithe Street», «Gillingham Kent» |
| m1 | тройное тире в slug | **Исправлено** | проверка m1 ok. Но `name Field required` у 5 персон из 8 |
| m2 | `medianMonthlyRent` хранит average | **Частично** | Martin: «'medianMonthlyRent' is a deprecated alias for an average»: поле осталось, помечено |
| m3 | evaluate_custom_criterion по всей Англии | **Осталось** | Priya: good-coffee best: Birmingham B2, Shrewsbury. `top_n` не больше 5 |
| m4 | шум в search_places | **Частично** | «Liverpool St» теперь даёт станцию (проверка M11 ok). «Lewes» вернул Prittlewell. «Broadview Close, Eastbourne» ушёл в TN25 Kent |
| m5 | имена полей и ошибки pydantic | **Осталось** | `q` против `query`, `ks2RwmExpected` против `ks2-rwm-expected`, `property_type` house/terraced, `must_haves` string, `factor` против criterion, `area_id` против `area_ids`, у Marco 6 ошибок валидации. Проверка A3 ok, ошибка теперь указывает на top_school |
| m6 | overview для арендатора отдаёт цену покупки, london-поля вне Лондона | **Осталось** | Priya: «market=rent still returns estimate.estimatedPrice £355,000». Linda и Martin: `londonChange` = regionChange для Worthing/Portsmouth. Проверка P1-13 FAIL: overview 33.5 KB при лимите 20 KB |
| m7 | nearest park не тот | **Частично** | проверка Peckham ok, Beckenham FAIL. Новое: Epping Forest и Hollow Ponds не считаются парком, у Wanstead Flats в разных ответах sizeClass «district» и «local» |
| m8 | flood sourceName null | **Осталось** | проверка M10 FAIL |
| m9 | rate_previous с битым callId | **Не смержено** (#478) | проверка WS3 m9 FAIL, как и ожидалось |
| m11 | station-access 23–24 мин = fit 1.0 | **Осталось** | Linda: «Rochester 24.4 min walk scored fit 1.0». Martin: station-access 19 мин против 7 мин пешком в overview |
| m13 | get_home_prices по улице | **Исправлено** | Sam: p25/p50/p75 по 109a Bellenden Rd и по 120 Pretoria Ave |
| m14 | нет friendly title | **Исправлено, но титулы вводят в заблуждение** | две соседние LSOA с одним названием «Greenwich Town & Park · SE10» отличаются по crime в 3.7 раза. «Brockley East & St Johns» на деле Deptford Bridge |
| m15 | rank_schools без дистанции | **Не смержено** (#478) | Swim: «no distance field in near pool results» |
| Медленно | 120–165 с | **Исправлено** | максимум 12.9 с |
| Тип жилья в ссылках и watch | | **Исправлено**, новые дыры | проверка #4 ok, family получил `type=house`. Но в Rightmove portalUrl нет сортировки (Martin), OpenRent игнорирует cap (Marco), второй outcode теряется (SE8 у Priya, E18 у swim) |
| Rent ниже borough | | **Осталось** (deferred) | Marco: «£2,178 for every Islington LSOA». Priya: проверка листинга идёт только против средней по borough |
| Направление percentile | | **Частично** | Есть `percentileMeaning`, но текст «91 = lower than 9% of London LSOAs» путает (Priya). Sam: «no direction field» |

## 6. Новые баги (blocker → minor)

### Blocker

| Инструмент | Вход | Что произошло | Персоны |
|---|---|---|---|
| `find_areas` | places transit ≤45 must, районы только с National Rail | rail-estimate засчитывается как выполненный must и сильно занижен (43–45 против реальных 61–81). Плюс budget-first, и шортлист целиком состоит из пригородов, недостижимых по лимиту. Работа как фильтр формально починена, но доверие ломается так же, как в B1 | Tom & Jess, Priya (Bexley/Bromley, 5 из 8 estimate в 2-bed прогоне) |
| `find_areas` (budgetFit) | buy, max_budget £750k / £1m, 3 bed, house | «within» считается по ballpark (£/m² × 90 m²), когда медиана продаж домов в 1.4–2 раза выше бюджета: Winchmore Hill £597k против £1.241m, Westcombe Park SE3 £740k против £1.389m, Wanstead £715k против £1.078m. Пользователь получает районы вне бюджета | Aisha & Dan, tech family |

### Major

| Инструмент | Вход | Что произошло | Персоны |
|---|---|---|---|
| `assess_listing` | E18 2NS £740k terraced без floor area; PO1 5JA £250k; BN20 7BJ £330k | verdict считается от синтетического 90/70 m² ballpark, а не от медианы того же типа из того же ответа: +21.7% против ~+2%, «in line» при +10%, +52.8% против +12.6% при 95 m² | Aisha & Dan, Martin, Linda |
| `evaluate_custom_criterion` / `find_areas` | preset `indie-cafes`, Лондон | при counts a:0 b:0 возвращается value 1.0 и pct 51, у всех районов одинаково. «Lively» ничего не различает | Priya, Tom & Jess |
| `find_areas` (порядок) | любые custom, brand-места, noise importance 5 | порядок не монотонен по standing, в выдаче остаются районы со score 0, rankBasis переключается на score. Самые тихие районы стоят 4-м и 7-м при noise=5. Порядок нельзя объяснить из ответа | Marco, Linda, Priya, tech family |
| `find_areas` (веса) | crime `must: true` | must по crime означает только «лучшая половина» и снимает вес: East Ham W (43-й pct) стоит #1 выше районов с 3/7/11-м pct | tech family |
| `find_areas` (веса) | priorities без бюджета | неявный affordability берёт 0.41–0.61 веса. `factor: 'affordability'` отклоняется с literal_error, понизить его нельзя | Marco, Aisha & Dan |
| `find_areas` | `liked_area_ids` | liked-районы не попадают в топ и не влияют на ранг. Brockley был #1 и пропал без пояснения, из 4 liked у семьи в топ-10 не вошёл ни один | Priya, Aisha & Dan |
| `search_places` / `find_areas` | Crystal Palace National Sports Centre | закрытый с 2020 года 50m-бассейн отдаётся как рабочая площадка и используется в must. Нет статуса и длины бассейна | tech family |
| `get_commute` / `find_areas` | Gillingham/Fratton → Bromley South, Worthing/Eastbourne → Victoria, Tunbridge Wells | estimate вне TfL ошибается в 1.3–2 раза. Must до Victoria выкинул 193 прибрежных района. Не учитывается, на какой терминал идёт линия | Martin, Linda |
| `get_commute` | Highams Park E01004379 → Liverpool St | Overground пессимистичен: 47 мин (wait 15) при поездах каждые 13–17 мин по 24–25 мин. Реальный кандидат семьи отсекается must | Aisha & Dan |
| `search_places` | «Broadview Close, Eastbourne» | резолвится в E01034989 Brabourne Lees, TN25 (Кент) без предупреждения о низкой уверенности | Linda |
| `find_areas` (brand-данные) | brand M&S у Angel E01002802 | M&S показан в 17.5 мин, хотя он на 3-7 Liverpool Rd в ~100 м от Waitrose (9.7 мин). Из-за этого Angel обнулился и выпал | Marco |
| `assess_listing` | postcode «SE10» | outcode отклоняется ошибкой pattern, а порталы показывают только outcode. Улицы через `search_places` без postcodes (Moorland Road), «Albany Road Gillingham» и «Guildford Road Portsmouth» не находятся | Priya, Martin, Tom & Jess, Linda |
| `find_areas` → briefUrl | `regions` + `exclude_boroughs` ×20 | профиль в ссылке теряет регионы и исключения, и «Open in Close Knit» снова показывает юг Лондона | Aisha & Dan |

### Minor

| Инструмент | Вход | Что произошло | Персоны |
|---|---|---|---|
| `search_places` | «St Thomas' Hospital», «Surrey House, Rotherhithe Street», «Gillingham Kent» | no-match. У «Bromley South» best без center, координаты есть только в stations[] | Tom & Jess, Martin |
| `get_area_overview` | market rent | возвращается purchase estimate и `budgetFit unknown` | Priya |
| `get_listing_search_links` | Brockley E01033325; South Woodford `outcodes_per_area 3`; ME7; N1 | теряется второй outcode (SE8, E18), нет max-bedrooms, у Rightmove нет sort (открывается дорогое первым), OpenRent игнорирует cap £2,800 | Priya, tech family, Martin, Marco |
| `build_watch_spec` | без name; `must_haves` списком; King Edward's Parade | обязательный name без дефолта (5 из 8 первых вызовов падают), must_haves принимает только строку, район с титулом BN20 ищется в BN21 | 5 персон, Linda |
| схемы | разные инструменты | `q`/`query`, `ks2RwmExpected`/`ks2-rwm-expected`, `property_type` house против terraced, `label` обязателен даже для category-мест, `factor` против criterion, `area_id`/`area_ids` | Marco, Aisha & Dan, Sam, Tom & Jess |
| flood headline | assess_listing E17 6AN; Linda | «rivers and sea high» показано при 1.55% земли. В одном месте % домов, в другом % земли, без пояснения | Sam, Linda |
| `get_area_overview` | South East | `londonChange`/`londonPercentile` равны region-значениям. Caveat в assess_listing пишет «next to London's (regionChange)» | Martin, Linda |
| typicalPrice | Canada Water E01004034, Roding | география переключается между LSOA и MSOA, между all types и house без метки. При 4 продажах вся priceTrend помечена fallback | Tom & Jess, Aisha & Dan, swim |
| park | Whipps Cross, Leytonstone North | Epping Forest и Hollow Ponds не считаются парком, sizeClass Wanstead Flats отличается между ответами | Aisha & Dan |
| `find_areas` | property_type house | Greenwich Peninsula East без продаж домов (typicalPrice null) включён в house-шортлист | Sam |
| `find_areas` caveat | school place | caveat «Schools… are not scored», хотя school-place посчитан в этом же вызове | Aisha & Dan |
| `rank_schools` / overview | Stoneydown Park | Ofsted 2011 отдаётся как latestInspection без пометки об устаревании, нет London/England benchmark | Sam |
| `get_nearby_sales_summary` | Bellenden Road | нет разбивки по типу и привязки ко времени, нет строк продаж | Sam, Aisha & Dan |
| `assess_listing` | rent; аукцион | для аренды отдаёт SDLT и HPI. Нет полей EPC, lease, service charge и флага auction/guide (−33.6% и −48.8% у лотов) | Marco, swim, Martin, Tom & Jess |
| `get_area_metric` | crime E01001731 | percentileMeaning «91 = lower than 9% of London LSOAs» трудно читать | Priya |
| `exclude_boroughs` | discoverability | ассистент Marco не нашёл параметр и сказал пользователю, что его нет | Marco |

## 7. Что делать дальше (по приоритету)

1. **National Rail: сначала честность, потом данные.** Rail-estimate не должен засчитываться как выполненный must: только `unknown`, ранжировать после verified и ограничивать score (это есть в deferred, поднять в P0). Затем завести таблицу fastest direct по паре станция–терминал (Victoria, Charing Cross, Liverpool St, London Bridge) с учётом терминала линии. Затем GTFS National Rail в R5/OTP. Закроет B1-остаток, M5, Highams Park, Thameslink Peckham, проверку M5-eastbourne.
2. **Правда о цене.** `budgetFit` и verdict `assess_listing` при отсутствии floor area должны опираться на медиану того же типа. Если typical house median > max_budget, флаг «over». Починить house < flat (проверка M3 FAIL). Метить географию typicalPrice (LSOA/MSOA, all/house).
3. **Ранжирование, которое можно объяснить.** Порядок монотонен по standing, районы со score 0 не выводятся, rankBasis не меняется от custom. Crime с `must` сохраняет вес. Бюджет как явный priority, который можно понизить, и неявный affordability не выше главного критерия пользователя. `liked_area_ids` тянет похожие районы вверх и объясняет, почему liked-район выпал.
4. **Места и «vibe».** Для `indie-cafes`/share при 0:0 возвращать null, а не 1.0. Считать в пешем буфере 800 м, а не внутри LSOA (это вернёт high street Brockley). Проверить brand-координаты (M&S Angel). Brand списком как OR.
5. **Листинг с портала как вход.** `assess_listing` принимает outcode + улицу и сам выбирает postcodes. `search_places` для улицы отдаёт postcodes и предупреждает о низкой уверенности (Кент вместо Истборна). Добавить поля floor area, EPC, lease, service charge, auction. Для аренды убрать SDLT и purchase estimate (и в overview при market=rent).
6. **Статус площадок.** Open/closed/refurbishment и длина бассейна из OSM (`disused`, `length`) с ручной правкой для крупных площадок. Больницы и крупные работодатели (St Thomas') как places.
7. **Схемы и ссылки.** Одни имена полей и id мер во всех инструментах, принимать list для must_haves, дефолтный `name` в `build_watch_spec`, briefUrl с regions и exclude_boroughs, Rightmove sort, второй outcode. Смержить #478 (WS3: rate_previous, метры в rank_schools, инструкции про regions). Ужать overview до 20 KB (P1-13).
8. **Следующий прогон.** Одинаковые реплики пользователя в обеих руках. Добавить третью руку «web без shell» (только WebSearch/WebFetch без curl), чтобы мерить обычного ассистента. Зелёная проверка не должна скрывать мусор: M6 «5 of 5 valued» должна падать на 0:0, M2 должна проверять все маршруты.
