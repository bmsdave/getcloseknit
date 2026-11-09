# Helping assistants use Close Knit in depth: the A–E experiment

Run on 31 October 2026 against production (team traffic). Raw chats, judge and audit results, and the call logs are in
`persona-runs/2026-10-31-depth/` (not in git). The harness is `persona-runs/2026-10-31-depth/harness/ckx.py`.

## Question

In the accuracy round (r6), assistants with Close Knit used the core calls well but often missed the rest: custom
criteria, ranges, levels and standouts, the places filter, `find_similar_areas`. They also got the call shape wrong
(`id` for `factor`, `sort` as a list) and paged through results instead of filtering. Widgets were dropped because
they take too much room, so the question was which text-only help makes assistants use more of Close Knit, and use it
better.

## Variants

| | Help given to the assistant |
|---|---|
| base | none: the playbook and the tool list as they are |
| A | a "need → call" map at the top of the tool list |
| B | a `plan(goal, known)` tool: the calls that fit a goal, the inputs not given yet, what can be offered |
| C | `alsoAvailable`: short facts after an answer about calls that fit it and were not used |
| D | the server asks the person for missing inputs (emulated MCP elicitation) |
| E | the person starts from a Close Knit MCP prompt (the five prompts on prod) |
| BCA | B + C + A |

Every variant could ask the person questions. A hidden profile per persona answered them, the same for all variants.

## Method

- **Personas.** 7 personas: four home searches (relocator, family-mover, tech-dev, tech-family-swim) and three
  explorers (crime-explorer, green-explorer, city-ranker). Each used the scripted turns of r5/x1.
- **Chats.** One chat per persona and variant, 49 in total. The assistants ran on Opus with Close Knit plus the web.
- **Judging.** An anchored, fact-checking judge scored each chat on its own, without a web-only arm. A separate
  auditor scored depth: the share of the needed capabilities that were used well. Both ran on Sonnet.
- **Logs.** The harness logged every call: tool, errors, bytes, questions, plan calls and elicitations.
- **Emulation.** Variants were emulated in the harness on top of the real tools. Production did not change.
- **Second round stopped.** A second round (the two best variants and base, on Sonnet) was stopped by the owner, so
  the results below come from one round.

## Results

| variant | judge | depth | wrong claims | confidently wrong | questions / useful | Close Knit calls | bad calls |
|---|---|---|---|---|---|---|---|
| base | **8.14** | 68 | 6% (4/70) | 5 | 1.9 / 1.3 | 57 | 11% |
| A | 7.71 | 69 | 5% (4/81) | 4 | 2.1 / 1.1 | 60 | **6%** |
| B | 7.43 | **74** | 8% (6/78) | 8 | 1.9 / 0.9 | 60 | 8% |
| C | 8.00 | 70 | 4% (3/73) | 5 | 1.9 / 1.0 | 53 | **6%** |
| D | 7.86 | 70 | 4% (3/77) | **3** | **2.6 / 1.4** | 64 | 12% |
| E | 7.29 | 68 | 7% (5/68) | 13 | 1.7 / 0.9 | 52 | 12% |
| BCA | 7.71 | 68 | **3% (2/64)** | **3** | 1.9 / 1.1 | 50 | **6%** |

The judge score, depth and questions are means per chat. Calls and bad calls come from the harness log. "Bad calls" is
the share of Close Knit calls that returned an error. The plan tool was called about once per chat in B and BCA.
Elicitation fired 0.7 times per chat in D.

## Findings

1. **No variant beat base on the judge's score.** With 7 chats per variant, differences under about half a point are
   noise. A strong model with a good playbook already uses Close Knit well enough for the judge.
2. **A, C and BCA halved the bad-call rate (11% → 6%).** This was the steadiest effect: the map and the after-answer
   facts show the right call shape at the moment it is needed.
3. **B raised depth (74 against 68) but added confident errors (8 against 5).** The plan tool led assistants to reach
   for more capabilities, and they got some of the new ones wrong. Examples:
   - venue counts inside an area were compared with counts in an 800 m radius;
   - a school offer distance was taken from the area's centre.
4. **D asked more useful questions, but the answers were no better.** It made the most calls (64).
5. **E did worst (7.29, 13 confidently wrong).** The errors were ordinary: a commute over the person's limit called
   "meets all criteria", and two routes' minutes mixed. A generic prompt may pull the assistant away from the person's
   exact musts. Seven chats do not prove it.

## Decision

The owner chose to build **C + A**:

- **C.** `alsoAvailable` is added to MCP answers in `api/area_api/also_available.py`:
  - at most 3 facts per answer, and only about calls the request did not use;
  - facts, never commands, and never about people;
  - wired in `mcp_server._call_with_codes`, so the `/api/v2/tools` answers do not change.
- **A.** The "Which call fits which need" map is in the server instructions (`api/area_api/guidance.py`) and in both
  playbooks (`find-a-home` and `explore-places` SKILL.md).

Not built as tested:

- **B.** It adds depth at the cost of accuracy.
- **D.** Few clients support elicitation, and it gave no gain.
- **E.** It scored below base. The five MCP prompts should be reviewed: each should make the assistant check the
  person's musts.

The cheapest further gain is in the tools themselves: accept common synonyms and never drop requested fields
silently. That lowers bad calls for every client, with or without help (see the r6 tool problems).

## Limits

- 7 chats per variant, one round, no repeat.
- Variants were emulated in the harness. A real server-side B or D may behave differently.
- The person's turns were scripted. Hidden-profile answers were matched on keywords, not given by a live person.
- One judge model, not calibrated against human labels. In r6 it was biased towards well-known areas.
- The chats ran on Opus. Help may matter more for weaker models: the stopped second round on Sonnet would have
  tested that.

## Context from the same day

- **r6, after the accuracy fixes (PRs 527–533).**
  - Wrong claims with Close Knit fell to 3.2% (home searches) and 3.6% (explorers). Before the fixes they were 9% and
    13%.
  - Home searches tied with web-only (7.38 against 7.44). Explorers won clearly (7.58 against 6.08, 10 wins to 2).
- **How competitors evaluate.** Two public evaluation methods are worth copying:
  - [Beike's REAL benchmark](https://arxiv.org/html/2507.03477v1): expert-written questions, probes about fictional
    places, and an LLM judge checked against humans (95–99% agreement);
  - [QuintoAndar's re-ranking](https://arxiv.org/abs/2607.14835): a checklist judge that rejects on critical attributes,
    96% agreement with humans, and online A/B metrics such as clicks and booked visits.

  None of them publishes a with-tool against without-tool comparison like ours.
