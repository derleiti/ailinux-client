#!/usr/bin/env python3
"""
AILinux Client - Main Entry Point
==================================

Usage:
    python -m ailinux_client                 # Normal mode
    python -m ailinux_client --desktop       # Desktop mode (fullscreen panel)
    python -m ailinux_client --server URL    # Custom server
    python -m ailinux_client --hwinfo        # Show hardware info
"""
import sys
import os

# ============================================================================
# CRITICAL: Qt Environment Setup BEFORE any Qt imports!
# ============================================================================
# Suppress noisy Qt scenegraph timing logs
os.environ['QSG_INFO'] = '0'
os.environ['QT_LOGGING_RULES'] = 'qt.scenegraph.time.*=false;qt.scenegraph.general=false;qt.qpa.*=false'

# Keep the existing Linux X11/XWayland defaults; elsewhere let Qt select
# its native platform plugin. setdefault preserves caller-provided overrides.
if sys.platform.startswith("linux"):
    os.environ.setdefault('QT_QPA_PLATFORM', 'xcb')
    os.environ.setdefault('QT_XCB_GL_INTEGRATION', 'xcb_glx')
# Faster update cycle for high-refresh displays
os.environ.setdefault('QT_QPA_UPDATE_IDLE_TIME', '5')

import argparse
import signal
import atexit
import logging
from pathlib import Path

# Add parent to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

# Setup logging early
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger("ailinux.main")

# ============================================================================
# Hardware Detection & Qt Optimization (BEFORE QApplication!)
# ============================================================================

def setup_hardware_acceleration():
    """Setup Qt environment variables based on hardware capabilities.
    MUST be called BEFORE QApplication is created!
    
    NOTE: AILinux uses Qt Widgets, NOT Qt Quick/QML!
    - QSG_* variables are for Qt Quick only - we don't use them
    - We use QSurfaceFormat for OpenGL configuration
    - Chromium flags affect only QWebEngineView
    """
    try:
        from ailinux_client.core.hardware_detect import hardware_detector, get_qt_hints

        logger.info("Detecting hardware capabilities...")
        hints = get_qt_hints()
        
        # Performance tier optimizations
        tier = hints.get('performance_tier', 'medium')
        thread_count = hints.get('thread_count', 4)
        
        # Enable GPU rasterization for WebEngine (Chromium)
        # This is the ONLY place where GPU flags matter for our app
        chromium_flags = (
            '--enable-gpu-rasterization '
            '--enable-native-gpu-memory-buffers '
            '--enable-accelerated-video-decode '
            '--enable-accelerated-mjpeg-decode '
            '--enable-zero-copy '
            '--enable-features=VaapiVideoDecoder '
            '--disable-frame-rate-limit '
            '--ignore-gpu-blocklist'
        )
        os.environ.setdefault('QTWEBENGINE_CHROMIUM_FLAGS', chromium_flags)
        
        # Thread pool for Qt
        os.environ.setdefault('QT_THREAD_COUNT', str(thread_count))
        
        # High DPI scaling
        if tier in ('high', 'medium'):
            os.environ.setdefault('QT_ENABLE_HIGHDPI_SCALING', '1')
            os.environ.setdefault('QT_SCALE_FACTOR_ROUNDING_POLICY', 'PassThrough')

        logger.info(f"Hardware optimization: tier={tier}, threads={thread_count}")
        return hints

    except Exception as e:
        logger.warning(f"Hardware detection failed, using defaults: {e}")
        return {}

# Run hardware setup BEFORE importing Qt
_hw_hints = setup_hardware_acceleration()

# ============================================================================
# CRITICAL: QSurfaceFormat MUST be set BEFORE any Qt widget imports!
# ============================================================================
from PyQt6.QtGui import QSurfaceFormat

def _setup_surface_format():
    """Configure OpenGL surface format for optimal performance.
    
    MUST be called before QApplication and QWebEngineView imports!
    """
    fmt = QSurfaceFormat()
    
    # Double buffering for smooth rendering
    fmt.setSwapBehavior(QSurfaceFormat.SwapBehavior.DoubleBuffer)
    
    # Request OpenGL 4.6 (your RX 7700 XT supports it!)
    # Falls back automatically if not available
    fmt.setMajorVersion(4)
    fmt.setMinorVersion(6)
    fmt.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
    
    # V-Sync: Adaptive for high-end, standard for others
    tier = _hw_hints.get('performance_tier', 'medium')
    if tier == 'high':
        fmt.setSwapInterval(-1)  # Adaptive V-Sync
    else:
        fmt.setSwapInterval(1)   # Standard V-Sync
    
    # Antialiasing for high-end systems
    if _hw_hints.get('antialiasing', False):
        fmt.setSamples(4)  # 4x MSAA
    
    # Depth and stencil buffers for proper rendering
    fmt.setDepthBufferSize(24)
    fmt.setStencilBufferSize(8)
    
    # Set as default BEFORE any widget creation
    QSurfaceFormat.setDefaultFormat(fmt)
    
    logger.info(f"OpenGL surface format: {fmt.majorVersion()}.{fmt.minorVersion()} "
                f"Core, SwapInterval={fmt.swapInterval()}, MSAA={fmt.samples()}")

# Apply surface format NOW, before Qt widget imports
_setup_surface_format()

from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import Qt

# IMPORTANT: Import WebEngine AFTER surface format is set
from PyQt6.QtWebEngineWidgets import QWebEngineView  # noqa: F401


def parse_args():
    """Parse command line arguments"""
    parser = argparse.ArgumentParser(
        description="AILinux Desktop Client",
        formatter_class=argparse.RawDescriptionHelpFormatter
    )

    parser.add_argument(
        "--desktop", "--desktop-mode",
        action="store_true",
        help="Launch in full desktop mode with panel"
    )

    parser.add_argument(
        "--weather",
        default=os.getenv("WEATHER_LOCATION", ""),
        help="Weather location for panel"
    )

    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug logging"
    )

    parser.add_argument(
        "--safe-mode",
        action="store_true",
        help="Stability mode: software render + disable local/remote MCP startup"
    )

    parser.add_argument(
        "--hwinfo",
        action="store_true",
        help="Show hardware information and exit"
    )

    parser.add_argument(
        "--software-render",
        action="store_true",
        help="Force software rendering (disable GPU)"
    )

    parser.add_argument(
        "--no-local-mcp",
        action="store_true",
        help="Disable local MCP stdio server startup"
    )

    parser.add_argument(
        "--no-mcp-node",
        action="store_true",
        help="Disable remote MCP node websocket connection"
    )

    parser.add_argument(
        "--server",
        default="",
        help="Override API server base URL (default: https://api.ailinux.me)"
    )

    parser.add_argument(
        "--enable-autostart",
        action="store_true",
        help="Enable autostart on boot (systemd)"
    )

    parser.add_argument(
        "--disable-autostart",
        action="store_true",
        help="Disable autostart on boot (systemd)"
    )

    return parser.parse_args()


def manage_autostart(enable: bool) -> bool:
    """Enable or disable systemd autostart service."""
    import subprocess
    try:
        action = "enable" if enable else "disable"
        result = subprocess.run(
            ["systemctl", "--user", action, "ailinux-client"],
            capture_output=True,
            text=True
        )
        return result.returncode == 0
    except Exception as e:
        logger.error(f"Failed to {action} autostart: {e}")
        return False


def is_autostart_enabled() -> bool:
    """Check if autostart is enabled."""
    import subprocess
    try:
        result = subprocess.run(
            ["systemctl", "--user", "is-enabled", "ailinux-client"],
            capture_output=True,
            text=True
        )
        return result.stdout.strip() == "enabled"
    except Exception:
        return False


def main():
    """Main entry point"""
    from ailinux_client.bug_reporter import install as install_bug_reporter
    from ailinux_client.version import VERSION
    install_bug_reporter(app="AILinux Client", repo="ailinux-client", version=VERSION, channel="desktop")
    args = parse_args()
    env_true = {"1", "true", "yes", "on"}

    if os.getenv("AILINUX_SAFE_MODE", "").strip().lower() in env_true:
        args.safe_mode = True
    if os.getenv("AILINUX_NO_LOCAL_MCP", "").strip().lower() in env_true:
        args.no_local_mcp = True
    if os.getenv("AILINUX_NO_MCP_NODE", "").strip().lower() in env_true:
        args.no_mcp_node = True
    if not args.server and os.getenv("API_BASE_URL"):
        args.server = os.getenv("API_BASE_URL")

    # Handle --hwinfo command (no GUI needed)
    if args.hwinfo:
        try:
            from ailinux_client.core.hardware_detect import hardware_detector
            print(hardware_detector.get_summary())
            return 0
        except Exception as e:
            print(f"Hardware detection failed: {e}")
            return 1

    # Handle autostart commands (no GUI needed)
    if args.enable_autostart:
        if manage_autostart(True):
            print("✓ Autostart enabled")
            return 0
        else:
            print("✗ Failed to enable autostart")
            return 1

    if args.disable_autostart:
        if manage_autostart(False):
            print("✓ Autostart disabled")
            return 0
        else:
            print("✗ Failed to disable autostart")
            return 1

    # Force software rendering if requested
    if args.safe_mode:
        args.software_render = True
        args.no_local_mcp = True
        args.no_mcp_node = True
        os.environ["AILINUX_SAFE_MODE"] = "1"
        logger.info("Safe mode enabled")

    if args.software_render:
        os.environ['LIBGL_ALWAYS_SOFTWARE'] = '1'
        os.environ['QTWEBENGINE_CHROMIUM_FLAGS'] = '--disable-gpu'
        logger.info("Forced software rendering mode")

    # Debug logging
    if args.debug:
        logging.getLogger().setLevel(logging.DEBUG)

    logger.info(f"Starting AILinux Client (desktop_mode={args.desktop})")
    logger.info(f"Server: https://api.ailinux.me")

    # High DPI support - MUST be called before QApplication
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    # Create Qt application
    app = QApplication(sys.argv)
    app.setApplicationName("AILinux Client")
    app.setOrganizationName("AILinux")
    app.setOrganizationDomain("ailinux.me")

    # Dark theme
    app.setStyleSheet("""
        QWidget {
            background-color: #1a1a1a;
            color: #e0e0e0;
        }
        QLineEdit, QTextEdit, QPlainTextEdit {
            background-color: #252525;
            border: 1px solid #333;
            border-radius: 4px;
            padding: 4px;
        }
        QPushButton {
            background-color: #3b82f6;
            color: white;
            border: none;
            border-radius: 4px;
            padding: 6px 16px;
        }
        QPushButton:hover {
            background-color: #2563eb;
        }
        QPushButton:pressed {
            background-color: #1d4ed8;
        }
        QScrollBar:vertical {
            background: #252525;
            width: 10px;
        }
        QScrollBar::handle:vertical {
            background: #444;
            border-radius: 5px;
        }
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
            height: 0px;
        }
    """)

    # Initialize API client
    from ailinux_client.core.api_client import APIClient
    api_client = APIClient()
    if args.server:
        api_client.base_url = args.server.rstrip("/")
        logger.info(f"Using custom server: {api_client.base_url}")

    # Show login dialog if not authenticated
    if not api_client.is_authenticated():
        from ailinux_client.ui.login_dialog import LoginDialog
        login_dialog = LoginDialog(api_client)
        if login_dialog.exec() != login_dialog.DialogCode.Accepted:
            logger.info("Login cancelled")
            return 0

    # Create main window
    from ailinux_client.ui.main_window import MainWindow

    window = MainWindow(
        api_client=api_client,
        desktop_mode=args.desktop,
        enable_local_mcp=not args.no_local_mcp,
        enable_mcp_node=not args.no_mcp_node

    )

    # Register window for cleanup (SIGTERM, crash handling)
    try:
        from run import set_main_window
        set_main_window(window)
        logger.info("MainWindow registered for cleanup")
    except ImportError:
        pass  # run.py not in path

    # Set weather location if provided
    if args.weather and hasattr(window, 'desktop_panel'):
        window.desktop_panel.set_weather_location(args.weather)

    # Show window on primary screen and bring to front
    if args.desktop:
        window.showFullScreen()
    else:
        # Ensure window is visible on primary screen
        screen = app.primaryScreen()
        if screen:
            screen_geometry = screen.availableGeometry()
            # Center window on primary screen
            window_width = min(1600, screen_geometry.width() - 100)
            window_height = min(1000, screen_geometry.height() - 100)
            x = screen_geometry.x() + (screen_geometry.width() - window_width) // 2
            y = screen_geometry.y() + (screen_geometry.height() - window_height) // 2
            window.setGeometry(x, y, window_width, window_height)

        window.show()
        window.raise_()  # Bring to front
        window.activateWindow()  # Activate window

    logger.info("Window shown")

    # Run event loop
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
