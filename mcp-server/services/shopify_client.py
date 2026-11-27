"""Thin wrapper to expose the actual Shopify client implementation located deeper in the project.

The real implementation lives at `backend/app/services/shopify_client.py`.  This
wrapper simply imports everything so that test modules can do

    from services.shopify_client import test_shopify_connectivity

without having to adjust `sys.path` globally.
"""

# Add the path of the real implementation to the import search path at import time.
import sys
import pathlib

_impl_dir = pathlib.Path(__file__).resolve().parent.parent / "backend" / "app" / "services"
if str(_impl_dir) not in sys.path:
    sys.path.insert(0, str(_impl_dir))

# Re‑export the public symbols from the real module.
from shopify_client import *  # noqa: F403,F401

