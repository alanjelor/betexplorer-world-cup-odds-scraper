CONFIG = {
    # ======================================================
    # TOURNAMENT / COMPETITION
    # ======================================================

    "sport": "football",
    "country_slug": "world",
    "tournament_slug": "world-cup-2022",

    # BetExplorer stage IDs for the 2022 FIFA World Cup
    "stages": {
        "Main": "zkyDYRLU",
        "Playoffs": "823QwKIu",
    },

    # 2022 FIFA World Cup date range
    "start_date": "2022-11-20",
    "end_date": "2022-12-18",

    # ======================================================
    # BOOKMAKERS
    # ======================================================

    "bookmakers": [
        "1xBet",
        "888sport",
        "bet365",
        "Betfair",
        "Betsafe",
        "Betsson",
        "Betway",
        "bwin",
        "ComeOn",
        "Unibet",
        "William Hill",
        "Betfair Exchange",
    ],

    "reference_bookmaker": "bet365",

    # ======================================================
    # MARKETS
    # ======================================================

    "markets": {
        "1x2": True,
        "over_under_25": True,
        "btts": True,
    },

    # ======================================================
    # OUTPUT
    # ======================================================

    "output_format": "xlsx",
    "output_file": "outputs/betexplorer_world_cup_2022.xlsx",

    # ======================================================
    # BROWSER / SCRAPING
    # ======================================================

    "headless": True,

    "min_delay": 2.5,
    "max_delay": 5.5,

    "max_match_retries": 3,
    "retry_delay": 6,

    "debug": False,
    "debug_dir": "debug_betexplorer",
}