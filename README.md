# BetExplorer World Cup Odds Scraper

Python-based web scraping and data validation project for historical FIFA World Cup match results and betting odds from BetExplorer.

## Project Overview

This project collects, cleans, validates, and exports structured football betting data for analytical use. It focuses on FIFA World Cup matches and extracts match information, scores, and historical odds across key betting markets.

The goal of the project is to transform raw sports data from web pages into clean datasets that can be used for sports analytics, market research, reporting, and future model development.

## Main Features

* Scrapes FIFA World Cup match results from BetExplorer
* Extracts match metadata, including:

  * Date
  * Tournament
  * Stage
  * Home team
  * Away team
  * First-half score
  * Second-half score
  * Final score
* Collects historical betting odds for key markets:

  * 1X2
  * Over/Under 2.5 Goals
  * Both Teams to Score
* Aggregates odds across multiple bookmakers
* Tracks a reference bookmaker
* Exports structured Excel reports
* Generates validation summaries to check data quality and completeness

## Tools & Technologies

* Python
* Pandas
* Playwright
* OpenPyXL
* Excel reporting

## Project Structure

```text
betexplorer-world-cup-scraper/
│
├── README.md
├── requirements.txt
├── .gitignore
│
├── src/
│   ├── betexplorer_scraper.py
│   └── config.py
│
├── sample_outputs/
│   ├── matches_sample.csv
│   └── validation_summary_sample.csv
│
└── screenshots/
    ├── matches_ss.png
    └── validation_summary_ss.png
```

## Sample Output

### Validation Summary

The scraper includes validation checks to confirm whether the extracted dataset is complete and ready for analysis.

Example validation checks include:

* Total matches scraped
* Missing dates
* Missing teams
* Missing scores
* Missing 1X2 odds
* Missing Over/Under 2.5 odds
* Missing BTTS odds

![Validation Summary](screenshots/validation_summary_ss.png)

### Matches Dataset

The main output includes match-level information, final scores, halftime scores, average odds, best available odds, reference bookmaker odds, and the original match URL.

![Matches Sample](screenshots/matches_ss.png)

## Example Validation Result

For the 2022 FIFA World Cup sample output, the scraper validated a complete dataset of 64 matches, with no missing match dates, teams, scores, or selected odds markets.

```text
partidos_total: 64 OK
sin_fecha: 0 OK
sin_equipo_local: 0 OK
sin_equipo_visitante: 0 OK
sin_marcador_local: 0 OK
sin_marcador_visitante: 0 OK
sin_cuota_local: 0 OK
sin_cuota_empate: 0 OK
sin_cuota_visitante: 0 OK
sin_over_25: 0 OK
sin_under_25: 0 OK
sin_btts_yes: 0 OK
sin_btts_no: 0 OK
```

## Configuration

The scraper is controlled through `src/config.py`.

Example configuration options include:

* Tournament slug
* Date range
* BetExplorer stage IDs
* Bookmakers to include
* Reference bookmaker
* Markets to scrape
* Output file path
* Browser mode
* Request delays
* Retry settings
* Debug mode

## Installation

Clone the repository and install the required dependencies:

```bash
pip install -r requirements.txt
```

Install Playwright browsers:

```bash
playwright install
```

## Usage

Run the scraper from the project root:

```bash
python src/betexplorer_scraper.py
```

To use a custom configuration file:

```bash
python src/betexplorer_scraper.py --config path/to/custom_config.py
```

## Output Files

The scraper can export results in Excel or CSV format.

Example Excel sheets include:

* `matches`
* `odds_long`
* `validation_summary`
* `match_validation`
* `market_counts`

## Potential Use Cases

* Sports data collection
* Football analytics
* Betting market research
* Historical odds analysis
* Data quality validation
* Dataset preparation for predictive modeling
* Dashboard and reporting workflows

## Disclaimer

This project is intended for educational and portfolio purposes only. It does not provide betting advice and should not be used as a commercial betting data product.
