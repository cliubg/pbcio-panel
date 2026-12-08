"""Share the host daily validation contract."""

import sys

from pbcio_host_core import daily_validation as _implementation

sys.modules[__name__] = _implementation
