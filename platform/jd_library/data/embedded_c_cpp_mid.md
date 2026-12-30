# Embedded Engineer (C and C++)

## About the role

Implement deterministic C/C++ firmware, parsers, and storage modules with strict memory bounds.

## Requirements

Must have:

- C and C++: you write modular C or C++17 code with clear buffer bounds and resource cleanup.
- Memory safety: you prevent leaks, overflows, and undefined behavior using sanitizers or Valgrind.
- Fixed-size systems: you manage framing, checksums (CRC), or state machines deterministically.
- Build and test: you compile cleanly with Make or CMake and write automated test binaries.
- Debugging: you diagnose hangs and crashes using GDB or structured hardware logs.

Nice to have:

- POSIX serial, file, or ring-buffer abstractions.
- Cross-compilation or deterministic simulator test harnesses.
- Python wrapper scripts parsing device telemetry outputs.
