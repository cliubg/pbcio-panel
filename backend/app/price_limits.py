"""Compatibility import for the MIT-era A-share price-limit rules."""

import sys

from pbcio_host_core import price_limits as _implementation

sys.modules[__name__] = _implementation
