"""Portal settings with local defaults and hosted environment overrides."""

from os import getenv

PUBLIC_ORIGIN = getenv("PORTAL_PUBLIC_ORIGIN", "http://127.0.0.1:8000")
HOST = "127.0.0.1"
PORT = 8000
ADMIN_USERNAME = getenv("PORTAL_ADMIN_USERNAME", "developer")
ADMIN_PASSWORD_HASH = getenv("PORTAL_ADMIN_PASSWORD_HASH", '16a1a1a096c759b3c834074635488db6$5ca62dc79b7300009f41b1608d2eb7aecb03069acf0b144e6d8964afa7d32739')
SIGNING_KEY = getenv("PORTAL_SIGNING_KEY", 'm5B4GrfBeWbP0l2LHfdB_1Fh7Qt9-FqCEbnB08tf8x4')
VERIFICATION_KEY = '-iqeFBfqieRCZxpt0GfvCXsp5dAXy3nK0KpFPocFGFQ'
