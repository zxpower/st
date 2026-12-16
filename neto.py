"""
Save the monthly e-st.lv NETO accounting data (electricity accumulated and left to pay for)
"""

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlencode

from pyquery import PyQuery

from main import NoDataError, STScraper, SessionError


MONTHS = ('Janvāris', 'Februāris', 'Marts', 'Aprīlis', 'Maijs', 'Jūnijs', 'Jūlijs', 'Augusts',
          'Septembris', 'Oktobris', 'Novembris', 'Decembris')

# Columns of the table after the month
COLUMNS = {'A+': 'A+', 'A-': 'A-', 'Uzkrājums': 'balance', 'Apmaksai': 'payable'}


def parse_table(html):
    """
    Parse the NETO table of a meter

    :param html: part of the page with the table
    :return: list of {month, A+, A-, balance, payable} in kWh, the oldest month first
    """
    root = PyQuery(html)
    root('.infoTooltip').remove()
    table = root('.netoData table').eq(0)
    if not table:
        raise NoDataError('The portal has no NETO data for this meter')

    if [cell.text() for cell in table('th').items()][1:] != list(COLUMNS):
        raise SessionError('The NETO table has changed and can not be read')

    year = None
    rows = []
    for row in table('tbody tr').items():
        cells = [cell.text().strip() for cell in row('td').items()]
        if len(cells) == 1:
            year = int(cells[0])
        elif cells:
            month, *values = cells
            try:
                rows.append({
                    'month': f'{year:04}-{MONTHS.index(month) + 1:02}',
                    **dict(zip(COLUMNS.values(), map(float, values), strict=True))
                })
            except (TypeError, ValueError) as error:
                raise SessionError('The NETO table has changed and can not be read') from error

    if not rows:
        raise NoDataError('The portal has no NETO data for this meter')
    return sorted(rows, key=lambda item: item['month'])


class NetoScraper(STScraper):
    """
    NETO accounting data scraper
    """

    NETO_URL = STScraper.BASE_HOST + \
        '/lv/private/paterini-un-norekini/elektroenergijas-neto-norekinu-sistema/'

    ACCOUNT_SELECTOR = 'select[name="activeAccount"]'

    def get_accounts(self):
        """
        Open the NETO page and get the accounts of the user

        :return: active account and list of all accounts, (None, []) if there is only one
        """
        self._open_page(self._page, self.NETO_URL)
        select = self._page.locator(self.ACCOUNT_SELECTOR)
        if not select.count():
            return None, []
        return select.first.evaluate('node => [node.value, [...node.options].map(o => o.value)]')

    def switch_account(self, account):
        """
        Change the active account, as the NETO page has only the meters of one account
        """
        with self._page.expect_navigation(wait_until='domcontentloaded'):
            self._page.locator(self.ACCOUNT_SELECTOR).first.evaluate(
                '(node, value) => { node.value = value; node.form.submit(); }', account)
        active, _ = self.get_accounts()
        if active != account:
            raise SessionError('The account could not be changed')

    def get_meters(self):
        """
        Open the NETO page and get the meters of the active account

        :return: list of (object EIC ID, meter ID)
        """
        root = self._open_page(self._page, self.NETO_URL)
        return [(item.attr('data-id'), meter.attr('data-id'))
                for item in root('#netoObjectList li.object').items()
                for meter in item('div.meter').items()]

    def get_neto_data(self, object_id, meter_id):
        """
        Get the NETO data of a meter. The NETO page must be open.

        :return: list of {month, A+, A-, balance, payable} in kWh
        """
        url = self.NETO_URL + '?' + urlencode({
            'block': 'netoObjectListItem', 'action': 'loadObject',
            'objectEIC': object_id, 'meterNumber': meter_id
        })
        # The same request as the page makes when a meter is opened
        status, html = self._page.evaluate("""async (url) => {
            const response = await fetch(url, {headers: {'X-Requested-With': 'XMLHttpRequest'}});
            return [response.status, await response.text()];
        }""", url)
        if status != 200:
            raise SessionError(f'The portal returned HTTP {status}')
        return parse_table(html)


def save_account(scraper, outdir, only=None):
    """
    Save the data of the meters of the active account

    :param only: meter ID, other meters are skipped
    :return: number of the found meters
    """
    meters = [(object_id, meter) for object_id, meter in scraper.get_meters()
              if only in (None, meter)]
    for object_id, meter in meters:
        try:
            data = scraper.get_neto_data(object_id, meter)
        except NoDataError as error:
            print(f'Skipped {meter}: {error}')
            continue

        outfile = outdir / meter / 'neto.json'
        outfile.parent.mkdir(parents=True, exist_ok=True)
        outfile.write_text(json.dumps(data, indent=4), encoding='utf8')
        print(f"Saved {outfile}, {data[0]['month']} – {data[-1]['month']}, "
              f"accumulated {data[-1]['balance']:.2f} kWh")
    return len(meters)


def main():
    """
    Main function
    """
    parser = argparse.ArgumentParser(description=__doc__.strip())
    parser.add_argument('--meter', default=None,
                        help='Electricity meter ID (default: all meters with NETO accounting)')
    parser.add_argument('--outdir', default='data', type=Path,
                        help='Directory for the files, with a subdirectory for each meter')
    parser.add_argument('--browser', default=None, help='Path to a Chromium based browser')
    opts = parser.parse_args()

    scraper = NetoScraper(browser_path=opts.browser)
    with scraper.browser_session():
        active, accounts = scraper.get_accounts()
        found = save_account(scraper, opts.outdir, opts.meter)
        others = [account for account in accounts if account != active]
        try:
            for account in others:
                if opts.meter and found:
                    break
                scraper.switch_account(account)
                found += save_account(scraper, opts.outdir, opts.meter)
        finally:
            if others and scraper.get_accounts()[0] != active:
                scraper.switch_account(active)

    if not found:
        raise NoDataError('The meter was not found on the NETO page' if opts.meter
                          else 'There are no meters on the NETO page')


if __name__ == '__main__':
    try:
        main()
    except (SessionError, NoDataError) as exc:
        sys.exit(f'Error: {exc}')
