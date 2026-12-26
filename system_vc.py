"""Build-time adaptation for the two BSD NumPy 2.2.6 Windows x64 extensions."""

from pathlib import Path

# The PyPI wheel uses a private import name for the Microsoft runtime.
# Restore the normal import name only in the separate SystemVC output tree.
WHEEL_RUNTIME = b"msvcp140-263139962577ecda4cd9469ca360a746.dll"
SYSTEM_RUNTIME = b"MSVCP140.dll"


def use_system_msvcp(source: Path, target: Path):
    import pefile

    if (
        source.name
        not in {
            "_multiarray_umath.cp313-win_amd64.pyd",
            "_pocketfft_umath.cp313-win_amd64.pyd",
        }
        or source.name != target.name
        or target.exists()
    ):
        raise ValueError("Expected a fresh staging path for NumPy 2.2.6")
    with pefile.PE(str(source), fast_load=True) as module:
        if module.OPTIONAL_HEADER.DATA_DIRECTORY[4].Size:
            raise ValueError("Cannot relink a signed extension")
        module.parse_data_directories(directories=[1])
        entries = [
            entry
            for entry in module.DIRECTORY_ENTRY_IMPORT
            if entry.dll.lower() == WHEEL_RUNTIME
        ]
        if len(entries) != 1:
            raise ValueError("Unexpected NumPy runtime import")
        entry = entries[0]
        module.set_bytes_at_rva(
            entry.struct.Name, SYSTEM_RUNTIME.ljust(len(entry.dll), b"\0")
        )
        module.OPTIONAL_HEADER.CheckSum = module.generate_checksum()
        module.write(filename=str(target))
    with pefile.PE(str(target), fast_load=True) as result:
        result.parse_data_directories(directories=[1])
        names = [item.dll for item in result.DIRECTORY_ENTRY_IMPORT]
        if SYSTEM_RUNTIME not in names or not result.verify_checksum():
            raise ValueError("NumPy system library link check failed")
