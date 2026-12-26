# pqm

Priority Queue Manager: books your tasks into your Google Calendar.

- `morning.md`: the 6am cloud task "pqm morning run". It takes in yesterday's facts, runs the planner and books the week.
- `chat.md`: the evening check-in, the 07:30 suggestion and the interruptions during the day.
- `day.py`: builds a day from the evidence.
- `pqm_planner.py`: the scheduler. `python3 -m unittest test_planner` runs its tests.
- `schema.sql`: the Neon database.
- [Dependency audit](DEPENDENCIES.md) covers library choices, transcript compatibility and replacement checks.

State: tasks, parked tasks and open questions are in Todoist; booked blocks are in the calendar; the time log, facts and run reports are in Neon.

## Set up a private deployment

**Start with an AI interview.** Open this checkout in a coding assistant you trust with your answers and give it this prompt.

> Follow [INTERVIEW.md](INTERVIEW.md) to build my private PQM profile. Ask one question at a time. Show me a sample week and check what you understood before changing my active settings.

The interview produces a local draft. You can pause, skip integrations, or use the manual steps below. Your answers may also be retained by your assistant or its logging hooks.

Run `python -m unittest test_planner test_profile` without accounts or a profile. Use Python 3.12 or later with IANA timezone data (install `tzdata` on Windows). PQM assumes Pacific/Auckland for scheduling, database days and reports. Review the collection cutoff and local phone conventions before using it elsewhere.

1. Create `private/` beside this README. Copy `profile.example.json` to `private/profile.json`. Replace the fictional values with your Neon project ID, direct endpoint hostname (database `neondb`), calendar IDs, allowed Home Assistant hostnames and Todoist IDs. Use bare IDs without a `task:` prefix. Set your own bundle identifier before packaging the Mac app.
2. Use `chat_guidance` for personal preferences. Set `planner` options for your own week. Weekday numbers start at Monday (0). `routine_days` maps task IDs to weekdays. `delegated_label` excludes tasks except those in `delegated_exceptions`. The planner applies built-in defaults, then profile settings, then the run directory’s `config.json`. Keep shared branch IDs in the profile so day reconstruction agrees with planning.
3. Run `python pqm_profile.py` after editing the profile or templates. Use **private/generated/** for `chatlog.sql`, `live.sql`, `reconcile.sql` and the four scheduled prompts. Files containing `{{...}}` or `@@...@@` are templates. See [collector setup](CONTRACT.md) for SQL dependencies. Rendering only writes files. Review prompts and permissions before scheduling them, especially outgoing messages, task deletion and calendar changes.
4. Install the profile privately on each runtime that needs it. Source checkouts read `private/profile.json`. The packaged Mac collector reads `~/.pqm-activity/profile.json` and uses `~/.pqm-activity/chat_review.md` for the rendered review prompt. Collectors require matching hostnames. Keep database keys in the existing per-machine stores. For Actual Budget, copy `.mcp.example.json` to `.mcp.json`, set the URL and sync ID, and supply passwords through the environment.
5. Keep run directories under `private/` or outside the checkout. Back up private files separately. Git ignores do not protect files in a directory copied by hand. Share reviewed source files without `.git`, private profiles, generated files or run data.


## Chat logging
`chatlog.py` puts a hook in Codex and Claude Code that records when you send a message, in the `ai_chats` schema
of the same Neon project (`chatlog.sql`). It covers every machine it's installed on. pqm's reading of it is the view `ai_time_spent` in `schema.sql`; anything else can have its own. `ai_time.py` reads the old logs, for the first install.

**Privacy**. Hooks can upload the full prompt, session, folder, timestamp, origin and tool to your database. Credential filtering can miss sensitive text. Review `source_text.py` before enabling them. Set `PQM_REPOSITORY_URL` to your clone URL.

Once per machine and user (WSL counts as its own machine; needs Python 3.9 or later):

    git clone "$PQM_REPOSITORY_URL" ~/.chatlog
    python3 ~/.chatlog/chatlog.py install

It asks for the key: `select key from ai_chats.install_key;` in Neon's SQL editor. Then start codex, type `/hooks`
and trust it. `python3 ~/.chatlog/chatlog.py status` shows whether it's working.

They batch for one minute. Each day run writes a private offline timeline-DAY.html alongside the sheet.

### Optional final replies

Apply `outcomes.sql` and then `source_words.sql` on the existing PQM database. From the same checkout and interpreter used for the prompt hooks, run `python chatlog.py enable-outcomes`. Check Codex `/hooks` for trust and reload the clients. Use `python chatlog.py disable-outcomes` to stop future collection. This leaves prompt logging active. Already queued replies can still be sent.

The Stop hooks send final assistant text, session ID, machine, tool, event time and a turn ID when available. A local filter omits likely credential lines and private key blocks. Replies over 32,000 characters retain the beginning and end. Filtering can miss sensitive content. Keep the spool private. Set `prompt_text` to false in the machine's chatlog config for metadata-only user prompts. This setting is independent of final replies.

Run `python chatlog.py preview-outcomes` for local counts. After activation, `python chatlog.py backfill-outcomes` uploads the preceding 14 days up to the activation time. Replays use native IDs. Codex requires a local user turn and task completion. Claude Code requires a main-session end turn. Missing final messages and subagent stops supply no evidence. A final answer can describe a failure. The morning reviewer checks it against the task and later events.

- `CONTRACT.md`: what the collector app and pqm each own, and what's still needed from each.

## How a day is built (`day.py`, run at 06:00)
Each step does one job, reads and writes JSON only, and can be looked at on its own. Use IDs for matching. Names in the timeline are display labels.

| Step | Reads | Writes | Decides |
|---|---|---|---|
| `clues.py` | `select day_input(day)` (`live.sql`) | `clues.json` | what was seen |
| `daysheet.py` | `clues.json` | `sheet-DAY.json` | what you did |
| `assign.py` | the sheets, `links.json` | `assigned.json` | which Todoist id it was for |
| `balance.py` | `assigned.json`, `tree.json` | `balance.json` | under, about right or over, one layer at a time |
