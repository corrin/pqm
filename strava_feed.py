"""Validate workouts supplied by the user's Chrome extension."""
from datetime import timedelta


def workout(row, at):
    seconds = row['elapsed_time_raw']
    sport = row['sport_type']
    if not sport or not isinstance(seconds, int) or seconds <= 0 or not isinstance(row['id'], int):
        raise ValueError('invalid workout')
    return [str(row['id']), at.isoformat(), (at+timedelta(seconds=seconds)).isoformat(), sport]
