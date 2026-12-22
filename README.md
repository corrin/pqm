# pqm

Priority Queue Manager: books Corrin's tasks into his Google Calendar.

- `morning.md`: the 6am cloud task "pqm morning run". It takes in yesterday's facts, runs the planner and books the week.
- `chat.md`: the evening check-in, the 07:30 suggestion and the interruptions during the day.
- `timeline.py`: drafts a day from the evidence: chats, his phone, his car, the calendar, what he said.
- `pqm_planner.py`: the scheduler. `python3 -m unittest test_planner` runs its tests.
- `schema.sql`: the Neon database (project `falling-boat-21480107`).

State: tasks, parked tasks and open questions are in Todoist; booked blocks are in the calendar; the time log, facts and run reports are in Neon.

## Where his time goes
`chatlog.py` puts a hook in Codex and Claude Code that records when he sends a message, in the `ai_chats` schema
of the same Neon project (`chatlog.sql`). It covers every machine it's installed on. It stores what happened
and nothing else. pqm's reading of it is the view `ai_time_spent` in `schema.sql`; anything else can have its own. `ai_time.py` reads the old logs, for the first install.

Once per machine and user (WSL counts as its own machine; needs Python 3.9 or later):

    git clone https://github.com/corrin/pqm ~/.chatlog
    python3 ~/.chatlog/chatlog.py install

It asks for the key: `select key from ai_chats.install_key;` in Neon's SQL editor. Then start codex, type `/hooks`
and trust it. `python3 ~/.chatlog/chatlog.py status` shows whether it's working.

To keep message text as well, on every machine at once: `update ai_chats.settings set save_text = true;`
- `CONTRACT.md`: what the collector app and pqm each own, and what's still needed from each.

## The new pipeline (not yet used by the 06:00 run)
Each step does one job, reads and writes JSON only, and can be looked at on its own. No free text: ids, times, numbers and fixed codes, with a name only beside its id.

| Step | Reads | Writes | Decides |
|---|---|---|---|
| `clues.py` | exports of the tables in `ids.sql` | `clues.json` | what was seen |
| `daysheet.py` | `clues.json` | `sheet-DAY.json` | what he did |
| `assign.py` | the sheets, `links.json` | `assigned.json` | which Todoist id it was for |
| `balance.py` | `assigned.json`, `tree.json` | `balance.json` | under, about right or over, one layer at a time |
