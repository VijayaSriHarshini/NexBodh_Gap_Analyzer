"""Shell-free entrypoint reading PORT and preparing portable SQLite for Cloud Run."""

import os
import shutil
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
VENDOR_DIR = BASE_DIR / "vendor"
if VENDOR_DIR.is_dir() and str(VENDOR_DIR) not in sys.path:
    sys.path.insert(0, str(VENDOR_DIR))
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

# Use manylinux pysqlite3-binary when vendored (Cloud Run minimal python313 omits libsqlite3.so.0)
try:
    import pysqlite3 as _pysqlite3  # type: ignore

    sys.modules["sqlite3"] = _pysqlite3
except ImportError:
    pass

# Ensure SQLite points to a writable location when running on read-only app mounts
db_env = os.environ.get("NEXBODH_DB_PATH")
if db_env:
    target = Path(db_env)
    seeded = BASE_DIR / "data" / "nexbodh.db"
    if not target.exists() and seeded.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(seeded), str(target))

import uvicorn

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    uvicorn.run("backend.main:app", host="0.0.0.0", port=port)
