"""Exercise the real hidden standalone controls with isolated IPC fixtures."""
import argparse
import mmap
import os
from pathlib import Path
import secrets
import shutil
import struct
import subprocess
import tempfile


def run(exe, *args, expected=0):
    proc = subprocess.run([str(exe), '--selftest', *args], timeout=12)
    if proc.returncode != expected:
        raise RuntimeError(f'Panel self-test returned {proc.returncode}, expected {expected}')


def check(executable):
    with tempfile.TemporaryDirectory(prefix='panel-', dir=executable.parent) as scratch:
        exe = Path(scratch)/'CinemaMixer.exe'
        shutil.copyfile(executable, exe)
        root = exe.parent/'KinoMRX'
        root.mkdir()
        token = secrets.token_hex(16)
        other = secrets.token_hex(16)
        with mmap.mmap(-1, 4096, tagname='Local\\KinoMRX_'+token) as m, \
                mmap.mmap(-1, 4096, tagname='Local\\KinoMRX_'+other) as alt:
            for view in (m, alt):
                struct.pack_into('<I', view, 0, 0x4B4D5258)
                struct.pack_into('<4i', view, 128, 1, 85, 45, 25)
            message = 'Processing failed · original'.encode('utf-16le')
            m[512:512+len(message)] = message
            marker = root/'test-1.txt'
            marker.write_text(token, encoding='ascii')
            run(exe)
            if struct.unpack_from('<4i', m, 128) != (1, 100, 0, 0) or any(m[164:176]):
                raise RuntimeError('Idle session should only change the mix preset')
            struct.pack_into('<3i', m, 164, 230, (17 << 16) | 750, 18)
            run(exe, '--sync')
            if struct.unpack_from('<3i', m, 164) != (230, (18 << 16) | (-220 & 65535), 18):
                raise RuntimeError('Sync request or acknowledgement was corrupted')
            for state in range(5):
                struct.pack_into('<3i', m, 164, -1000, 0, 29)
                struct.pack_into('<i', m, 46*4, state % 4)
                struct.pack_into('<i', m, 51*4, state)
                run(exe)
            struct.pack_into('<3i', m, 164, 0, (32767 << 16) | 450, 32767)
            struct.pack_into('<4i', m, 128, 0, 64, 13, 20)
            (root/'test-2.txt').write_text(other, encoding='ascii')
            os.utime(marker, (1600000000, 1600000000))
            run(exe, '--sync', token)
            if struct.unpack_from('<i', m, 168)[0] != (32767 << 16) | (-220 & 65535):
                raise RuntimeError('Token did not select the requested session')
            if struct.unpack_from('<4i', alt, 128) != (1, 85, 45, 25):
                raise RuntimeError('The panel changed another player session')
            run(exe, '--sync', 'invalid', expected=1)
            marker.unlink()
            run(exe, '--sync', token, expected=9)
            if struct.unpack_from('<4i', alt, 128) != (1, 85, 45, 25):
                raise RuntimeError('Missing token unexpectedly fell back to a different player')
    print('PASS standalone preset, sync slider, rapid steps, reset and token selection')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exe', type=Path)
    check(parser.parse_args().exe.resolve(strict=True))
