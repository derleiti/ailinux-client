"""Exercise native packaging entry defaults at the first Qt import."""

import importlib.abc
import os
from pathlib import Path
import runpy
import sys
import types
import unittest
from unittest import mock


_ENTRY = Path(__file__).resolve().parents[1] / "ailinux_client" / "main.py"
_QPA = "QT_QPA_PLATFORM"
_XCB_GL = "QT_XCB_GL_INTEGRATION"


class _ReachedQt(Exception):
    pass


class _QtImportBoundary(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "PyQt6":
            raise _ReachedQt
        return None


class StartupPlatformTests(unittest.TestCase):
    def _env_at_first_qt_import(self, platform, env):
        hardware = types.ModuleType("ailinux_client.core.hardware_detect")
        hardware.hardware_detector = object()
        hardware.get_qt_hints = lambda: {}
        with (
            mock.patch.object(sys, "platform", platform),
            mock.patch.object(sys, "path", list(sys.path)),
            mock.patch.object(sys, "meta_path", [_QtImportBoundary(), *sys.meta_path]),
            mock.patch.dict(sys.modules, {hardware.__name__: hardware}),
            mock.patch.dict(os.environ, env, clear=True),
            mock.patch("logging.basicConfig"),
        ):
            # Other tests may already have loaded Qt. Always stop before any Qt code runs.
            for name in tuple(sys.modules):
                if name == "PyQt6" or name.startswith("PyQt6."):
                    del sys.modules[name]
            with self.assertRaises(_ReachedQt):
                runpy.run_path(str(_ENTRY), run_name="packaged_entry_fixture")
            return {key: os.environ[key] for key in (_QPA, _XCB_GL) if key in os.environ}

    def test_linux_keeps_xcb_and_glx_defaults(self):
        self.assertEqual(self._env_at_first_qt_import("linux", {}),
                         {_QPA: "xcb", _XCB_GL: "xcb_glx"})

    def test_windows_and_macos_leave_native_qt_defaults_unset(self):
        for platform in ("win32", "darwin"):
            with self.subTest(platform=platform):
                self.assertEqual(self._env_at_first_qt_import(platform, {}), {})

    def test_explicit_overrides_are_preserved(self):
        for platform, qpa in (
            ("linux", "wayland"),
            ("linux", "offscreen"),
            ("linux", "wayland;xcb"),
            ("win32", "offscreen"),
            ("darwin", "minimal"),
        ):
            with self.subTest(platform=platform, qpa=qpa):
                env = {_QPA: qpa, _XCB_GL: "caller-gl-setting"}
                self.assertEqual(self._env_at_first_qt_import(platform, env), env)
