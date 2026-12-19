"""Language and build/test command detection purely from repository files."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass(frozen=True)
class DetectedProject:
    language: str
    build_command: str
    run_command: str
    image: str
    reason: str


def detect_language(repo_path: Path) -> Optional[DetectedProject]:
    """Detect language and default offline build/test commands by file inspection only."""
    if not repo_path.is_dir():
        return None
    names = {p.name for p in repo_path.iterdir()}
    exts = {p.suffix.lower() for p in repo_path.rglob("*") if p.is_file() and ".git" not in p.parts}

    if "Cargo.toml" in names:
        return DetectedProject(
            language="rust",
            build_command="cargo build --offline",
            run_command="cargo test --offline",
            image="rust:1.82-slim",
            reason="Cargo.toml present",
        )
    if "go.mod" in names:
        return DetectedProject(
            language="go",
            build_command="go build ./...",
            run_command="go test ./...",
            image="golang:1.22-bookworm",
            reason="go.mod present",
        )
    if "pom.xml" in names:
        return DetectedProject(
            language="java",
            build_command="mvn -o -q test-compile",
            run_command="mvn -o -q test",
            image="maven:3.9-eclipse-temurin-17",
            reason="pom.xml present",
        )
    if "build.gradle" in names or "build.gradle.kts" in names:
        return DetectedProject(
            language="java",
            build_command="./gradlew --offline compileJava",
            run_command="./gradlew --offline test",
            image="gradle:8.7-jdk17",
            reason="Gradle build file present",
        )
    if "CMakeLists.txt" in names:
        return DetectedProject(
            language="cpp",
            build_command="cmake -B build && cmake --build build",
            run_command="ctest --test-dir build --output-on-failure",
            image="gcc:13-bookworm",
            reason="CMakeLists.txt present",
        )
    if "Makefile" in names and (".cpp" in exts or ".cc" in exts or ".cxx" in exts):
        return DetectedProject(
            language="cpp",
            build_command="make",
            run_command="make test",
            image="gcc:13-bookworm",
            reason="Makefile with C++ sources present",
        )
    if "Makefile" in names and ".c" in exts:
        return DetectedProject(
            language="c",
            build_command="make",
            run_command="make test",
            image="gcc:13-bookworm",
            reason="Makefile with C sources present",
        )
    if ".cpp" in exts or ".cc" in exts or ".cxx" in exts:
        return DetectedProject(
            language="cpp",
            build_command="g++ -std=c++17 -O2 -Wall *.cpp -o app",
            run_command="./app",
            image="gcc:13-bookworm",
            reason="C++ source files present",
        )
    if ".c" in exts:
        return DetectedProject(
            language="c",
            build_command="gcc -O2 -Wall *.c -o app",
            run_command="./app",
            image="gcc:13-bookworm",
            reason="C source files present",
        )
    if "package.json" in names:
        return DetectedProject(
            language="node",
            build_command="npm run check",
            run_command="npm test",
            image="node:22-bookworm-slim",
            reason="package.json present",
        )
    if "pyproject.toml" in names or "requirements.txt" in names or ".py" in exts:
        return DetectedProject(
            language="python",
            build_command="python3 -m compileall -q .",
            run_command="python3 -m unittest discover -s tests -v",
            image="python:3.11-slim",
            reason="Python manifest or .py files present",
        )
    if ".java" in exts:
        return DetectedProject(
            language="java",
            build_command="javac *.java",
            run_command="java Main",
            image="eclipse-temurin:17-jdk",
            reason="Java source files present",
        )
    return None
