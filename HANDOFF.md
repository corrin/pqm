# Handoff: Neon Postgres replaces Google Sheets

Start reading at `schema.sql`, then `morning.md` on main.

## Goal

pqm state (time log, facts, questions, run reports) moves from the Google Sheet
to Neon Postgres, reachable by both the 6am cloud task and the Cowork chat via
the claude.ai Neon connector.

## Done

- Cloud env `pqm` (Limited network: actual.corrin.cmeconnect.com, hc-ping.com;
  3 vars set).
- Task "pqm morning run" `trig_01VfrQ9GHsA3esWxHr68VA92`, 6am daily, **disabled**.
- First real run 29 Nov: 50 pqm blocks 29 Nov–5 Dec verified against
  plan.json; 5 Todoist closures checked by hand (all cite evidence).
- Neon connector connected; no project or schema yet. `schema.sql` drafted.
- About Corrin tab rewritten as mine / formerly_mine / park / bill.
- Planner copied to branch `claude/planner-import` — **not reviewed**.

## Left

1. With the Neon connector, create project `pqm` and apply `schema.sql`.
2. Migrate Time Log (~125 rows) and About Corrin. List the proposed
   `kind='rest'` rows for Corrin to confirm first. Add the constraint
   "no home office until 2026-12-05: desk tasks only if score ≥ 80".
   Verify row counts and per-day minute totals against the sheet.
3. Review and merge `claude/planner-import` (check its sha256 against the Drive
   copy). Read how history adjusts budgets: the 29 Nov output suggests it
   already boosts deficits (Massey Smiles 27.3% vs 20% target). Exclude
   `kind='rest'`; add the desk/constraint input; add fixture tests.
4. Rewrite `morning.md` and `chat.md` short (~20 lines each), judgement only:
   proof → act; likely → a `questions` row; ownership via the facts
   allow-list; urgency only from due dates; the planner owns scheduling.
   Show Corrin before merging.
5. Dry run. Then, in the same change, enable the 6am task and disable the old
   Cowork "Morning brief" `trig_01GogosJHmyRUtykBXxdxjt3`.
6. Corrin pastes `chat.md` into Cowork for the 07:00 and 21:15 tasks.
7. Ask Corrin before trashing the sheet: keep "Task Archive 2026-10-02" and
   Review History? Then remove the Drive planner.

Open question for Corrin: rename Todoist project "CME" → "Contract sales"?

## Rejected

- SQLite/CSV in git: Cowork can't reach the repo.
- Supabase: reported claude.ai OAuth reconnect bug.
- A deny-list of "not mine" rules: misses FBT, the Green Party, everything
  unlisted. Use the mine/formerly_mine allow-list.
- A Todoist Snapshot tab or table: Todoist is the only store of tasks; both
  runs read it directly.
- Long prompts restating planner rules: duplicate truth, caused misreads.
- Acting on "likely" evidence (the Oza task was closed on a forward).
- Writing an example Corrin gave as a fact (the bogus "ignore CME").

## Verify

- Row counts match the sheet.
- Planner fixture tests pass.
- Dry run shows Neon reachable, the target-vs-actual table, desk tasks parked,
  and likely items as `questions` rows.
- A real run's calendar matches plan.json.
- A Cowork check-in reply lands in `time_log`.
