"""Unit tests for the CMake configure arguments that `compile` builds.

They need no compiler, so they also protect the Visual Studio arguments on
machines that cannot build with Visual Studio.
"""
import unittest
from pathlib import Path

from onnx2fmu.app import _cmake_configure_args, _is_visual_studio


def configure_args(**overrides):
    params = dict(
        target_folder=Path("target"),
        build_dir=Path("target") / "build",
        model_name="model",
        fmi_version=2,
        onnx_runtime_version=None,
        fmi_platform="",
        fmi_architecture=None,
        fmi_system="windows",
        generator="",
        cmake_config="Release",
    )
    params.update(overrides)
    return _cmake_configure_args(**params)


class TestIsVisualStudio(unittest.TestCase):

    def test_visual_studio_generators(self):
        self.assertTrue(_is_visual_studio("Visual Studio 17 2022"))
        self.assertTrue(_is_visual_studio("Visual Studio 16 2019"))

    def test_other_generators(self):
        for generator in ("", "MinGW Makefiles", "Ninja", "Unix Makefiles"):
            self.assertFalse(_is_visual_studio(generator), generator)


class TestWindowsVisualStudio(unittest.TestCase):
    """The default on Windows must stay exactly as it was before the
    `generator` option existed."""

    def test_default_arguments_x86_64(self):
        self.assertEqual(
            configure_args(fmi_platform="x86_64-windows",
                           fmi_architecture="x86_64"),
            [
                "-S", "target",
                "-B", str(Path("target") / "build"),
                "-D", "MODEL_NAME=model",
                "-D", "FMI_VERSION=2",
                "-D", "FMI_ARCHITECTURE=x86_64",
                "-G", "Visual Studio 17 2022",
                "-A", "x64",
                "-DCMAKE_C_FLAGS=/Wv:18",
            ],
        )

    def test_default_arguments_x86(self):
        args = configure_args(fmi_platform="x86-windows",
                              fmi_architecture="x86")
        self.assertEqual(args[args.index("-A") + 1], "Win32")

    def test_default_without_platform_has_no_architecture_flag(self):
        args = configure_args()
        self.assertIn("Visual Studio 17 2022", args)
        self.assertNotIn("-A", args)
        self.assertFalse(any(a.startswith("FMI_ARCHITECTURE") for a in args))

    def test_build_type_is_not_set(self):
        # Visual Studio is multi-config: the type comes from `--config`.
        args = configure_args(cmake_config="Debug")
        self.assertFalse(any(a.startswith("CMAKE_BUILD_TYPE") for a in args))

    def test_explicit_visual_studio_generator(self):
        args = configure_args(generator="Visual Studio 16 2019",
                              fmi_architecture="x86_64")
        self.assertEqual(args[args.index("-G") + 1], "Visual Studio 16 2019")
        self.assertEqual(args[args.index("-A") + 1], "x64")
        self.assertIn("-DCMAKE_C_FLAGS=/Wv:18", args)


class TestWindowsMinGW(unittest.TestCase):

    def test_mingw_arguments(self):
        self.assertEqual(
            configure_args(generator="MinGW Makefiles",
                           fmi_platform="x86_64-windows",
                           fmi_architecture="x86_64"),
            [
                "-S", "target",
                "-B", str(Path("target") / "build"),
                "-D", "MODEL_NAME=model",
                "-D", "FMI_VERSION=2",
                "-D", "FMI_ARCHITECTURE=x86_64",
                "-G", "MinGW Makefiles",
                "-D", "CMAKE_BUILD_TYPE=Release",
            ],
        )

    def test_mingw_has_no_visual_studio_arguments(self):
        for architecture in (None, "x86", "x86_64"):
            args = configure_args(generator="MinGW Makefiles",
                                  fmi_architecture=architecture)
            self.assertNotIn("-A", args, architecture)
            self.assertFalse(any("/Wv:18" in a for a in args), architecture)

    def test_mingw_build_type_follows_cmake_config(self):
        args = configure_args(generator="MinGW Makefiles",
                              cmake_config="Debug")
        self.assertIn("CMAKE_BUILD_TYPE=Debug", args)

    def test_mingw_forwards_the_requested_architecture(self):
        # The compiler decides the bit size; CMake checks that it matches.
        args = configure_args(generator="MinGW Makefiles",
                              fmi_platform="x86-windows",
                              fmi_architecture="x86")
        self.assertIn("FMI_ARCHITECTURE=x86", args)


class TestOtherPlatforms(unittest.TestCase):

    def test_linux_default_has_no_generator(self):
        args = configure_args(fmi_system="linux")
        self.assertNotIn("-G", args)
        self.assertFalse(any(a.startswith("CMAKE_BUILD_TYPE") for a in args))

    def test_explicit_generator_on_linux(self):
        args = configure_args(fmi_system="linux", generator="Ninja",
                              cmake_config="Debug")
        self.assertEqual(args[args.index("-G") + 1], "Ninja")
        self.assertIn("CMAKE_BUILD_TYPE=Debug", args)

    def test_aarch64_linux_toolchain(self):
        args = configure_args(fmi_system="linux",
                              fmi_platform="aarch64-linux",
                              fmi_architecture="aarch64")
        self.assertTrue(
            any(a.startswith("CMAKE_TOOLCHAIN_FILE=") for a in args))

    def test_darwin_architectures(self):
        x86_64 = configure_args(fmi_system="darwin",
                                fmi_platform="x86_64-darwin",
                                fmi_architecture="x86_64")
        self.assertIn("CMAKE_OSX_ARCHITECTURES=x86_64", x86_64)
        aarch64 = configure_args(fmi_system="darwin",
                                 fmi_platform="aarch64-darwin",
                                 fmi_architecture="aarch64")
        self.assertIn("CMAKE_OSX_ARCHITECTURES=arm64", aarch64)


class TestCommonArguments(unittest.TestCase):

    def test_onnx_runtime_version(self):
        args = configure_args(onnx_runtime_version="1.32.0")
        self.assertIn("LATEST_RELEASE_TAG=1.32.0", args)

    def test_no_onnx_runtime_version_keeps_the_cmake_default(self):
        args = configure_args(onnx_runtime_version=None)
        self.assertFalse(any(a.startswith("LATEST_RELEASE_TAG") for a in args))

    def test_fmi_version(self):
        self.assertIn("FMI_VERSION=3", configure_args(fmi_version=3))


if __name__ == "__main__":
    unittest.main()
