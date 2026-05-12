"""Detect host and recommend the right llama-cpp-python install command.

Self-contained: no imports from the neko package. Safe to run before
``pip install -e .`` in a fresh checkout.

Usage:
    python scripts/setup_llama_cpp.py            # print recommendation
    python scripts/setup_llama_cpp.py --apply    # print then run with confirm
"""
from __future__ import annotations

import argparse
import platform
import shutil
import subprocess
import sys
from dataclasses import dataclass


CUDA_WHEEL_INDEX_CU124 = "https://abetlen.github.io/llama-cpp-python/whl/cu124/"
CUDA_WHEEL_INDEX_CU121 = "https://abetlen.github.io/llama-cpp-python/whl/cu121/"
PYPI_PLAIN = "pip install llama-cpp-python"

# Bug: llama.cpp Metal backend produces garbage output on AMD discrete GPUs
# (ggml-org/llama.cpp#19563). Force Vulkan or CPU for that configuration.
AMD_METAL_BAD_BUG_URL = "https://github.com/ggml-org/llama.cpp/issues/19563"


@dataclass(frozen=True)
class Recommendation:
    label: str          # human-readable target ("Apple Silicon", "Windows + NVIDIA", ...)
    command: str        # exact shell command to run
    rationale: str      # short explanation; may include caveats
    backend: str        # "metal" | "cuda" | "vulkan" | "cpu"


def _macos_gpu_vendor() -> str:
    """Return 'apple' / 'amd' / 'intel' / 'unknown' on macOS."""
    if shutil.which("system_profiler") is None:
        return "unknown"
    try:
        out = subprocess.check_output(
            ["system_profiler", "SPDisplaysDataType"],
            text=True, timeout=10,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return "unknown"
    lower = out.lower()
    if "apple m" in lower or "apple silicon" in lower:
        return "apple"
    if "radeon" in lower or "amd " in lower:
        return "amd"
    if "intel" in lower:
        return "intel"
    return "unknown"


def _windows_gpu_vendor() -> str:
    if shutil.which("wmic") is None and shutil.which("powershell") is None:
        return "unknown"
    try:
        if shutil.which("powershell"):
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-Command",
                 "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name"],
                text=True, timeout=10,
            )
        else:
            out = subprocess.check_output(
                ["wmic", "path", "win32_VideoController", "get", "name"],
                text=True, timeout=10,
            )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return "unknown"
    lower = out.lower()
    if "nvidia" in lower or "geforce" in lower or "rtx" in lower or "quadro" in lower:
        return "nvidia"
    if "radeon" in lower or "amd " in lower:
        return "amd"
    if "intel" in lower:
        return "intel"
    return "unknown"


def _linux_gpu_vendor() -> str:
    if shutil.which("lspci") is None:
        return "unknown"
    try:
        out = subprocess.check_output(
            ["lspci"], text=True, timeout=10,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return "unknown"
    lower = out.lower()
    if "nvidia" in lower:
        return "nvidia"
    if "amd" in lower or "advanced micro devices" in lower or "radeon" in lower:
        return "amd"
    if "intel" in lower and "vga" in lower:
        return "intel"
    return "unknown"


def detect_gpu_vendor(system: str) -> str:
    if system == "Darwin":
        return _macos_gpu_vendor()
    if system == "Windows":
        return _windows_gpu_vendor()
    if system == "Linux":
        return _linux_gpu_vendor()
    return "unknown"


def recommend(system: str, machine: str, gpu_vendor: str) -> Recommendation:
    """Map (OS, arch, GPU) to an install Recommendation.

    Args:
        system: ``platform.system()`` value (Darwin / Windows / Linux).
        machine: ``platform.machine()`` value (arm64 / x86_64 / AMD64).
        gpu_vendor: one of apple / amd / nvidia / intel / unknown.
    """
    arm = machine in {"arm64", "aarch64"}

    if system == "Darwin" and arm and gpu_vendor == "apple":
        return Recommendation(
            label="Apple Silicon Mac",
            command='CMAKE_ARGS="-DGGML_METAL=on" pip install llama-cpp-python',
            rationale="Native Metal kernels for Apple GPUs.",
            backend="metal",
        )

    if system == "Darwin" and arm:
        return Recommendation(
            label="Apple Silicon Mac (GPU vendor undetected)",
            command='CMAKE_ARGS="-DGGML_METAL=on" pip install llama-cpp-python',
            rationale=(
                "Detected arm64 Darwin but could not confirm GPU vendor "
                "(system_profiler missing or timed out). Apple Silicon has no "
                "discrete non-Apple GPU, so Metal is the right backend; if your "
                "host is unusual, fall back to the CPU-only pip install."
            ),
            backend="metal",
        )

    if system == "Darwin" and not arm and gpu_vendor == "amd":
        return Recommendation(
            label="Intel Mac + AMD discrete GPU",
            command=PYPI_PLAIN,
            rationale=(
                "Metal backend on AMD discrete GPUs is broken (produces garbage "
                f"output: {AMD_METAL_BAD_BUG_URL}). CPU-only is the safe default. "
                "For AMD GPU acceleration, install the Vulkan SDK + MoltenVK and "
                'use CMAKE_ARGS="-DGGML_VULKAN=on" pip install llama-cpp-python.'
            ),
            backend="cpu",
        )

    if system == "Darwin" and not arm:
        return Recommendation(
            label="Intel Mac (no detected GPU)",
            command=PYPI_PLAIN,
            rationale="CPU-only install. Slow but correct.",
            backend="cpu",
        )

    if system == "Windows" and gpu_vendor == "nvidia":
        return Recommendation(
            label="Windows + NVIDIA GPU",
            command=f"pip install llama-cpp-python --extra-index-url {CUDA_WHEEL_INDEX_CU124}",
            rationale=(
                "Pre-built CUDA wheel (cu124). If your CUDA toolkit is older, "
                f"swap the index for {CUDA_WHEEL_INDEX_CU121}."
            ),
            backend="cuda",
        )

    if system == "Windows" and gpu_vendor in ("amd", "intel"):
        return Recommendation(
            label=f"Windows + {gpu_vendor.upper()} GPU",
            command='set CMAKE_ARGS=-DGGML_VULKAN=on && pip install llama-cpp-python',
            rationale="Vulkan backend native on Windows. Requires Vulkan SDK installed.",
            backend="vulkan",
        )

    if system == "Windows":
        return Recommendation(
            label="Windows (no detected GPU)",
            command=PYPI_PLAIN,
            rationale="CPU-only install.",
            backend="cpu",
        )

    if system == "Linux" and gpu_vendor == "nvidia":
        return Recommendation(
            label="Linux + NVIDIA GPU",
            command=f"pip install llama-cpp-python --extra-index-url {CUDA_WHEEL_INDEX_CU124}",
            rationale=f"Pre-built CUDA wheel (cu124). Adjust index to {CUDA_WHEEL_INDEX_CU121} for older toolkits.",
            backend="cuda",
        )

    if system == "Linux" and gpu_vendor in ("amd", "intel"):
        return Recommendation(
            label=f"Linux + {gpu_vendor.upper()} GPU",
            command='CMAKE_ARGS="-DGGML_VULKAN=on" pip install llama-cpp-python',
            rationale="Vulkan backend. Requires Vulkan SDK packages installed.",
            backend="vulkan",
        )

    return Recommendation(
        label=f"{system} / {machine} / {gpu_vendor}",
        command=PYPI_PLAIN,
        rationale="No specific match — falling back to CPU-only PyPI wheel.",
        backend="cpu",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true",
                        help="After printing, ask for confirmation and run the install command.")
    args = parser.parse_args(argv)

    system = platform.system()
    machine = platform.machine()
    gpu_vendor = detect_gpu_vendor(system)
    rec = recommend(system, machine, gpu_vendor)

    print(f"Detected host: {system} / {machine} / GPU: {gpu_vendor}")
    print(f"Target:        {rec.label}")
    print(f"Backend:       {rec.backend}")
    print(f"Rationale:     {rec.rationale}")
    print()
    print("Recommended install command:")
    print(f"  {rec.command}")
    print()

    if not args.apply:
        print("Re-run with --apply to execute the command (with confirmation).")
        return 0

    answer = input("Run this command now? [y/N] ").strip().lower()
    if answer != "y":
        print("Aborted.")
        return 1

    # Use shell=True because some commands include env-var prefixes (CMAKE_ARGS=...).
    return subprocess.call(rec.command, shell=True)


if __name__ == "__main__":
    sys.exit(main())
