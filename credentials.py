"""Store an opt-in school login with Windows user-scoped DPAPI."""
import ctypes
from ctypes import wintypes
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

LOGIN_FILE = Path(__file__).resolve().with_name(".login.dpapi")
UI_FORBIDDEN = 1


class DataBlob(ctypes.Structure):
    _fields_ = [("length", wintypes.DWORD), ("data", ctypes.c_void_p)]


def dpapi(data, protect):
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    operation = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    operation.argtypes = [
        ctypes.POINTER(DataBlob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
        ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DataBlob),
    ]
    operation.restype = wintypes.BOOL
    source = ctypes.create_string_buffer(data)
    input_blob = DataBlob(len(data), ctypes.addressof(source))
    output_blob = DataBlob()
    try:
        if not operation(ctypes.byref(input_blob), None, None, None, None,
                         UI_FORBIDDEN, ctypes.byref(output_blob)):
            raise ctypes.WinError(ctypes.get_last_error())
        return ctypes.string_at(output_blob.data, output_blob.length)
    finally:
        ctypes.memset(source, 0, len(source))
        if output_blob.data:
            ctypes.memset(output_blob.data, 0, output_blob.length)
            kernel32.LocalFree(output_blob.data)


def save_login(account, password):
    encrypted = dpapi(json.dumps([account, password]).encode("utf-8"), protect=True)
    with NamedTemporaryFile(dir=LOGIN_FILE.parent, prefix=".login-", suffix=".dpapi",
                            delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(encrypted)
            stream.close()
            temporary.replace(LOGIN_FILE)
        finally:
            stream.close()
            temporary.unlink(missing_ok=True)


def load_login():
    try:
        encrypted = LOGIN_FILE.read_bytes()
    except FileNotFoundError:
        return None
    account, password = json.loads(dpapi(encrypted, protect=False))
    if not isinstance(account, str) or not account or not isinstance(password, str) or not password:
        raise ValueError("Invalid local login settings")
    return account, password


def clear_login():
    LOGIN_FILE.unlink(missing_ok=True)
