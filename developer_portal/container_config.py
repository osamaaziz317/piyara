"""Container defaults. The image contains no developer password or signing key."""

import os

PUBLIC_ORIGIN = os.getenv("PORTAL_PUBLIC_ORIGIN", "")
ADMIN_USERNAME = "developer"
ADMIN_PASSWORD_HASH = os.getenv("PORTAL_ADMIN_PASSWORD_HASH", "")
SIGNING_KEY = os.getenv("PORTAL_SIGNING_KEY", "")
