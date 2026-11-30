"""Module-level application instance, for uvicorn's reloader.

The reloader needs an import string rather than an object, because it re-imports
the module in a child process. Only used in development (``api --reload``); the
production command constructs the app directly.
"""

from trackledger.api.app import create_app
from trackledger.config import get_settings

app = create_app(get_settings())
