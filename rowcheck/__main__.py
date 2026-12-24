"""Allow ``python -m rowcheck``."""

import sys

from rowcheck.cli import main

if __name__ == "__main__":
    sys.exit(main())
