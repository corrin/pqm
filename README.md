# pqm

Priority Queue Manager: books Corrin's tasks into his Google Calendar.

- `morning.md`: the 6am cloud task "pqm morning run". It takes in yesterday's facts, runs the planner and books the week.
- `chat.md`: the prompt of the Cowork tasks "pqm chat morning" (07:15 update) and "pqm chat evening" (21:15 check-in).
- `pqm_planner.py`: the scheduler. `python3 -m unittest test_planner` runs its tests.
- `schema.sql`: the Neon database (project `falling-boat-21480107`).

State: tasks, parked tasks and open questions are in Todoist; booked blocks are in the calendar; the time log, facts and run reports are in Neon.
