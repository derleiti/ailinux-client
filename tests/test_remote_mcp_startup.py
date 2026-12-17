"""Exercise the actual startup and reconnect methods without importing Qt."""
import ast
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Optional
import unittest
from unittest.mock import Mock


def make_window():
    source = Path(__file__).resolve().parents[1] / "ailinux_client/ui/main_window.py"
    tree = ast.parse(source.read_bytes(), filename=str(source))
    window_class = next(node for node in tree.body
                        if isinstance(node, ast.ClassDef) and node.name == "MainWindow")
    lifecycle = {"__init__", "_retry_mcp_connection", "_reconnect_mcp_node"}
    window_class.body = [node for node in window_class.body
                         if isinstance(node, ast.FunctionDef) and node.name in lifecycle]
    # Stub UI-only initialization and record the real lifecycle's effects.
    window_class.bases = [ast.Name(id="WindowStub", ctx=ast.Load())]
    ast.fix_missing_locations(window_class)
    code = compile(ast.Module(body=[window_class], type_ignores=[]), str(source), "exec")

    def build(saved=None, *, authenticated=True, enabled=True, available=True):
        settings = Mock()
        timer = Mock()

        def value(key, default, *, type):
            assert (key, default, type) == ("auto_connect", True, bool)
            return default if saved is None else saved

        settings.value.side_effect = value
        client = SimpleNamespace(user_id="fixture" if authenticated else "",
                                 token="fixture" if authenticated else "")

        class WindowStub:
            def __init__(self):
                self._connect_mcp_node = Mock()
                self._start_local_mcp_server = Mock()

            def __getattr__(self, _name):
                return Mock()

        scope = {
            "WindowStub": WindowStub, "APIClient": Mock, "LocalMCPExecutor": Mock,
            "QSettings": Mock(return_value=settings), "QTimer": timer,
            "MCPNodeThread": Mock, "Optional": Optional, "HAS_MCP_NODE": available,
            "HAS_SHORTCUT_MANAGER": False, "logger": logging.getLogger(__name__), "tr": str,
        }
        exec(code, scope)
        window = scope["MainWindow"](api_client=client, enable_mcp_node=enabled)
        window._start_local_mcp_server.assert_called_once_with()
        return window, timer, client

    return build


class RemoteMcpStartupTests(unittest.TestCase):
    def setUp(self):
        self.make_window = make_window()

    def test_startup_respects_remote_auto_connect(self):
        for saved, authenticated, enabled, available, connects, schedules in [
            (False, True, True, True, False, False),
            (False, False, True, True, False, False),
            (True, True, True, True, True, False),
            (True, False, True, True, False, True),
            (None, True, True, True, True, False),
            (True, True, False, True, False, False),
            (True, True, True, False, False, False),
        ]:
            with self.subTest(saved=saved, authenticated=authenticated,
                              enabled=enabled, available=available):
                window, timer, _client = self.make_window(
                    saved, authenticated=authenticated, enabled=enabled, available=available,
                )
                self.assertEqual(window._connect_mcp_node.call_count, int(connects))
                if schedules:
                    timer.singleShot.assert_called_once_with(2000, window._retry_mcp_connection)
                else:
                    timer.singleShot.assert_not_called()

    def test_startup_retry_can_connect_after_authentication(self):
        window, timer, client = self.make_window(True, authenticated=False)
        client.user_id = "fixture"
        delay, callback = timer.singleShot.call_args.args
        self.assertEqual(delay, 2000)
        callback()
        window._connect_mcp_node.assert_called_once_with()

    def test_manual_reconnect_respects_hard_disable_only(self):
        for enabled in (True, False):
            with self.subTest(enabled=enabled):
                window, _timer, _client = self.make_window(False, enabled=enabled)
                window._connect_mcp_node.reset_mock()
                window._reconnect_mcp_node()
                self.assertEqual(window._connect_mcp_node.call_count, int(enabled))
