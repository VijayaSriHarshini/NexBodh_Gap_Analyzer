"""Shell-free entrypoint reading PORT and preparing writable SQLite DB for Cloud Run."""

import ctypes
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

# Preload bundled libsqlite3 if present (Cloud Run minimal python313 image omits it)
bundled_sqlite = VENDOR_DIR / "lib" / "libsqlite3.so.0"
if bundled_sqlite.is_file():
    try:
        ctypes.CDLL(str(bundled_sqlite), mode=ctypes.RTLD_GLOBAL)
    except OSError:
        pass

# Ensure SQLite points to a writable location when running on read-only app mounts
db_env = os.environ.get("EDVANTA_DB_PATH")
if db_env:
    target = Path(db_env)
    seeded = BASE_DIR / "data" / "edvanta.db"
    if not target.exists() and seeded.is_file():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(seeded), str(target))

import uvicorn

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    uvicorn.run("backend.main:app", host="0.0.0.0", port=port)
