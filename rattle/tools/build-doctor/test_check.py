# SPDX-License-Identifier: Apache-2.0
"""Unit tests using synthetic CPU, memory, and cgroup data."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import check


class BuildDoctorTests(unittest.TestCase):
    def test_memory_units(self):
        self.assertEqual(check.mem_total("MemTotal:  32768 kB\n"), 32 * 1024**2)
        self.assertIsNone(check.mem_total("MemFree: 100 kB\n"))

    def test_avx2_all_processors(self):
        self.assertTrue(check.avx2_support("flags : avx avx2\nflags : avx2 sse\n"))
        self.assertFalse(check.avx2_support("flags : avx2\nflags : avx\n"))
        self.assertFalse(check.avx2_support("flags : avx512f\n"))
        self.assertIsNone(check.avx2_support("Features : neon\n"))

    def test_versions(self):
        self.assertTrue(check.bash_ok("GNU bash, version 4.4.0"))
        self.assertFalse(check.bash_ok("GNU bash, version 4.3.0"))
        self.assertFalse(check.bash_ok(""))
        self.assertTrue(check.coreutils_ok("env (GNU coreutils) 8.31"))
        self.assertTrue(check.coreutils_ok("env (GNU coreutils) 9.0"))
        self.assertFalse(check.coreutils_ok("env (GNU coreutils) 8.30"))
        self.assertFalse(check.coreutils_ok("BusyBox v1.0"))

    def write(self, root, name, value):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value)

    def test_cgroup_v2_inherited_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            proc, cgroup = root / "proc", root / "cgroup"
            self.write(proc, "meminfo", f"MemTotal: {64 * check.GIB // 1024} kB\n")
            self.write(proc, "self/cgroup", "0::/parent/child\n")
            self.write(cgroup, "memory.max", "max\n")
            self.write(cgroup, "parent/memory.max", str(8 * check.GIB))
            self.write(cgroup, "parent/child/memory.max", str(16 * check.GIB))
            self.assertEqual(check.memory_capacity(proc, cgroup),
                             (64 * check.GIB, 8 * check.GIB))

    def test_cgroup_v1_and_host_cap(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            proc, cgroup = root / "proc", root / "cgroup"
            self.write(proc, "meminfo", f"MemTotal: {16 * check.GIB // 1024} kB\n")
            self.write(proc, "self/cgroup", "3:cpu:/job\n4:memory:/job\n")
            self.write(cgroup, "memory/memory.limit_in_bytes", "9223372036854771712")
            self.write(cgroup, "memory/job/memory.limit_in_bytes", str(32 * check.GIB))
            self.assertEqual(check.memory_capacity(proc, cgroup),
                             (16 * check.GIB, 16 * check.GIB))
            self.write(cgroup, "memory/job/memory.limit_in_bytes", str(4 * check.GIB))
            self.assertEqual(check.memory_capacity(proc, cgroup),
                             (16 * check.GIB, 4 * check.GIB))

    def test_cgroup_zero_limit_and_namespace_root(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            proc, cgroup = root / "proc", root / "cgroup"
            self.write(proc, "meminfo", "MemTotal: 1024 kB\n")
            self.write(proc, "self/cgroup", "0::/\n")
            self.write(cgroup, "memory.max", "0\n")
            self.assertEqual(check.memory_capacity(proc, cgroup), (1024**2, 0))

    def test_missing_and_invalid_cgroup_data(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            proc, cgroup = root / "proc", root / "cgroup"
            self.assertEqual(check.memory_capacity(proc, cgroup), (None, None))
            self.write(proc, "meminfo", "MemTotal: 1024 kB\n")
            self.write(proc, "self/cgroup", "malformed\n0::/job\n")
            self.write(cgroup, "job/memory.max", "invalid")
            self.assertEqual(check.memory_capacity(proc, cgroup), (1024**2, 1024**2))

    def test_recommendations(self):
        self.assertEqual(check.recommendation("RAM", 32, 32, 1, "GiB").status, "OK")
        self.assertEqual(check.recommendation("RAM", 16, 32, 1, "GiB").status, "WARN")
        self.assertEqual(check.recommendation("RAM", None, 32, 1, "GiB").status, "WARN")

    def test_exit_codes(self):
        ok, warn, fail = (check.Check("test", status, "") for status in ("OK", "WARN", "FAIL"))
        self.assertEqual(check.exit_status([ok, warn]), 0)
        self.assertEqual(check.exit_status([ok, warn], strict=True), 1)
        self.assertEqual(check.exit_status([ok, fail]), 1)

    def test_missing_commands(self):
        with patch.object(check.shutil, "which", return_value=None):
            self.assertEqual(check.command_check("cargo").status, "FAIL")


    def test_missing_diff_fails_bootstrap_preflight(self):
        def which(name):
            return None if name == "diff" else f"/tools/{name}"

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(check.shutil, "which", side_effect=which), \
                 patch.object(check, "version_output", return_value=""), \
                 patch.object(check, "memory_capacity", return_value=(None, None)), \
                 patch.object(check, "read_text", return_value=""):
                checks = check.inspect("bootstrap", root / "rattle", root)

        results = {result.name: result for result in checks}
        self.assertIn("diff", results)
        self.assertEqual(results["diff"].status, "FAIL")

    def test_version_check_does_not_require_executable(self):
        self.assertEqual(check.version_output(["/nonexistent-build-doctor-binary"]), "")


if __name__ == "__main__":
    unittest.main()
