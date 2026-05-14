"""Detect host and recommend the right llama.cpp install command.

PaddleOCR-VL needs llama.cpp's native ``llama-server`` binary (its mtmd
multimodal layer handles Ernie-4.5-VL; the older llama-cpp-python server
does not). This script prints the install command for the detected host
and, with ``--apply``, runs it where shell-applicable.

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


# Prebuilt llama.cpp binaries (incl. llama-server) by platform/backend live
# under the GitHub release artefacts. Linking to /latest avoids pinning to a
# specific tag in source — users always see the newest build, which matters
# for recent model-arch support like PaddleOCR-VL/Ernie-VL.
LLAMA_CPP_RELEASES_URL = "https://github.com/ggml-org/llama.cpp/releases/latest"
LLAMA_CPP_SOURCE_URL = "https://github.com/ggml-org/llama.cpp"

# Bug: llama.cpp Metal backend produces garbage output on AMD discrete GPUs
# (ggml-org/llama.cpp#19563). Force Vulkan or CPU for that configuration.
# This is an engine-level bug; switching from the Python wrapper to native
# llama.cpp doesn't change it.
AMD_METAL_BAD_BUG_URL = "https://github.com/ggml-org/llama.cpp/issues/19563"


@dataclass(frozen=True)
class Recommendation:
    label: str          # human-readable target ("Apple Silicon", "Windows + NVIDIA", ...)
    command: str        # shell command (when ``runnable``) or short instructional string
    rationale: str      # short explanation; may include caveats
    backend: str        # "metal" | "cuda" | "vulkan" | "cpu"
    runnable: bool = True  # False = manual step (URL download); --apply prints instructions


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
    """Map (OS, arch, GPU) to a llama.cpp install Recommendation.

    Args:
        system: ``platform.system()`` value (Darwin / Windows / Linux).
        machine: ``platform.machine()`` value (arm64 / x86_64 / AMD64).
        gpu_vendor: one of apple / amd / nvidia / intel / unknown.
    """
    arm = machine in {"arm64", "aarch64"}

    if system == "Darwin" and arm and gpu_vendor == "apple":
        return Recommendation(
            label="Apple Silicon Mac",
            command="brew install llama.cpp",
            rationale="Homebrew ships a Metal-enabled llama.cpp build for Apple GPUs.",
            backend="metal",
        )

    if system == "Darwin" and arm:
        return Recommendation(
            label="Apple Silicon Mac (GPU vendor undetected)",
            command="brew install llama.cpp",
            rationale=(
                "Detected arm64 Darwin but could not confirm GPU vendor "
                "(system_profiler missing or timed out). Apple Silicon has no "
                "discrete non-Apple GPU, so Homebrew's Metal-enabled bottle is "
                "the right pick."
            ),
            backend="metal",
        )

    if system == "Darwin" and not arm and gpu_vendor == "amd":
        return Recommendation(
            label="Intel Mac + AMD discrete GPU",
            command="brew install llama.cpp",
            rationale=(
                "Metal backend on AMD discrete GPUs is broken (produces garbage "
                f"output: {AMD_METAL_BAD_BUG_URL}). The CPU backend in the "
                "Homebrew bottle is the safe default; pass ``-ngl 0`` to "
                "llama-server (already handled by neko's default config). For "
                "AMD GPU acceleration, build from source with Vulkan + MoltenVK."
            ),
            backend="cpu",
        )

    if system == "Darwin" and not arm:
        return Recommendation(
            label="Intel Mac (no detected GPU)",
            command="brew install llama.cpp",
            rationale="Homebrew CPU-backend build. Slow but correct.",
            backend="cpu",
        )

    if system == "Windows" and gpu_vendor == "nvidia":
        return Recommendation(
            label="Windows + NVIDIA GPU",
            command=(
                f"Download CUDA prebuilt: {LLAMA_CPP_RELEASES_URL}"
                " (pick llama-*-bin-win-cuda-*-x64.zip, extract, add to PATH)"
            ),
            rationale=(
                "Prebuilt CUDA binaries are published per release. Match the "
                "archive's CUDA suffix (cu11.7 / cu12.4) to your installed "
                "toolkit. Alternative: build from source with "
                f"``cmake -B build -DGGML_CUDA=ON && cmake --build build --config Release`` "
                f"from a checkout of {LLAMA_CPP_SOURCE_URL}."
            ),
            backend="cuda",
            runnable=False,
        )

    if system == "Windows" and gpu_vendor in ("amd", "intel"):
        return Recommendation(
            label=f"Windows + {gpu_vendor.upper()} GPU",
            command=(
                f"Download Vulkan prebuilt: {LLAMA_CPP_RELEASES_URL}"
                " (pick llama-*-bin-win-vulkan-x64.zip, extract, add to PATH)"
            ),
            rationale="Vulkan backend is native on Windows. Requires Vulkan runtime installed.",
            backend="vulkan",
            runnable=False,
        )

    if system == "Windows":
        return Recommendation(
            label="Windows (no detected GPU)",
            command=(
                f"Download CPU prebuilt: {LLAMA_CPP_RELEASES_URL}"
                " (pick llama-*-bin-win-cpu-x64.zip, extract, add to PATH)"
            ),
            rationale="CPU-only build. Adequate for testing; slow for production OCR.",
            backend="cpu",
            runnable=False,
        )

    if system == "Linux" and gpu_vendor == "nvidia":
        return Recommendation(
            label="Linux + NVIDIA GPU",
            command=(
                f"Download CUDA prebuilt: {LLAMA_CPP_RELEASES_URL}"
                " (pick llama-*-bin-ubuntu-x64-cuda-*.zip, extract, add to PATH)"
            ),
            rationale=(
                "Prebuilt CUDA binaries published per release. Or build from "
                f"source: clone {LLAMA_CPP_SOURCE_URL} then "
                "``cmake -B build -DGGML_CUDA=ON && cmake --build build --config Release``."
            ),
            backend="cuda",
            runnable=False,
        )

    if system == "Linux" and gpu_vendor in ("amd", "intel"):
        return Recommendation(
            label=f"Linux + {gpu_vendor.upper()} GPU",
            command=(
                f"Download Vulkan prebuilt: {LLAMA_CPP_RELEASES_URL}"
                " (pick llama-*-bin-ubuntu-vulkan-x64.zip, extract, add to PATH)"
            ),
            rationale="Vulkan backend. Requires Vulkan SDK packages installed.",
            backend="vulkan",
            runnable=False,
        )

    return Recommendation(
        label=f"{system} / {machine} / {gpu_vendor}",
        command=(
            f"Download CPU prebuilt: {LLAMA_CPP_RELEASES_URL}, or build from "
            f"source ({LLAMA_CPP_SOURCE_URL}) with "
            "``cmake -B build && cmake --build build --config Release``."
        ),
        rationale="No specific match — falling back to CPU-only prebuilt or source build.",
        backend="cpu",
        runnable=False,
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

    if not rec.runnable:
        print(
            "This recommendation requires a manual step (download + extract). "
            "Follow the instructions above; --apply has nothing to run."
        )
        return 1

    answer = input("Run this command now? [y/N] ").strip().lower()
    if answer != "y":
        print("Aborted.")
        return 1

    return subprocess.call(rec.command, shell=True)


if __name__ == "__main__":
    sys.exit(main())
