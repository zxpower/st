# AS Sadales Tīkls Electricity Consumption Scraper

Script allows you to scrape your smart electricity meter consumption data from [AS Sadales tīkls klientu portāls](https://mans.e-st.lv) website for selected period (`day`, `month` or `year`) and output it to file in JSON format or output to console.

To view the data in charts and compare costs, see [View the data](#view-the-data).

## Example usage

Example code is included in `main.py` file. Python 3.10 or newer is required. To start using script first prepare environment and install necessary packages:

```bash
python3 -m venv venv
source venv/bin/activate
pip3 install -r requirements.txt
```

### Log in

The portal only accepts logins through external identity providers, so the login is done in a browser window:

```bash
python3 main.py --login
```

Log in using the opened window, then return to the terminal and press Enter while the window is still open. The script checks that you are logged in and asks you to try again if you are not. The session cookies are saved in `~/.config/st-scraper/session.json`. Anyone with this file can access your account while the session is valid, so do not share it. When the session expires, run `--login` again.

Installed Chrome, Brave, Edge or Chromium is used automatically. Use `--browser` to specify the path of another Chromium based browser, or run `playwright install chromium` if you have none. Browser extensions are not available in the login window, so use a login method that does not need them.

### Keep the session active

```bash
python3 main.py --keep-alive
```

This keeps a browser window open and loads a portal page every 10 minutes until you stop it with Ctrl+C. Use e.g. `--keep-alive 5` to change the interval, or combine it with `--login`. Run the other commands in a separate terminal. It only helps with sessions that expire due to inactivity, and does not work while the computer is asleep.

### Get the data

A browser window opens briefly while the data is retrieved and closes automatically, because the portal rejects requests that do not come from a regular browser.

Run following command by replacing `objectid` and `meter` params, which could be obtained from Mans e-ST [Objektu informācija](https://mans.e-st.lv/lv/private/objektu-parskats/) page by inspecting your property details and looking for "Objekta EIC kods" and "Skaitītāja numurs".

```bash
python3 main.py \
    --objectid 'objectid' \
    --meter meter \
    --period day \
    --year 2024 \
    --month 02 \
    --day 14 \
    --neto True \
    --outfile data.json
```

### Get hourly or 15 minute data for a whole month

`hourly.py` saves hourly data for each day of the month in a separate file. Each meter has its own directory, e.g. `data/<meter>/2026-11-01.json`. For the current month it stops at yesterday. Days without readings are skipped, as the portal may publish them later, and a warning is shown for days with only some of the readings. Run the script again later to get the complete data. Existing files are overwritten.

```bash
python3 hourly.py \
    --objectid 'objectid' \
    --meter meter \
    --year 2026 \
    --month 11 \
    --outdir data
```

Add `--quarter-hours` to get 15 minute data instead. It is saved in separate files, e.g. `data/<meter>/2026-11-01-15min.json`.

The times in the files are in UTC and mark the end of each interval.

### Get NETO accounting data

`neto.py` saves the monthly data of the [NETO page](https://mans.e-st.lv/lv/private/paterini-un-norekini/elektroenergijas-neto-norekinu-sistema/) for each meter in `data/<meter>/neto.json`. If you have several accounts in the portal, the script switches between them and returns to the account that was active. Use `--meter` to get only one of the meters.

```bash
python3 neto.py
```

Each month has the consumed electricity (`A+`), the electricity sent to the grid (`A-`), the accumulated electricity at the end of the month (`balance`) and the consumption sent to the supplier for the invoice (`payable`), all in kWh. The portal adds a month after it has ended. The accumulated electricity is deleted on March 1.

## View the data

The files saved by `hourly.py` and `neto.py` can be viewed in [edisplay](https://github.com/zxpower/edisplay), a local dashboard with the consumption, Nord Pool prices of Latvia, cost comparisons and offers of other suppliers. By default it reads the files from `../st/data`, so clone it next to this directory:

```bash
cd ..
git clone https://github.com/zxpower/edisplay
cd edisplay
docker compose up -d --build
docker compose exec edisplay import
```

Then open http://localhost:8090. Run the `import` command again after downloading new data. See the [edisplay README](https://github.com/zxpower/edisplay#readme) for details.
