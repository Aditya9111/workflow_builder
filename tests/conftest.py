"""Put the project root on sys.path so `import guardrails`, `models`, etc. work.

Pytest loads this before test modules, so you can run from repo root or from
``tests/``:

  python -m pytest tests/ -q
  cd tests && pytest test_guardrails_engine.py -q
"""

from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_rp = str(_ROOT)
if _rp not in sys.path:
    sys.path.insert(0, _rp)
