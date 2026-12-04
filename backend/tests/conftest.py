import shutil
import sys
import uuid
from pathlib import Path

import pytest

BASE_DIR = Path(__file__).resolve().parent.parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

_TMP_ROOT = Path(__file__).resolve().parent / ".tmp_pytest"


@pytest.fixture
def tmp_path():
    _TMP_ROOT.mkdir(parents=True, exist_ok=True)
    run_dir = _TMP_ROOT / f"run_{uuid.uuid4().hex[:10]}"
    run_dir.mkdir(parents=True, exist_ok=True)
    try:
        yield run_dir
    finally:
        shutil.rmtree(run_dir, ignore_errors=True)
