"""Build FMUs on Windows with MinGW-w64 instead of Visual Studio (issue #65).

The tests skip unless a 64-bit MinGW-w64 `gcc` and `mingw32-make` are on PATH.
Put MinGW at the end of PATH, so that the `cmake` of the Python environment is
found first (the CMake bundled with some MinGW distributions cannot download
ONNX Runtime).

Set ONNX2FMU_TEST_ORT_VERSION to build with another ONNX Runtime release than
the default, for example when the default cannot be downloaded: CMake then
needs the matching archive in its cache (see docs/how-it-works.md).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
from fmpy.simulation import simulate_fmu
from fmpy.validation import validate_fmu
from loguru import logger

from onnx2fmu.app import compile, generate
from tests.test_app import assert_private_ort_library

MINGW_GENERATOR = "MinGW Makefiles"
ORT_VERSION_ENV = "ONNX2FMU_TEST_ORT_VERSION"


def gcc_machine():
    """The target triplet of the `gcc` on PATH, or "" if there is none."""
    if sys.platform != "win32" or not shutil.which("gcc") \
            or not shutil.which("mingw32-make"):
        return ""
    result = subprocess.run(["gcc", "-dumpmachine"], capture_output=True,
                            text=True)
    return result.stdout.strip() if result.returncode == 0 else ""


GCC_MACHINE = gcc_machine()
HAS_MINGW_64 = GCC_MACHINE.startswith("x86_64") and "mingw" in GCC_MACHINE


@unittest.skipUnless(HAS_MINGW_64, "needs a 64-bit MinGW-w64 gcc on Windows")
class TestMinGW(unittest.TestCase):

    def setUp(self):
        self.model_name = "example1"
        self.base_dir = Path(__file__).resolve().parent.parent \
            / "examples" / self.model_name
        self.model_path = self.base_dir / f"{self.model_name}.onnx"
        self.tmpdir = Path(tempfile.mkdtemp(prefix="onnx2fmu_test_"))
        self.addCleanup(shutil.rmtree, self.tmpdir, ignore_errors=True)

    def description(self, fmi_version):
        """Write a copy of the example description for `fmi_version`."""
        description = json.loads(
            (self.base_dir / f"{self.model_name}Description.json").read_text())
        description["FMIVersion"] = fmi_version
        ort_version = os.environ.get(ORT_VERSION_ENV)
        if ort_version:
            description["onnxRuntimeVersion"] = ort_version
        path = self.tmpdir / f"description{fmi_version}.json"
        path.write_text(json.dumps(description), encoding="utf-8")
        return path, description

    def build(self, fmi_version, fmi_platform="x86_64-windows"):
        description_path, description = self.description(fmi_version)
        target_path = self.tmpdir / f"target{fmi_version}"
        generate(
            model_path=self.model_path,
            model_description_path=description_path,
            target_folder=target_path
        )
        compile(
            target_folder=target_path,
            model_description_path=description_path,
            destination=self.tmpdir,
            fmi_platform=fmi_platform,
            cmake_config="Release",
            generator=MINGW_GENERATOR
        )
        return self.tmpdir / f"{description['name']}.fmu"

    def assert_fmu_contents(self, fmu_path, platform_folder):
        with zipfile.ZipFile(fmu_path) as fmu_zip:
            names = fmu_zip.namelist()
        self.assertIn(
            f"binaries/{platform_folder}/{fmu_path.stem}.dll", names)
        # MinGW-w64 writes an import library next to the DLL; it must not end
        # up in the FMU.
        self.assertEqual([n for n in names if n.endswith(".dll.a")], [])
        assert_private_ort_library(self, fmu_path)

    def test_compile_and_simulate_fmi2(self):
        fmu_path = self.build("2.0")
        self.assertTrue(fmu_path.exists())
        self.assertEqual(validate_fmu(fmu_path), [])
        self.assert_fmu_contents(fmu_path, "win64")
        signals = np.genfromtxt(self.base_dir / "Example1_in.csv",
                                delimiter=",", names=True)
        results = simulate_fmu(
            fmu_path,
            start_time=0,
            stop_time=100,
            output_interval=1,
            step_size=1,
            input=signals,
        )
        results = np.vstack([results[field] for field in
                             results.dtype.names if field != "time"]).T
        # Skip the first step, which is obtained before the first doStep
        results = results[1:]
        reference = pd.read_csv(self.base_dir / "Example1_ref.csv",
                                index_col="time")
        np.testing.assert_allclose(results, reference.values, atol=1e-4)

    def test_compile_fmi3(self):
        fmu_path = self.build("3.0")
        self.assertTrue(fmu_path.exists())
        self.assertEqual(validate_fmu(fmu_path), [])
        self.assert_fmu_contents(fmu_path, "x86_64-windows")

    def test_32_bit_platform_needs_a_32_bit_compiler(self):
        # MinGW has no equivalent of the Visual Studio -A flag: a 64-bit gcc
        # cannot build the "win32" FMI platform and CMake must say so, instead
        # of packaging a 64-bit DLL under binaries/win32.
        messages = []
        sink = logger.add(lambda message: messages.append(str(message)))
        self.addCleanup(logger.remove, sink)
        with self.assertRaises(subprocess.CalledProcessError):
            self.build("2.0", fmi_platform="x86-windows")
        self.assertTrue(
            any("needs a 32-bit compiler" in m for m in messages),
            "CMake did not explain the architecture mismatch.")


if __name__ == "__main__":
    unittest.main()
