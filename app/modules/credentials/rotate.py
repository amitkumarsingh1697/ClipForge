"""python -m app.modules.credentials.rotate: run after putting a new key first in CREDENTIAL_KEYS."""
import sys

from app.modules.credentials.service import rotate
from app.modules.platform import service as administrators

if __name__ == "__main__":
    moved, failed = rotate()
    moved += administrators.rotate()
    print(f"{moved} credentials moved to the new key, {failed} failed.")
    print("Keep the old key: some credentials still need it." if failed else "The old key can be removed now.")
    sys.exit(1 if failed else 0)
