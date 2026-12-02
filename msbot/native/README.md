# Native normalisation component (`rb8_norm2`)

A small compiled routine that speeds up the grayscale pre-pass of the monster search without changing its result.
Python side: `msbot/perception/native_match.py`. Tests: `tests/test_native_match.py`.

## What it does

- OpenCV's `matchTemplate(TM_CCOEFF_NORMED)` rebuilds the frame's integral images and runs its normalisation loop once per template. Here the integral images are built once per frame and the window statistics once per template size.
- OpenCV's own raw correlation (`matchTemplate(TM_CCORR)`) is still used, unchanged. The native routine only turns it into the normalised score, with the same arithmetic in the same order.
- **The score map has the same bits as OpenCV's.** The search covers the full frame, every reference and the same thresholds.
- Measured offline on the lab desktop: 1.7 to 1.9 times faster per detection, about 45 % less CPU per detection.

## Status: off by default

- Nothing uses it unless a caller asks: `detect_monsters(..., native=<matcher>)`, or `rb8.diagnostics.Diagnostics(..., native=True)`.
- No host (session tool, application) passes it today. Enabling it in any live session needs the lead's review first.

## One path per template

- The native path is preferred when it is available and compatible. The original OpenCV match is a fallback only.
- For one template, exactly one of the two computes the score map. There is no shadow run, no continuous comparison and no periodic duplicate detection.
- The only comparison with OpenCV is the self-test, once per process, when the matcher is created (about 0.5 s).

## States and failures

| State | When | What happens |
|---|---|---|
| `active` | The tested binary loaded and the self-test matched the installed OpenCV | Native path in use |
| `unavailable` | Binary missing, not the tested file (SHA-256), wrong version, or it cannot be loaded | Original match; a warning names the reason |
| `disabled` | Recoverable: the self-test differed, the routine refused a call, or OpenCV returned an unexpected intermediate | Native path off for the rest of the process; original match; a warning names the reason |
| `fault` | Unrecoverable: a fault inside native code (reported by `ctypes` as `OSError`) | `NativeFault` is raised now and by every later call. R-B8 stops recognising and tells its host through `on_fatal`. **Never a silent fallback** |

- The states are one-way. Nothing re-enables the native path inside a process.
- A fallback restores correctness, not speed. Heavy maps then miss the freshness limit as they do today; the freshness rule itself is unchanged and still rejects stale pictures.
- `Diagnostics.native_status()` and the R-B8 session record (`summary.json`, `metrics.jsonl`) say which path ran and why.

## Unresolved process-level risks

These are not solved by this component and cannot be solved inside one process.

- **Silent memory corruption.** A native error that writes into valid memory raises nothing. The tests found none (AddressSanitizer, boundary guards, argument checks), but tests cannot prove absence.
- **Abrupt process death** (stack overflow, fail-fast, a crash in any native library). No state can be reported and no fallback runs.
- **Key release when the process dies.** In the lab, the separate batch supervisor releases the keys after every session, crashes included. Outside the lab runner nothing does. This gap exists today for all native code in the process (OpenCV, NumPy, Qt); it needs a decision before our own native code runs in the product application.
- **A host must act on a fault.** `NativeFault` stops R-B8, but the host has to stop its own session. No host is wired to `on_fatal` yet.

## The binary

- The shipped file is identified in `BINARY.json` and pinned in `native_match.TESTED_SHA256`. A different file is never loaded.
- Windows x64 and 64-bit Python only. It depends on `KERNEL32.dll` alone; no runtime library is needed.
- Its own code uses baseline x64 instructions (SSE2) only. No GPU, no AVX requirement.
- It has been run on one machine. Compatibility with other CPUs is established by inspection, not by execution.
- Verified against OpenCV 5.1.0 and 4.13.0 (both with IPP). Another OpenCV is covered by the self-test: if it computes differently, the native path disables itself.

## Building (developers only)

- `build.cmd dll <folder>` builds the DLL into the folder you name; `build.cmd asan <folder>` runs the native tests under AddressSanitizer.
- Required: Visual Studio 2022 with the C++ x64 tools and the AddressSanitizer component. Tested toolchain versions are in `BINARY.json`.
- Never use `/fp:fast` or an `/arch` option; keep the static C runtime.
- A new binary is a new artefact. Before its hash replaces the pinned one it must pass `build.cmd asan`, `tests/test_native_match.py` and the offline robustness checks.

## Distribution

- End users never compile anything and never install a runtime: the tested DLL is shipped as a data file at `msbot/native/rb8_norm2.dll`.
- The loader finds it relative to the package, so it also works from a frozen single-EXE bundle as long as the bundle keeps that relative path.
- The hash check means an installer must ship exactly this file.
- The file is unsigned. If a security policy blocks it, the state is `unavailable` and the original match runs.
