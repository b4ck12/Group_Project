"""Allow running via `python -m plane_ticket`."""

import sys

from plane_ticket.cli import main

if __name__ == "__main__":
    sys.exit(main())
