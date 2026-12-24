"""Password hashing with argon2id (argon2-cffi). Plain-text passwords never
touch the database; the hash string carries its own parameters so they can be
strengthened later without a migration.

Each hash or check takes argon2's memory cost (64 MiB with the library's
defaults) for as long as it runs. Unbounded, a burst of sign-ins — or a script
aiming at the sign-in form — asks for 64 MiB per request at once and the
instance runs out of memory before any limit has counted them. So at most
`CONCURRENT_HASHES` run at a time in this process and the rest wait their turn,
as image decoding does (`app/storage/images.py`). The parameters themselves are
unchanged, so existing hashes verify and `needs_rehash` still works."""

import threading

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_hasher = PasswordHasher()

CONCURRENT_HASHES = 4
_WORK = threading.BoundedSemaphore(CONCURRENT_HASHES)


def hash_password(password: str) -> str:
    with _WORK:
        return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        with _WORK:
            return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    # Reads the parameters in the string; no argon2 work, so no slot.
    try:
        return _hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True
