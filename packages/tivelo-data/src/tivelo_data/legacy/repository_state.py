"""Share the host repository state contract."""

import sys

from pbcio_host_core import repository_state as _implementation

sys.modules[__name__] = _implementation
