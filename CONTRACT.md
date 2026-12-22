# What pqm needs from the collector

## The goal
Corrin works in tunnel vision. pqm is a personal assistant that works out how he spent each day, compares it with how he wants to spend his time, and nudges him towards what he's missing: exercise, friends, neglected projects.

It can only do that if it can reconstruct yesterday without asking him. The collector's job is to make that possible.

## Questions pqm has to answer about any day
- Where was he, and from when to when? Close enough to tell his office from the shop next door.
- What was he working on or looking at, and for how long?
- Who was he in touch with?
- What exercise did he do: when, how long, and what was it?
- When did he get up, have dinner and go to bed?
- For any blank: did nothing happen, or did a collector stop?

If a source doesn't help answer one of these, leave it out. If you know a better source, use it.

## What's missing now
Messages and calls are working. Still needed, most urgent first:
1. **Where he was.** Home Assistant has exact coordinates for his phone and his car, but drops detailed history after about 10 days. 15 December onwards is wanted, so this one is on a clock.
2. **What he was looking at**, on every computer he uses. The kitchen Mac matters most.
3. **Exercise.** Strava has some of it.
4. **Evenings and mornings.** The hob, the oven and the main bedroom light in Home Assistant.
5. **Whether each collector is still running.**

## Constraints
- **Raw facts only.** Don't interpret, merge, round or tidy. pqm does that, and can redo it when it gets something wrong.
- **Stable ids.** Everything needs an id that survives a rename, because pqm joins on ids and never on text.
- **Readable.** It's one person's private database. Keep the human name beside every id, so either of us can debug it by looking.
- **Exact times**, with their time zone.
- **Late data and gaps heal themselves.** Laptops sleep.
- **Fresh by 05:45 NZ**, for the 06:00 run.
- **Only Corrin's.** Other people's phones, cars and computers are in the same Home Assistant. Leave them out.
- **No secrets.** Nothing that could log someone in, and no message text.

## How is up to you
Tables, feeds, schedules and code are your call. `ids.sql` has tables pqm made for positions, readings and exercise. Use them, change them or replace them, and say here what you did. pqm will fit itself to it.

## Done when
Someone can pick any day from 15 December and answer the questions above from the database alone. Write what you built, and anything you couldn't get, below this line.

---
