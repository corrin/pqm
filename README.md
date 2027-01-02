# PQM · Priority Queue Manager

PQM turns open Todoist tasks into a week of Google Calendar blocks. Before booking, it checks what you actually did, including work finished with AI, and weighs recent time spent against the goals you set for each project.

For example, retiring an obsolete service can resolve an upgrade task. The morning reviewer checks the outcome against the original request and later evidence. If it judges the whole task more than 80% likely to be resolved, it records why and closes the task. The scheduler then works with the remaining tasks.

PQM gathers evidence across your phone, kitchen computer and other devices. The Office MacBook runs collection unattended. It reads new activity from your live accounts through the day and does not rely on account exports. The Mac's own browser activity and desktop samples are automation.

See [running PQM Collector](collector_setup.md) for Linux and macOS setup and the [collector reliability checklist](COLLECTOR_TODO.md) for open faults and live acceptance tests.

## Try the planner offline

Use Python 3.12 or later with IANA timezone data (`python -m pip install tzdata` on Windows). From the repository root, run the fixture tests without signing in to any service.

```sh
python -m unittest test_planner test_profile
```

With a prepared private run directory, preview a week using local Auckland time. The [planner input reference](pqm_planner.py) describes each file. The [test fixtures](test_planner.py) show minimal examples.

```sh
python pqm_planner.py --dir private/run --now 2026-11-30T16:00 --days 7
```

This writes `plan.json` locally. If its status is `needs_review`, inspect `unreviewed` and record the decisions in `review.tsv`. Calendar changes are available only after the review passes. The scheduled agent applies them through the calendar connector.

## Follow a task through PQM

| Stage | Where to look |
|---|---|
| Collect observations | [Collector contract](CONTRACT.md), [Mac installation](activity.md) and [chat review](chat_review.md). Neon holds the evidence and [run records](schema.sql). |
| Finish what AI chats started | The [follow-up run](followup.md) keeps each unfinished job in [its own tables](followup.sql) until the evidence closes it. |
| Rebuild the day | [Day reconstruction](day.py) produces a timeline, time allocations and possible completions. Assistant replies provide evidence without earning activity minutes. |
| Review and schedule | The [morning agent](morning.md) checks open tasks, then runs the [planner](pqm_planner.py). Todoist owns task state and Google Calendar owns bookings. |
| Respond to changes | [Conversation instructions](chat.md) cover the morning suggestion, daytime checks and evening corrections. |

### Hobbies

Label the project task `hobby` in Todoist and put individual steps beneath it. Add `parked` to pause the whole project. Its children stay off the calendar even if they have scheduled times. Removing `parked` makes eligible steps available again. A suggestion to revisit a hobby leaves its status unchanged.

In `plan.json`, `report.hobbies` lists project IDs, titles, parking status and the latest logged work on each project or open descendant. A missing date means the supplied time log contains no matching activity.

## Set up a private deployment

**Start with an AI interview.** Open this checkout in a coding assistant you trust with your answers and give it this prompt.

> Follow [INTERVIEW.md](INTERVIEW.md) to build my private PQM profile. Ask one question at a time. Show me a sample week and check what you understood before changing my active settings.

The interview produces a local draft. You can pause, skip integrations, or use the manual steps below. Your answers may also be retained by your assistant or its logging hooks.

PQM assumes Pacific/Auckland for scheduling, database days and reports. Review the collection cutoff and local phone conventions before using it elsewhere. See the [dependency audit](DEPENDENCIES.md) for platform and library choices.

1. Create `private/` beside this README. Copy `profile.example.json` to `private/profile.json`. Replace the fictional values with your Neon project ID, direct endpoint hostname (database `neondb`), calendar IDs, allowed Home Assistant hostnames and Todoist IDs. Use bare IDs without a `task:` prefix. Set your own bundle identifier before packaging the Mac app.
2. Use `chat_guidance` for personal preferences. Set `planner` options for your own week. Weekday numbers start at Monday (0). `routine_days` maps task IDs to weekdays. `delegated_label` excludes tasks except those in `delegated_exceptions`. The planner applies built-in defaults, then profile settings, then the run directory’s `config.json`. Keep shared branch IDs in the profile so day reconstruction agrees with planning.
3. Run `python pqm_profile.py` after editing the profile or templates. Use **private/generated/** for `chatlog.sql`, `live.sql`, `reconcile.sql` and the four scheduled prompts. Files containing `{{...}}` or `@@...@@` are templates. See [collector setup](CONTRACT.md) for SQL dependencies. Rendering only writes files. Review prompts and permissions before scheduling them, especially outgoing messages, task deletion and calendar changes.
4. Install the profile privately on each runtime that needs it. Source checkouts read `private/profile.json`. The packaged Mac collector reads `~/.pqm-activity/profile.json` and uses `~/.pqm-activity/chat_review.md` for the rendered review prompt. Collectors require matching hostnames. Keep database keys in the existing per-machine stores. For Actual Budget, copy `.mcp.example.json` to `.mcp.json`, set the URL and sync ID, and supply passwords through the environment.
5. Keep run directories under `private/` or outside the checkout. Back up private files separately. Git ignores do not protect files in a directory copied by hand. Share reviewed source files without `.git`, private profiles, generated files or run data.


## Chat logging
`chatlog.py` puts a hook in Codex and Claude Code that records when you send a message, in the `ai_chats` schema
of the same Neon project (`chatlog.sql`). It covers every machine it's installed on. pqm's reading of it is the view `ai_time_spent` in `schema.sql`; anything else can have its own. `ai_time.py` reads the old logs, for the first install and for messages a hook missed.

**Privacy**. Hooks can upload the full prompt, session, folder, timestamp, origin and tool to your database. Credential filtering can miss sensitive text. Review `source_text.py` before enabling them. Set `PQM_REPOSITORY_URL` to your clone URL.

Once per machine and user (WSL counts as its own machine; needs Python 3.9 or later):

    git clone "$PQM_REPOSITORY_URL" ~/.chatlog
    python3 ~/.chatlog/chatlog.py install

It asks for the key: `select key from ai_chats.install_key;` in Neon's SQL editor. Then start codex, type `/hooks`
and trust it. `python3 ~/.chatlog/chatlog.py status` shows whether it's working.

The hooks batch records for one minute. Once an hour the sender also reads the last two days of Codex and Claude Code logs and adds any message a hook missed. Run it now with `python chatlog.py catch-up`. `errors.log` in `~/.chatlog-data` says when it recovered something.

### Optional final replies

Apply `outcomes.sql` and then `source_words.sql` on the existing PQM database. From the same checkout and interpreter used for the prompt hooks, run `python chatlog.py enable-outcomes`. Check Codex `/hooks` for trust and reload the clients. Use `python chatlog.py disable-outcomes` to stop future collection. This leaves prompt logging active. Already queued replies can still be sent.

The Stop hooks send final assistant text, session ID, machine, tool, event time and a turn ID when available. A local filter omits likely credential lines and private key blocks. Replies over 32,000 characters retain the beginning and end. Filtering can miss sensitive content. Keep the spool private. Set `prompt_text` to false in the machine's chatlog config for metadata-only user prompts. This setting is independent of final replies.

Run `python chatlog.py preview-outcomes` for local counts. After activation, `python chatlog.py backfill-outcomes` uploads the preceding 14 days up to the activation time. Replays use native IDs. Codex requires a local user turn and task completion. Claude Code requires a main-session end turn. Missing final messages and subagent stops supply no evidence. A final answer can describe a failure. The morning reviewer checks it against the task and later events.

### Unfinished AI jobs

Apply `followup.sql` after `outcomes.sql` and `chat_reviews.sql`. `sh test_followup.sh` checks it in a throwaway Postgres, and `sh test_integration_health.sh` checks the collector status the same way. Schedule a cloud task at 05:45 Pacific/Auckland that follows `followup.md`, with the Neon, Gmail and Home Assistant connectors. Leave out Todoist and Google Calendar: the run must not write to either.

Then run `python chatlog.py enable-brief` from the checkout that owns the prompt hooks. The day's first Claude Code session asks about up to three jobs, one short yes-or-no question each. Answer "1 yes" in that session and the next run closes the job. Answer "1 no" and Claude gives the command that reopens its chat and what to say there. It asks Neon once a day per computer and waits at most six seconds. `python chatlog.py disable-brief` turns it off. The machine key can then read those jobs as well as send messages.

`select id, until, open_before, open_after, unread from followup.runs order by id` shows whether the number is falling. `followup.history` holds the evidence behind each job.

## How a day is built (`day.py`, run at 06:00)
The morning agent prepares `input.json`, `tasks.tsv` and `projects.tsv`. Each run writes a private offline timeline alongside the day sheet. Use IDs for matching. Names in the timeline are display labels.

| Step | Reads | Writes | Decides |
|---|---|---|---|
| `clues.py` | `select day_input(day)` (`live.sql`) | `clues.json` | what was seen |
| `daysheet.py` | `clues.json` | `sheet-DAY.json` | what you did |
| `assign.py` | the sheet, links and task tree | `assigned.json` | which Todoist id it was for |
| `reconstruct.py` | reviewed findings, allocations and blocks | `reconstruction.json` | which events support progress, completion or new work |
| `balance.py` | `assigned.json`, `tree.json` | `balance.json` | under, about right or over, one layer at a time |
