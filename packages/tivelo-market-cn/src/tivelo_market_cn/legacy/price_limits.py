"""Legacy market preset with the MIT-era price-limit primitives."""

from datetime import date

from pbcio_host_core.price_limits import (
    BEIJING_BOARD_LIMIT,
    BJ_OPENING_DATE,
    GEM_20PCT_LIMIT_START_DATE,
    GEM_REGISTRATION_DATE,
    GROWTH_BOARD_LIMIT,
    LEGACY_MAIN_BOARD_ST_LIMIT,
    MAIN_BOARD_LIMIT,
    MAIN_BOARD_REGISTRATION_DATE,
    MAIN_BOARD_ST_LIMIT_CHANGE_DATE,
    NO_LIMIT_CALENDAR_MARGIN_DAYS,
    NO_LIMIT_CALENDAR_MARGIN_DAYS_BJ,
    NO_LIMIT_WINDOW_TRADING_DAYS,
    NO_LIMIT_WINDOW_TRADING_DAYS_BJ,
    STAR_REGISTRATION_DATE,
    board_limit_pct,
    is_no_limit_day,
    is_risk_warning_name,
    no_limit_window_days,
    no_limit_window_margin_days,
    numpy_gem_pre_registration_vector,
    numpy_limit_pct_for_date,
    numpy_limit_pct_vectors,
    numpy_limit_price,
    numpy_price_limit_matrix,
    parse_listing_date,
    polars_is_risk_warning_name,
    polars_limit_price,
    polars_price_limit_pct,
    price_limit_pct,
    write_numpy_price_limit_matrix,
)


def create_legacy_minute_limits(*, configuration_json: str):
    """Bind the existing A-share board limits for compatible minute replay."""
    if configuration_json != "{}":
        raise ValueError("The legacy A-share minute preset has no adjustable fields")

    def limit_for(symbol: str, trading_date: date, name: str) -> float:
        return price_limit_pct(symbol, trading_date, is_risk_warning=is_risk_warning_name(name))

    return limit_for
