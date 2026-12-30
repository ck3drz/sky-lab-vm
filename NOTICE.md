# Third-party notice

## Portable QEMU archive for Windows

The GitHub release asset `qemu-win64-portable.zip` (release tag `qemu-20261218`)
is a pruned, unpacked copy of the official QEMU for Windows x64 installer:

- Upstream installer: `qemu-w64-setup-20261218.exe` (QEMU 11.2.0),
  https://qemu.weilnetz.de/w64/
- QEMU project and source code: https://www.qemu.org/
- License: GNU General Public License v2 (GPL-2.0); `COPYING` and
  `COPYING.LIB` are included inside the archive.

Only the files needed for the x86_64 system emulator (`qemu-system-x86_64.exe`,
`qemu-img.exe`, runtime DLLs and x86_64 firmware/keymaps) are kept; other
architecture emulators and documentation were removed to reduce download size.
The archive is downloaded and extracted into the user profile by `sky-lab.cmd`;
it is not committed to this repository.
