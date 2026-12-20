# Development

Follow [native setup](native.md) in PowerShell 7. The release build uses Rust, MSVC and native libraries. Install the .NET 11 SDK and Chrome for the independent black-box tests. The C# projects under tests and tools do not ship with the backend.

```powershell
./tools/Setup.ps1 -Offline -NoBuild
cargo fmt --check
cargo test --locked --release -- --include-ignored
./tests/Verify.ps1 -WorkingTree
./tests/Verify.ps1
```

The last command exports the Git index, builds it, runs Rust tests including saved guitar model parity, then starts the staged executable twice under separate HTTP and browser harnesses. Results live under `.session/verify-*`. Each run uses private ports and disposable audio. Use `-Models PATH` with a shared cache. Keep `LIBTORCH` and `ORT_DYLIB_PATH` set if using external installations. For an authorized live video smoke test set `FRETLINE_TEST_YOUTUBE` to its URL before running verification.

[Studio architecture](rust.md) describes the queue, model boundary and track lifecycle. [Benchmarks](benchmarks/backends.md) explains how to compare the three backends. Earlier dataset preparation and training tools are available in the historical checkout at `cd73a93`.

## Inspect audio work

The optional Aspire project starts the same launcher with local diagnostics enabled. Run `aspire run` from the repository root. The root `aspire.config.json` points Aspire to `aspire/apphost.mts` so it skips discovery of the C# test and diagram projects. Use `FRETLINE_UI=browser` for browser mode. Inspect a split separately from tab generation. The browser's polling interval can dominate time to rendered frets after a fast detection. Diagnostics should use fixed action names and durations without titles, file paths or audio.
