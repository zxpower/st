"""
Smart electricity meter consumption data scraper for e-st.lv
"""

import json
import argparse
import os
import shutil
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
from urllib.parse import urlencode
from playwright.sync_api import Error as PlaywrightError, sync_playwright
from pyquery import PyQuery

SESSION_FILE = Path.home() / '.config' / 'st-scraper' / 'session.json'

BROWSERS = (
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/Applications/Brave Browser.app/Contents/MacOS/Brave Browser',
    '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
    'google-chrome',
    'brave-browser',
    'microsoft-edge',
    'chromium',
)


class SessionError(Exception):
    """
    Portal session is missing, expired or could not be used
    """


class NotLoggedInError(SessionError):
    """
    The portal shows the login page instead of the requested page
    """


class NoDataError(Exception):
    """
    The portal has no readings for the requested period
    """


class STScraper:
    """
    Smart electricity meter consumption data scraper class for e-st.lv
    """

    BASE_HOST = 'https://mans.e-st.lv'
    COOKIE_URLS = (BASE_HOST, 'https://www.e-st.lv')
    SESSION_COOKIE = 'PROD_ST_SESSION'
    LOGIN_SELECTOR = 'div#user-authentication'
    DATA_URL = BASE_HOST + '/lv/private/paterini-un-norekini/paterinu-grafiki/'

    # Data url parameters

    PERIOD_DAY = 'D'
    PERIOD_MONTH = 'M'
    PERIOD_YEAR = 'Y'

    GRANULARITY_NATIVE = 'N'  # interval recorded by the meter, e.g. 15 minutes
    GRANULARITY_HOUR = 'H'
    GRANULARITY_DAY = 'D'

    def __init__(self, object_id=None, meter_id=None, browser_path=None,
                 session_file=SESSION_FILE):
        """
        Class initialisation

        :param object_id: object EIC ID
        :param meter_id: smart meter ID
        :param browser_path: Chromium based browser executable
        :param session_file: file where the session cookies are stored
        """
        self.object_id = object_id
        self.meter_id = meter_id

        self.browser_path = browser_path or next(filter(None, map(shutil.which, BROWSERS)), None)
        self.session_file = Path(session_file)
        self._page = None

    @contextmanager
    def _browser_context(self):
        """
        Open a browser window. It has to be visible, as the portal rejects requests
        from headless browsers and HTTP libraries.
        """
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=False,
                                                     executable_path=self.browser_path)
                yield browser.new_context(no_viewport=True)
                browser.close()
        except PlaywrightError as error:
            raise SessionError(f'Browser failed: {error}') from error

    @contextmanager
    def browser_session(self):
        """
        Keep one browser window with the stored session open for several requests
        """
        cookies = self._load_session()

        with self._browser_context() as context:
            context.add_cookies(cookies)
            self._page = context.new_page()
            try:
                yield
            finally:
                self._page = None

    def login(self):
        """
        Open a browser window, let the user log in and store the session cookies
        """
        with self._browser_context() as context:
            context.new_page().goto(self.DATA_URL)
            print('Log in using the browser window. Keep it open and press Enter here '
                  'when you are logged in.', file=sys.stderr)
            input()

            # The session cookie is set before the login, so it does not prove anything
            while True:
                page = context.new_page()
                try:
                    self._open_page(page, self.DATA_URL)
                    break
                except NotLoggedInError:
                    page.close()
                    print('Not logged in yet. Finish the login and press Enter again.',
                          file=sys.stderr)
                    input()

    def keep_alive(self, minutes):
        """
        Open a portal page regularly, so the session does not expire due to inactivity

        :param minutes: minutes between the requests
        """
        with self.browser_session():
            while True:
                # Other scripts may have updated the session in the meantime
                self._page.context.clear_cookies()
                self._page.context.add_cookies(self._load_session())
                try:
                    self._open_page(self._page, self.DATA_URL)
                    status = 'Session is active'
                except NotLoggedInError:
                    raise
                except (PlaywrightError, SessionError) as error:
                    if self._page.is_closed():
                        raise
                    status = f'Refresh failed, will try again: {error}'
                print(f'{datetime.now():%Y-%m-%d %H:%M:%S} {status}', file=sys.stderr)
                time.sleep(minutes * 60)

    def _open_page(self, page, url):
        """
        Open a portal page that requires login and store the updated session

        :return: parsed page
        """
        response = page.goto(url, wait_until='domcontentloaded')
        if not response.ok:
            raise SessionError(f'The portal returned HTTP {response.status}')

        root = PyQuery(response.text())
        if root(self.LOGIN_SELECTOR):
            raise NotLoggedInError('The session has expired, run with --login again')

        # The portal may have issued a new session cookie
        self._save_session(page.context)
        return root

    def _save_session(self, context):
        """Store the portal cookies in a file readable only by the current user."""
        cookies = context.cookies(list(self.COOKIE_URLS))

        if not any(cookie['name'] == self.SESSION_COOKIE for cookie in cookies):
            raise SessionError(f'{self.SESSION_COOKIE} cookie not found, login was not completed')

        self.session_file.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(self.session_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with open(descriptor, 'w', encoding='utf8') as f:
            json.dump(cookies, f)

    def _load_session(self):
        """Load the stored session cookies."""
        try:
            return json.loads(self.session_file.read_text(encoding='utf8'))
        except FileNotFoundError as error:
            raise SessionError('No saved session, run with --login first') from error

    def _get_current_date(self):
        """Get the current year, month, and day as a dictionary."""
        now = datetime.now()
        return {'year': now.strftime('%Y'), 'month': now.strftime('%m'), 'day': now.strftime('%d')}

    def _get_current_year(self):
        """
        Get the current year e.g. 2024
        """
        return self._get_current_date()['year']

    def _get_current_month(self):
        """
        Get the current month e.g. 02
        """
        return self._get_current_date()['month']

    def _get_current_day(self):
        """
        Get the current day e.g. 14
        """
        return self._get_current_date()['day']

    def _get_data_url(self, period=None, year=None, month=None, day=None, granularity=None):
        """
        Prepare data url depending on request type and parameters

        :param period: report time period
        :type period: str | should be one of self.PERIOD_<*>
        :param year: year
        :type year: str | None
        :param month: month
        :type month: str | None
        :param day: day
        :type day: str | None
        :param granularity: report data type
        :type granularity: str | should be one of self.GRANULARITY_<*>

        :return: generated data url
        """

        params = {
            'objectEic': self.object_id,
            'counterNumber': self.meter_id,
            'period': period
        }

        year = year or self._get_current_year()

        if period == self.PERIOD_YEAR:
            params['year'] = year

        if period == self.PERIOD_MONTH:
            params['year'] = year
            params['month'] = month or self._get_current_month()
            params['granularity'] = granularity

        if period == self.PERIOD_DAY:

            month = month or self._get_current_month()
            day = day or self._get_current_day()

            params['date'] = f'{day}.{month}.{year}'
            params['granularity'] = granularity

        print(self.DATA_URL + '?' + urlencode(params))
        return self.DATA_URL + '?' + urlencode(params)

    @staticmethod
    def _format_timestamp(timestamp):
        """
        Convert JS timestamp to human readable date and time

        :param timestamp: timestamp
        :return: datetime e.g. 2024-02-14 02:00:00
        :rtype: str
        """
        return datetime.fromtimestamp(
            int(timestamp) / 1000.0, tz=timezone(timedelta(hours=0))
        ).strftime('%Y-%m-%d %H:%M:%S')

    def _format_response(self, response_data, neto=True):
        """
        Parse out the real data from graph json

        :param response_data: graph json source
        :return: parsed data
        """
        if 'A+' not in response_data['values']:
            raise NoDataError('The portal has no readings for this period yet')

        response_cons_data = response_data['values']['A+']['total']['data']
        if not response_cons_data:
            raise NoDataError('The portal has no readings for this period yet')

        if "A-" in response_data['values'].keys():
            response_neto_data = response_data['values']['A-']['total']['data']
        else:
            neto = False

        cons_data = [{
            'data': self._format_timestamp(item['timestamp']),
            'value': item['value']
        } for item in response_cons_data]

        if neto:
            neto_data = [{
                'data': self._format_timestamp(item['timestamp']),
                'value': item['value']
            } for item in response_neto_data]

            data = {
                'A+': cons_data,
                'A-': neto_data
            }
        else:
            data = cons_data

        return data

    def get_day_data(self, neto=True, year=None, month=None, day=None,
                     granularity=GRANULARITY_HOUR):
        """
        Get the data of the specified day

        :param year:
        :param month:
        :param day:
        :param granularity: self.GRANULARITY_HOUR or self.GRANULARITY_NATIVE
        :return:
        """
        response = self._fetch_remote_data(period=self.PERIOD_DAY, month=month,
                                           year=year, day=day,
                                           granularity=granularity)
        return self._format_response(response, neto)

    def get_month_data(self, neto=True, year=None, month=None):
        """
        Get the data of the specified month

        :param year:
        :param month:
        :return:
        """
        response = self._fetch_remote_data(period=self.PERIOD_MONTH, month=month, year=year,
                                           granularity=self.GRANULARITY_DAY)
        return self._format_response(response, neto)

    def get_year_data(self, neto=True, year=None):
        """
        Get the data of the specified year

        :param year:
        :return:
        """
        response = self._fetch_remote_data(period=self.PERIOD_YEAR, year=year)
        return self._format_response(response, neto)

    def _fetch_remote_data(self, **kwargs):
        """
        Retrieve the data using the stored session

        :param kwargs:
        :return:
        """
        if self._page is None:
            with self.browser_session():
                return self._fetch_remote_data(**kwargs)

        root = self._open_page(self._page, self._get_data_url(**kwargs))
        values = root('div.chart').attr('data-values')
        if not values:
            raise SessionError('Logged in, but the page has no consumption data. Check the object '
                               'ID, meter and date')

        return json.loads(values)


def main():
    """
    Main function
    """
    parser = argparse.ArgumentParser(
        description='mans.e-st.lv electricity consumption data scraper'
    )
    parser.add_argument('--login', action='store_true',
                        help='Open a browser window to log in and save the session')
    parser.add_argument('--keep-alive', nargs='?', type=int, const=10, metavar='MINUTES',
                        help='Keep the session active until stopped with Ctrl+C, '
                             'refreshing it every MINUTES (default: 10)')
    parser.add_argument('--browser', default=None,
                        help='Path to a Chromium based browser')
    parser.add_argument('--objectid', default=None, help='Object ID')
    parser.add_argument('--meter', default=None, help='Electricity meter ID')
    parser.add_argument('--period', default='month', help='Report data time period')
    parser.add_argument('--year', default=None)
    parser.add_argument('--month', default=None)
    parser.add_argument('--day', default=None)
    parser.add_argument('--neto', default=True, help="Include generation data")
    parser.add_argument('--outfile', default=None, help='Save data in specified file')
    opts = parser.parse_args()

    if opts.keep_alive is not None:
        if opts.keep_alive < 1:
            parser.error('--keep-alive must be at least 1 minute')
        if opts.objectid or opts.meter:
            parser.error('--keep-alive cannot be used while retrieving data, '
                         'run it in a separate terminal')

    if opts.login:
        STScraper(browser_path=opts.browser).login()
        print(f'Session saved in {SESSION_FILE}', file=sys.stderr)
        if opts.keep_alive is None and not opts.objectid and not opts.meter:
            return

    if opts.keep_alive is not None:
        try:
            STScraper(browser_path=opts.browser).keep_alive(opts.keep_alive)
        except KeyboardInterrupt:
            print('Stopped', file=sys.stderr)
        return

    if not opts.objectid:
        raise TypeError('Object ID must be set')

    if not opts.meter:
        raise TypeError('Electricity meter ID must be set')

    scraper = STScraper(opts.objectid, opts.meter, opts.browser)

    # Adjusted call to data retrieval methods based on selected period
    if opts.period == 'year':
        data = scraper.get_year_data(opts.neto, opts.year)
    elif opts.period == 'month':
        data = scraper.get_month_data(opts.neto, opts.year, opts.month)
    elif opts.period == 'day':
        data = scraper.get_day_data(opts.neto, opts.year, opts.month, opts.day)
    else:
        raise ValueError("Invalid period specified")

    if opts.outfile:
        with open(opts.outfile, 'w', encoding="utf8") as f:
            json.dump(data, f, indent=4)
    else:
        print(json.dumps(data, indent=4))


if __name__ == '__main__':
    try:
        main()
    except (SessionError, NoDataError) as exc:
        sys.exit(f'Error: {exc}')
