"""Old entry point, kept so existing AUTO-MAS scripts go on working.

``python wwrun.py run daily`` is the same as ``python run.py ww run daily``.
"""

import sys

from run import main

raise SystemExit(main(["ww", *sys.argv[1:]]))
