# Forecast Studio 0.2.2

Contains tsfcore 0.4.0. On Windows and Linux the library is built as in 0.2.1 and gives the same forecasts.

## New: macOS

    pip install tsfstudio
    python -m tsfstudio app

The wheel for macOS (11 or later) contains the native library for Apple silicon and for Intel processors in one
universal file. It is built with Apple Clang, without fused multiply-add. The agreement with the reference
implementations documented for the Windows and Linux builds was measured with GCC on x86-64; on macOS the forecasts
can differ from those builds in the last digits.

The global LightGBM methods need `pip install "tsfstudio[lightgbm]"`; CatBoost needs the CatBoost programs for macOS
(`cpp/README.md`).
