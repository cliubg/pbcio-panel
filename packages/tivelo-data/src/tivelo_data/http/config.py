"""Compatibility imports for the shared MIT HTTP declarations."""

import sys

from pbcio_host_core.custom_http import config as _implementation

sys.modules[__name__] = _implementation
