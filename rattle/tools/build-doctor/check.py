#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Read-only environment checks before building or running Rattle."""

import argparse
from dataclasses import dataclass
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess

GIB = 1024**3
GB = 1000**3

# Resource recommendations from rattle/README.md, not hard requirements.
# The bootstrap does not have its own documented disk estimate.
RESOURCES = {
    "bootstrap": (32 * GIB, 10 * GB),
    "run": (16 * GIB, 10 * GB),
    "test": (32 * GIB, 100 * GB),
}


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    detail: str


def read_text(path):
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return ""


def mem_total(meminfo):
    match = re.search(r"^MemTotal:\s+(\d+)\s+kB\s*$", meminfo, re.MULTILINE)
    return int(match.group(1)) * 1024 if match else None


def finite_limit(path):
    value = read_text(path).strip()
    # cgroup v2 uses 'max'; cgroup v1 often uses a very large integer.
    if value.isascii() and value.isdecimal() and len(value) <= 20:
        limit = int(value)
        if 0 <= limit < 2**60:
            return limit
    return None


def cgroup_memory_limits(proc_root, cgroup_root):
    """Find readable memory limits at conventional Linux cgroup mount paths."""
    groups = []
    for line in read_text(proc_root / "self/cgroup").splitlines():
        fields = line.split(":", 2)
        if len(fields) != 3:
            continue
        _, controllers, group = fields
        relative = Path(group.lstrip("/"))
        if ".." in relative.parts or relative.is_absolute():
            continue
        if controllers == "":
            groups.append((cgroup_root, relative, "memory.max"))
        elif "memory" in controllers.split(","):
            groups.append(
                (cgroup_root / "memory", relative, "memory.limit_in_bytes")
            )

    limits = []
    for mount, relative, filename in groups:
        # A parent cgroup can impose a tighter limit. Checking the mount root
        # also covers containers with a cgroup namespace rooted at their group.
        for directory in (relative, *relative.parents, Path(".")):
            limit = finite_limit(mount / directory / filename)
            if limit is not None:
                limits.append(limit)
    return limits


def memory_capacity(proc_root=Path("/proc"), cgroup_root=Path("/sys/fs/cgroup")):
    """Return host capacity and the tightest visible memory capacity."""
    host = mem_total(read_text(proc_root / "meminfo"))
    limits = cgroup_memory_limits(proc_root, cgroup_root)
    if host is not None:
        limits.append(host)
    return host, min(limits) if limits else None


def avx2_support(cpuinfo):
    flags = [
        set(line.split(":", 1)[1].split())
        for line in cpuinfo.splitlines()
        if line.split(":", 1)[0].strip() == "flags" and ":" in line
    ]
    return all("avx2" in cpu for cpu in flags) if flags else None


def version_output(command):
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=3,
            check=False,
            env={**os.environ, "LC_ALL": "C"},
        )
        return result.stdout if result.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def bash_ok(output):
    match = re.search(r"GNU bash, version (\d+)\.(\d+)", output)
    return bool(match and tuple(map(int, match.groups())) >= (4, 4))


def coreutils_ok(output):
    match = re.search(r"\(GNU coreutils\) (\d+)\.(\d+)", output)
    return bool(match and tuple(map(int, match.groups())) >= (8, 31))


def command_check(name):
    location = shutil.which(name)
    return Check(name, "OK" if location else "FAIL", location or "not on PATH")


def recommendation(name, available, required, unit, unit_name):
    target = f"{required / unit:g} {unit_name} recommended"
    if available is None:
        return Check(name, "WARN", f"unknown; {target}")
    detail = f"{available / unit:.1f} {unit_name}; {target}"
    return Check(name, "OK" if available >= required else "WARN", detail)


def exit_status(checks, strict=False):
    return int(any(c.status == "FAIL" or (strict and c.status == "WARN") for c in checks))


def inspect(mode, rattle_root, disk_path):
    checks = []
    system, machine = platform.system(), platform.machine().lower()
    supported = system == "Linux" and machine in {"x86_64", "amd64"}
    checks.append(Check("Platform", "OK" if supported else "FAIL",
                        f"{system} {machine}; x86-64 Linux required"))
    if supported:
        avx2 = avx2_support(read_text(Path("/proc/cpuinfo")))
        checks.append(Check("AVX2", "WARN" if avx2 is None else "OK" if avx2 else "FAIL",
                            "CPU flags unavailable" if avx2 is None else
                            "detected" if avx2 else "not exposed to this process"))

    host, capacity = memory_capacity()
    required_ram, required_disk = RESOURCES[mode]
    ram = recommendation("Memory capacity", capacity, required_ram, GIB, "GiB")
    if host is not None and capacity != host:
        ram = Check(ram.name, ram.status, f"{ram.detail} (host: {host / GIB:.1f} GiB)")
    checks.append(ram)

    try:
        free = shutil.disk_usage(disk_path).free
    except OSError:
        free = None
    disk = recommendation("Free disk", free, required_disk, GB, "GB")
    checks.append(Check(disk.name, disk.status, f"{disk.detail} at {disk_path}"))

    if mode == "bootstrap":
        for name in ("rustup", "cargo", "gcc"):
            checks.append(command_check(name))
        bash = version_output(["/bin/bash", "--version"])
        checks.append(Check("Bash", "OK" if bash_ok(bash) else "FAIL",
                            bash.splitlines()[0] if bash_ok(bash) else
                            "/bin/bash must be GNU Bash 4.4 or later"))
        coreutils = version_output(["env", "--version"])
        checks.append(Check("Coreutils", "OK" if coreutils_ok(coreutils) else "FAIL",
                            coreutils.splitlines()[0] if coreutils_ok(coreutils) else
                            "GNU coreutils 8.31 or later required"))
        # Bootstrap compares stages 4 and 5 before installing the compiler.
        for name in ("realpath", "sha256sum", "nproc", "install", "find", "awk", "sed", "diff"):
            checks.append(command_check(name))
        antt = rattle_root.parent / "antt/Cargo.toml"
        model = rattle_root / os.environ.get("X86_MODEL", "../x86-model")
        for name, path, present in (
            ("AnTT workspace", antt, antt.is_file()),
            ("x86 model", model, (model / "x86").is_dir() and
             (model / "x86-user").is_dir()),
        ):
            checks.append(Check(name, "OK" if present else "FAIL", str(path)))
    else:
        for name in ("bazel", "gcc"):
            checks.append(command_check(name))
        compiler = rattle_root / "build/rattle"
        present = compiler.is_file() and os.access(compiler, os.X_OK)
        checks.append(Check("Rattle compiler", "OK" if present else "FAIL",
                            str(compiler) if present else
                            f"{compiler} is missing or non-executable; bootstrap first"))
    return checks


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=RESOURCES, default="bootstrap",
                        help="check bootstrap, ordinary Bazel use, or the full test suite")
    parser.add_argument("--disk-path", type=Path,
                        help="filesystem to check instead of the Rattle build directory")
    parser.add_argument("--strict", action="store_true",
                        help="exit nonzero for resource recommendations and unknowns too")
    args = parser.parse_args(argv)
    rattle_root = Path(__file__).resolve().parents[2]
    build = rattle_root / "build"
    disk_path = args.disk_path or (build if build.is_dir() else rattle_root)
    checks = inspect(args.mode, rattle_root, disk_path)
    print(f"Rattle build preflight ({args.mode})")
    for check in checks:
        print(f"[{check.status:4}] {check.name}: {check.detail}")
    print("Advisory only: does not install tools, check network access, validate the pinned "
          "Rust toolchain/target, or execute Rattle.")
    if args.mode == "bootstrap":
        print("Disk recommendation is the general getting-started estimate, "
              "not a guarantee of bootstrap disk usage.")
    if args.mode == "test" and not args.disk_path:
        print("Use --disk-path for the Bazel output/cache filesystem if it is separate.")
    return exit_status(checks, args.strict)


if __name__ == "__main__":
    raise SystemExit(main())
