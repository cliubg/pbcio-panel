"""Use the shared MIT-era Beijing market clock."""

import sys

from pbcio_host_core import market_time as _implementation

sys.modules[__name__] = _implementation
