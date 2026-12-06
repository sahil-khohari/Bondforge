"""Shared timing, percentile, memory, and environment metadata helpers for BONDForge benchmarks."""

from __future__ import annotations

import os
import platform
import sys
import time
import tracemalloc
from typing import Any, Callable

import fastapi
import numpy
import pydantic
import scipy


def collect_environment_metadata() -> dict[str, Any]:
    return {
        "os": platform.platform(),
        "cpu_arch": platform.machine(),
        "cpu_cores": os.cpu_count(),
        "python_version": sys.version.split()[0],
        "packages": {
            "pydantic": pydantic.__version__,
            "numpy": numpy.__version__,
            "scipy": scipy.__version__,
            "fastapi": fastapi.__version__,
        },
    }


def measure_latency_distribution(
    fn: Callable[[], Any],
    *,
    warmup: int = 20,
    iterations: int = 300,
) -> dict[str, Any]:
    """Measure latency percentiles (ms), throughput (ops/s), and peak Python allocation."""
    for _ in range(warmup):
        fn()

    tracemalloc.start()
    samples_ns: list[int] = []
    t_start = time.perf_counter_ns()
    for _ in range(iterations):
        s0 = time.perf_counter_ns()
        fn()
        samples_ns.append(time.perf_counter_ns() - s0)
    total_ns = time.perf_counter_ns() - t_start
    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    arr_ms = numpy.array(samples_ns, dtype=numpy.float64) / 1_000_000.0
    total_s = total_ns / 1_000_000_000.0
    return {
        "warmup_iterations": warmup,
        "iterations": iterations,
        "p50_ms": float(numpy.percentile(arr_ms, 50)),
        "p95_ms": float(numpy.percentile(arr_ms, 95)),
        "p99_ms": float(numpy.percentile(arr_ms, 99)),
        "mean_ms": float(numpy.mean(arr_ms)),
        "throughput_ops_per_sec": float(iterations / total_s) if total_s > 0 else 0.0,
        "peak_traced_memory_kb": float(peak_bytes / 1024.0),
    }
