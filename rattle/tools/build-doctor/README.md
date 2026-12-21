# Build preflight

Rattle's bootstrap takes hours, so check the environment before starting it.
This optional diagnostic uses only the Python 3 standard library and does not
require Rattle itself. From the `rattle/` directory:

```sh
python3 tools/build-doctor/check.py
python3 tools/build-doctor/check.py --mode run
python3 tools/build-doctor/check.py --mode test --disk-path /path/to/bazel/output/filesystem
```

The default mode checks the platform, AVX2, resource recommendations, source
checkout, Bash, GNU coreutils, and whether the bootstrap's tools are on PATH.
The `run` and `test` modes instead check for Bazel and an executable
`build/rattle`. Memory and disk recommendations follow the [build guide](../../README.md).
The bootstrap's disk check uses the general getting-started estimate because
the guide does not give a separate bootstrap estimate.

Memory capacity is capped at readable cgroup v1 or v2 limits when they are
mounted under the conventional `/sys/fs/cgroup` paths. It is not a measurement
of idle memory, and unusual cgroup mounts may not be detected. Disk space is
measured for the local build filesystem by default; use `--disk-path` to
check a separate Bazel cache/output filesystem.

- `OK`: detected prerequisite or sufficient recommended capacity.
- `FAIL`: missing or unsupported prerequisite (exit status 1).
- `WARN`: resource recommendation not met or information unavailable
  (does not prevent attempts; use `--strict` to return status 1).

This is a read-only preflight, not a substitute for a successful build and
verification. It neither downloads dependencies nor checks that the pinned
Rust toolchain and musl target are installed. It does not validate the full
processor model assumptions or run the compiler. See [the threat model](../../docs/THREAT_MODEL.md)
before running any compiled programs.

## Tests

From the `rattle/` directory:

```sh
python3 -B -m unittest discover -s tools/build-doctor -p 'test_*.py'
```

The tests exercise prerequisite checks and memory-limit parsing without
requiring a compiler or modifying the host or its cgroups.
