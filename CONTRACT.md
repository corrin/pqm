# Collector and pqm: who does what

Two programs share the Neon database. This file is the agreement between them. To change it, change it here by pull request; don't rely on anything said in a chat.

| | Collector (Codex) | pqm (Claude) |
|---|---|---|
| Job | Copy raw facts in, exactly as given | Work out what they mean |
| Owns | schemas `browsing`, `messages`, `activity`; the function `activity.ingest`; rows in `home.positions`, `home.readings`, `exercise` | `things`, `thing_ids`, `activities`, `clues`, `blocks`, `questions`; the list in `home.sensors`; schema `ai_chats` and its hooks |
| Never | Names, merges, filters or guesses | Collects, or changes a raw row |

## Working today
`chrome`, `messages` and `calls`, through `activity.ingest(machine, feed, batch)`. The login `chat_writer` can only run that function.

## Needed: three feeds added to `activity.ingest`
Same pattern as the others: the function inserts, `on conflict do nothing`, at most 500 rows a call. The tables exist (`ids.sql`).

| Feed | Table | Fields in each row |
|---|---|---|
| `positions` | `home.positions` | sensor_id, at, lat, lon, accuracy |
| `readings` | `home.readings` | sensor_id, at, value, state |
| `exercise` | `exercise` | source, source_id, start_at, end_at, label |

An unregistered sensor_id must fail loudly. The foreign key does that.

The collector needs to read `home.sensors`, and to fill `registry_id` and update `entity_id` there. `chat_writer` can do neither today, so add functions for them; don't grant it the tables.

### Home Assistant
- Collect only what `home.sensors` lists. First run: look up each `entity_id` in the entity registry and store its registry id. After that match on `registry_id`, and update `entity_id` if it was renamed.
- `position`: `/api/history/period` with full attributes and `significant_changes_only=0`. `at` is `last_updated`; accuracy is `gps_accuracy`. Every reading, every digit.
- `watts`: the 5-minute mean, in `value`. Skip zeros.
- `light`: `on` or `off`, in `state`.
- Home Assistant drops detail after about 10 days. Backfill it before anything else.

### Exercise
Strava's API: its activity id, start, end, and the name or sport as `label`. Every sport is the same kind of row.

## Needed: a record of each run
`activity.status` shows the newest row, which can't tell "nothing happened" from "the collector stopped". Add `activity.runs(computer, feed, ran_at, ok, newest, rows_added, error)` with a row for every run, even an empty one.

## Needed: ids in browsing
Add `ref_kind` and `ref_id` to `browsing.visits` for claude.ai and ChatGPT chats, GitHub repos, Todoist tasks and Google files, taken from the address. Also store the address itself up to the `?` or `#`: that keeps it readable, and drops the part that carries login tokens.

## Rules for every feed
- This is one person's private database, so it has to be easy to read. Keep the human name beside every id: person, chat, page title, folder. Ids are for joining, never instead of names.
- The source's own permanent id on every row. Times with their time zone.
- Hourly, and at 05:45 NZ before the 06:00 job. Re-read the last 48 hours so late data and gaps heal.
- Only Corrin's own accounts and devices.

## Done when
For each day from 15 to 21 December there are rows for `positions` (phone and car) and `readings`, and the counts per sensor per day are written at the bottom of this file.
