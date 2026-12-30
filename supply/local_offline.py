# SPDX-License-Identifier: Apache-2.0
"""Optional Linux test host egress guard. Applies to this child tree only.
Requires libseccomp. No claims of filesystem isolation or arbitrary-code containment.
"""

import ctypes as c, errno, os, socket, sys
from pathlib import Path


def disable():
    if os.getuid() == 0:
        raise RuntimeError("non-root test user required")
    sec = c.CDLL("libseccomp.so.2")
    sec.seccomp_init.argtypes = [c.c_uint32]
    sec.seccomp_init.restype = c.c_void_p
    sec.seccomp_syscall_resolve_name.argtypes = [c.c_char_p]
    sec.seccomp_rule_add.argtypes = [c.c_void_p, c.c_uint32, c.c_int, c.c_uint]
    sec.seccomp_load.argtypes = [c.c_void_p]
    sec.seccomp_release.argtypes = [c.c_void_p]
    ctx = sec.seccomp_init(0x7FFF0000)
    if not ctx:
        raise RuntimeError("seccomp unavailable")
    for name in (
        "socket",
        "connect",
        "bind",
        "listen",
        "accept",
        "accept4",
        "io_uring_setup",
    ):
        nr = sec.seccomp_syscall_resolve_name(name.encode())
        if nr < 0 or sec.seccomp_rule_add(ctx, 0x50000 | errno.EPERM, nr, 0):
            raise RuntimeError("cannot restrict network")
    if sec.seccomp_load(ctx):
        raise RuntimeError("network filter failed")
    sec.seccomp_release(ctx)
    for family in (socket.AF_INET, socket.AF_INET6):
        try:
            socket.socket(family, socket.SOCK_STREAM)
        except PermissionError:
            continue
        raise RuntimeError("socket control failed")


if __name__ == "__main__":
    disable()
    print("IPv4 and IPv6 socket creation denied in test process", flush=True)
    if len(sys.argv) > 1:
        os.closerange(3, os.sysconf("SC_OPEN_MAX"))
        os.execv(
            sys.executable,
            [
                sys.executable,
                "-IB",
                str(Path(__file__).with_name("pipeline.py")),
                *sys.argv[1:],
            ],
        )
