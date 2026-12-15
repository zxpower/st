"""
Save hourly or 15 minute e-st.lv consumption data for each day of a month
"""

import argparse
import json
import sys
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from itertools import pairwise
from pathlib import Path
from zoneinfo import ZoneInfo

from main import NoDataError, STScraper, SessionError


TIME_ZONE = ZoneInfo('Europe/Riga')


def get_days(year, month, today=None):
    """
    Get the days of the month up to and including yesterday

    :return: list of dates, empty if the month has no finished days
    """
    yesterday = (today or date.today()) - timedelta(days=1)
    days = (date(year, month, day) for day in range(1, monthrange(year, month)[1] + 1))
    return [day for day in days if day <= yesterday]


def is_quarter_hourly(data):
    """
    Check that the readings are 15 minutes apart
    """
    readings = data['A+'] if isinstance(data, dict) else data
    times = [datetime.fromisoformat(reading['data']) for reading in readings]
    steps = [end - start for start, end in pairwise(times)]
    return bool(steps) and min(steps) == timedelta(minutes=15)


def count_missing(data, day, interval):
    """
    Count the readings missing from a day, which has 23 or 25 hours when the clocks change

    :param interval: time between the readings
    :return: missing readings by type, e.g. {'A+': 4}, empty if the day is complete
    """
    start, end = (datetime(d.year, d.month, d.day, tzinfo=TIME_ZONE).astimezone(timezone.utc)
                  for d in (day, day + timedelta(days=1)))
    expected = (end - start) // interval

    series = data if isinstance(data, dict) else {'A+': data}
    missing = {name: expected - sum(reading['value'] is not None for reading in readings)
               for name, readings in series.items()}
    return {name: count for name, count in missing.items() if count > 0}


def main():
    """
    Main function
    """
    parser = argparse.ArgumentParser(description=__doc__.strip())
    parser.add_argument('--objectid', required=True, help='Object ID')
    parser.add_argument('--meter', required=True, help='Electricity meter ID')
    parser.add_argument('--year', required=True, type=int)
    parser.add_argument('--month', required=True, type=int, choices=range(1, 13), metavar='1-12')
    parser.add_argument('--quarter-hours', action='store_true',
                        help='Save 15 minute data instead of hourly data')
    parser.add_argument('--outdir', default='data', type=Path,
                        help='Directory for the files, with a subdirectory for each meter')
    parser.add_argument('--browser', default=None, help='Path to a Chromium based browser')
    opts = parser.parse_args()

    days = get_days(opts.year, opts.month)
    if not days:
        parser.error(f'{opts.year}-{opts.month:02} has no finished days yet')

    outdir = opts.outdir / opts.meter
    outdir.mkdir(parents=True, exist_ok=True)
    scraper = STScraper(opts.objectid, opts.meter, opts.browser)
    granularity = scraper.GRANULARITY_HOUR
    interval = timedelta(hours=1)
    suffix = ''
    if opts.quarter_hours:
        granularity = scraper.GRANULARITY_NATIVE
        interval = timedelta(minutes=15)
        suffix = '-15min'

    with scraper.browser_session():
        for day in days:
            try:
                data = scraper.get_day_data(year=f'{day:%Y}', month=f'{day:%m}', day=f'{day:%d}',
                                            granularity=granularity)
            except NoDataError:
                print(f'Skipped {day}, the portal has no readings for it yet')
                continue

            if opts.quarter_hours and not is_quarter_hourly(data):
                raise SessionError(f'The portal did not return 15 minute data for {day}')

            outfile = outdir / f'{day}{suffix}.json'
            outfile.write_text(json.dumps(data, indent=4), encoding='utf8')
            print(f'Saved {outfile.name}')

            missing = count_missing(data, day, interval)
            if missing:
                details = ', '.join(f'{name}: {count}' for name, count in missing.items())
                print(f'Warning: {day} is incomplete, missing readings: {details}',
                      file=sys.stderr)


if __name__ == '__main__':
    try:
        main()
    except SessionError as exc:
        sys.exit(f'Error: {exc}')
