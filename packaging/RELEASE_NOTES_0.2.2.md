# Forecast Studio 0.2.2

Contains tsfcore 0.4.0. On Windows and Linux the library is built as in 0.2.1 and gives the same forecasts.

## New: macOS

    pip install tsfstudio
    python -m tsfstudio app

The wheel for macOS (11 or later) contains the native library for Apple silicon and for Intel processors in one
universal file. It is built with Apple Clang, without fused multiply-add. The agreement with the reference
implementations documented for the Windows and Linux builds was measured with GCC on x86-64 and has not been measured
on macOS. On Apple silicon the test suite passes except for eight comparisons with stored reference output: five
exceed their tolerance of 1e-12 by a small factor (largest difference 3e-11), and three concern methods with long
iterative fits (ARIMA with three Fourier pairs, where 21 of 160 forecast values differ by up to 6.7 %; bagged ETS;
ETS on very short series), in which the search can end at a different model than on x86-64.

The global LightGBM methods need `pip install "tsfstudio[lightgbm]"`; CatBoost needs the CatBoost programs for macOS
(`cpp/README.md`).
