"""Make the module root importable for the live-system tests.

``retriever.py`` sits one level above ``tests/``; pytest only adds the test
file's own directory to ``sys.path``, so without this the import fails when
the suite is run from anywhere other than the module root.
"""

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
