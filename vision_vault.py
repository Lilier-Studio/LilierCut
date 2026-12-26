"""Windows Credential Manager. Address changes cannot inherit an earlier key."""

import ctypes as ct
from ctypes import wintypes as win
import hashlib


class Credential(ct.Structure):
    _fields_ = [
        ("Flags", win.DWORD),
        ("Type", win.DWORD),
        ("TargetName", win.LPWSTR),
        ("Comment", win.LPWSTR),
        ("LastWritten", win.FILETIME),
        ("CredentialBlobSize", win.DWORD),
        ("CredentialBlob", ct.c_void_p),
        ("Persist", win.DWORD),
        ("AttributeCount", win.DWORD),
        ("Attributes", ct.c_void_p),
        ("TargetAlias", win.LPWSTR),
        ("UserName", win.LPWSTR),
    ]


def credential(provider, base, value=None):
    dll = ct.WinDLL("advapi32", use_last_error=True)
    name = (
        "LilierCut/Vision/"
        + provider
        + "/"
        + hashlib.sha256(base.rstrip("/").encode()).hexdigest()
    )
    if value is not None:
        if value == "":
            if not dll.CredDeleteW(name, 1, 0) and ct.get_last_error() != 1168:
                raise ValueError("无法移除凭据")
            return
        if (
            not value.isascii()
            or not value.isprintable()
            or not 8 <= len(value) <= 512
            or " " in value
        ):
            raise ValueError("API Key 格式无效")
        buf = ct.create_string_buffer(value.encode())
        item = Credential(
            Type=1,
            TargetName=name,
            CredentialBlobSize=len(value),
            CredentialBlob=ct.addressof(buf),
            Persist=2,
            UserName=provider,
        )
        if not dll.CredWriteW(ct.byref(item), 0):
            raise ValueError("无法保存 Windows 凭据")
        return
    p = ct.POINTER(Credential)()
    if not dll.CredReadW(name, 1, 0, ct.byref(p)):
        return None
    try:
        return ct.string_at(
            p.contents.CredentialBlob, p.contents.CredentialBlobSize
        ).decode()
    finally:
        dll.CredFree(p)
