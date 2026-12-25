"""Read the English Strava activity export without extracting the archive."""
import csv
from datetime import UTC, datetime, timedelta
from io import TextIOWrapper
from zipfile import ZipFile

from collector import START


def workouts(path, end):
    with ZipFile(path) as archive, archive.open('activities.csv') as raw:
        rows = csv.reader(TextIOWrapper(raw, encoding='utf-8-sig', newline=''))
        header = next(rows)
        fields = [header.index(k) for k in ('Activity ID','Activity Date','Activity Type','Elapsed Time')]
        for row in rows:
            key, date, sport, seconds = (row[i] for i in fields)
            at = datetime.strptime(date, '%b %d, %Y, %I:%M:%S %p').replace(tzinfo=UTC)
            if not START <= at < end:
                continue
            if not key.isdecimal() or not sport or not seconds.isdecimal() or int(seconds)<=0:
                raise ValueError('invalid activity')
            yield [key, at.isoformat(), (at+timedelta(seconds=int(seconds))).isoformat(), sport]
