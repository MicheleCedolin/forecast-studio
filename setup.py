"""Build script for the parts pyproject.toml cannot express: the native library tsfcore inside the package.

A wheel of tsfstudio contains src/tsfstudio/native/tsfcore.so (tsfcore.dll on Windows), which the package loads with
ctypes. The wheel therefore belongs to one platform but to no particular Python version: its tag is
py3-none-<platform>.

If the library is not there when the package is built (an installation from the source distribution), it is built
from cpp/ with CMake and a C++17 compiler (GCC; MinGW-w64 GCC on Windows; Apple Clang on macOS), with the flags of cpp/CMakeLists.txt
unchanged. Set TSFSTUDIO_SKIP_NATIVE_BUILD=1 to skip that step; the package then installs without the library and
reports the methods as not available until TSFSTUDIO_CPP_LIB points to one.
"""
import os
import platform
import shutil
import subprocess
import tempfile
from pathlib import Path

from setuptools import setup
from setuptools.command.build_py import build_py
from setuptools.dist import Distribution

try:
    from setuptools.command.bdist_wheel import bdist_wheel
except ImportError:  # setuptools < 70.1
    from wheel.bdist_wheel import bdist_wheel

ROOT = Path(__file__).resolve().parent
LIB_NAME = "tsfcore.dll" if platform.system() == "Windows" else "tsfcore.so"
NATIVE = ROOT / "src" / "tsfstudio" / "native"


def build_native() -> None:
    """Configure and build cpp/ in a temporary folder and copy the library into the package."""
    if shutil.which("cmake") is None:
        raise SystemExit("tsfstudio: the native library tsfcore has to be built, and CMake was not found. Install CMake "
                         "(3.16 or later) and a C++17 compiler, or install a wheel: pip install --only-binary :all: tsfstudio")
    with tempfile.TemporaryDirectory() as tmp:
        cfg = ["cmake", "-S", str(ROOT / "cpp"), "-B", tmp, "-DCMAKE_BUILD_TYPE=Release"]
        if platform.system() == "Windows":
            cfg += ["-G", "MinGW Makefiles"]
        if platform.system() == "Darwin" and os.environ.get("TSF_OSX_ARCHITECTURES"):
            cfg += ["-DCMAKE_OSX_ARCHITECTURES=" + os.environ["TSF_OSX_ARCHITECTURES"]]      # e.g. "arm64;x86_64"
        subprocess.check_call(cfg)
        subprocess.check_call(["cmake", "--build", tmp, "--config", "Release", "-j", os.environ.get("TSF_BUILD_JOBS", "4")])
        found = sorted(Path(tmp).rglob(LIB_NAME))
        if not found:
            raise SystemExit(f"tsfstudio: the build finished without {LIB_NAME}")
        NATIVE.mkdir(parents=True, exist_ok=True)
        shutil.copy2(found[0], NATIVE / LIB_NAME)


class BuildPy(build_py):
    def run(self):
        if not (NATIVE / LIB_NAME).exists() and os.environ.get("TSFSTUDIO_SKIP_NATIVE_BUILD") != "1":
            build_native()
        super().run()


class BinaryDistribution(Distribution):
    def has_ext_modules(self):          # the wheel holds a compiled library: not a pure-Python wheel
        return True


class BdistWheel(bdist_wheel):
    def get_tag(self):                  # the library is loaded with ctypes: any Python 3, one platform
        _, _, plat = super().get_tag()
        return "py3", "none", plat


setup(distclass=BinaryDistribution, cmdclass={"build_py": BuildPy, "bdist_wheel": BdistWheel})
