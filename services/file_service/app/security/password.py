from __future__ import annotations

import zipfile
from io import BytesIO


def is_password_protected_zip(raw: bytes) -> bool:
    try:
        with zipfile.ZipFile(BytesIO(raw)) as zf:
            for info in zf.infolist()[:5]:
                if info.flag_bits & 0x1:
                    return True
    except zipfile.BadZipFile:
        return False
    return False


def is_encrypted_office(raw: bytes) -> bool:
    if raw.startswith(b"PK"):
        return b"EncryptedPackage" in raw[:4096] or b"encryption" in raw[:8192].lower()
    return False