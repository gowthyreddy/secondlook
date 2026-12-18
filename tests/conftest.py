import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent.parent), str(Path(__file__).resolve().parent)]

import os

os.environ.setdefault("SECONDLOOK_UPSTREAM_TOKEN", "test-upstream")  # read on import by the unit tests
