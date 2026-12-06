# BONDForge — Scalability Analysis & 10× Remediation Plan

**Phase:** Phase 6 — Bottleneck & Scaling Architecture

---

## 1. Current Architecture Scaling Characteristics

BONDForge runs as a single-process modular monolith using 28-digit `decimal.Decimal` arithmetic (`prec=28`) and Pydantic v2 validation.

### Identified Bottlenecks Under 10× Workload
1. **Python `Decimal` Object Allocation & Pure-Python Loops:**
   - Even after eliminating `calendar.monthrange` overhead and precomputing curve `ln(DF)` tables, each `BondTermSheet` valuation generates immutable Pydantic `CashFlow` instances and evaluates `Decimal` arithmetic in CPython.
   - Under a 10× batch or portfolio repricing burst, pure-Python `Decimal` + Pydantic model instantiation dominates CPU time.
2. **GIL Contention in Thread-Based Parallelism:**
   - Because `Decimal` arithmetic executes inside CPython bytecode/objects holding the GIL, `ThreadPoolExecutor` (`4–16` workers) shows limited CPU speedup on pure CPU-bound pricing (measured explicitly in `benchmarks/results.json`), unlike I/O-bound workloads.
3. **Single-Process Audit Store & JSON Serialization:**
   - At 10× API request rates, synchronous JSON parsing/serialization (`FastAPI` + `Pydantic`) and bounded `AuditStore` lock contention become non-trivial relative to core math time.

---

## 2. Proposed Remediation Architecture at 10× Scale

1. **Process-Pool / Compiled Cython or Rust Core (`PyO3`):**
   - Replace thread-based CPU fan-out with multi-process workers (`ProcessPoolExecutor`) or a GIL-free Rust/C++ fixed-point kernel (`rust_decimal` / integer micro-unit scaling) for true linear multi-core scaling across `N` cores.
2. **Dual-Path Vectorized NumPy Engine (With Scalar `Decimal` Parity Guard):**
   - For large homogeneous curve/shock matrices (`10,000+` valuations), pack cash-flow dates and amounts into contiguous `NumPy float64` arrays, retaining scalar `Decimal` for settlement-grade booking and invariant cross-checks.
3. **Immutable Schedule Caching by Content Hash:**
   - Cache deterministic `BondSchedule` objects across repeated repricing of identical term sheets (e.g., Monte Carlo / historical VaR / multi-curve shocks) using bounded LRU caches keyed on immutable term-sheet + calendar hashes.
4. **Async Queued Audit Ingestion:**
   - Offload `AuditStore` JSONL / database writes to an asynchronous non-blocking queue or external append-only log sink rather than acquiring a synchronous lock on the request thread.
