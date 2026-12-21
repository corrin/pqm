# pqm

Priority Queue Manager: books Corrin's tasks into his Google Calendar.

- `morning.md`: the 6am cloud task "pqm morning run". It takes in yesterday's facts, runs the planner and books the week.
- `chat.md`: the prompt of the Cowork tasks "pqm chat morning" (07:15 update) and "pqm chat evening" (21:15 check-in).
- `pqm_planner.py`: the scheduler. `python3 -m unittest test_planner` runs its tests.
- `schema.sql`: the Neon database (project `falling-boat-21480107`).

State: tasks, parked tasks and open questions are in Todoist; booked blocks are in the calendar; the time log, facts and run reports are in Neon.

## Where his time goes
`ai_time.py` reads the Codex and Claude Code logs on each computer he uses and counts time from the messages he typed.
`ai_time_daily.ps1` runs it and pushes one CSV per day and computer to the `ai-time` branch, which the 6am run reads.

Set-up, pasted once into Codex or Claude Code on each computer:

> Clone github.com/corrin/pqm to %USERPROFILE%\pqm-ai-time (a new folder, not a repo I work in). Read ai_time.py and ai_time_daily.ps1, then run ai_time_daily.ps1 once. If it skips .zst files or can't see WSL, fix the cause. Check that it found both Codex and Claude Code sessions, and show me minutes per day per tool for the last week. Then register a Windows scheduled task "pqm ai time" that runs it hidden, as me, at 22:00 and at 05:30, waking the computer for the 05:30 one (WakeToRun, and check that Windows wake timers are allowed), on battery too, and as soon as possible after a missed start. Tell me if this computer can't reliably wake from sleep. If this computer runs Linux or macOS, write the same steps as a shell script and use its own scheduler. Then prove it by starting the task and checking a push arrived on the ai-time branch.
