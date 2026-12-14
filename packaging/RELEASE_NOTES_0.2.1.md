# Forecast Studio 0.2.1

Contains tsfcore 0.4.0. A packaging release: the methods, the forecasts and the interfaces are those of 0.2.0, and
results obtained with 0.2.0 are results of 0.2.1.

## New

The Python package is on PyPI:

    pip install tsfstudio
    python -m tsfstudio app          # the desktop interface in the browser
    python -m tsfstudio run --file data.tsf --method ets

- Wheels for Linux (x86-64, glibc 2.28 or later) and Windows (x86-64) contain the native library tsfcore, built with
  GCC (MinGW-w64 GCC on Windows) and the flags of `cpp/CMakeLists.txt`.
- On other platforms `pip` installs from the source distribution, which contains the C++ sources and builds the
  library with CMake and GCC during installation.
- The global LightGBM methods need LightGBM's library: `pip install "tsfstudio[lightgbm]"`.

The Windows package and the browser page are unchanged.
