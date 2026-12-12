"""
desktop_app.py — Desktop GUI wrapper for YouTubeScheduler.
Runs the FastAPI server in a background thread and displays it inside
a native desktop window using `pywebview`.
Unlimited version (no time lock).
"""

import os
import sys
import time
import socket
import threading
import uvicorn
import webview

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from main import app


def is_port_in_use(port: int) -> bool:
    """Check if the given port is already in use."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def run_fastapi():
    """Start the FastAPI backend server."""
    try:
        print("Starting FastAPI server...")
        uvicorn.run(
            app,
            host="127.0.0.1",
            port=8000,
            log_level="warning",
            log_config=None,
            reload=False,
        )
    except Exception:
        import traceback
        log_dir = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(log_dir, "startup_error.log"), "w", encoding="utf-8") as _f:
            traceback.print_exc(file=_f)


def wait_for_server(port: int, timeout: int = 15):
    """Wait for the FastAPI server to become active."""
    start_time = time.time()
    while time.time() - start_time < timeout:
        if is_port_in_use(port):
            print("FastAPI server is up and running!")
            return True
        time.sleep(0.5)
    return False


def on_closed():
    """Callback when the webview window is closed."""
    print("Desktop window closed. Cleaning up background schedulers...")
    import asyncio
    try:
        loop = asyncio.get_event_loop()

        async def stop_all():
            from scheduler import schedulers, stop_scheduler
            page_ids = list(schedulers.keys())
            for p_id in page_ids:
                await stop_scheduler(p_id, shutdown=True)

        if loop.is_running():
            asyncio.run_coroutine_threadsafe(stop_all(), loop)
        else:
            loop.run_until_complete(stop_all())
    except Exception as e:
        print(f"Error stopping schedulers: {e}")

    os._exit(0)


def main():
    try:
        import pyi_splash
    except Exception:
        pyi_splash = None

    port = 8000

    if not is_port_in_use(port):
        server_thread = threading.Thread(target=run_fastapi, daemon=True)
        server_thread.start()
        if not wait_for_server(port):
            if pyi_splash:
                try:
                    pyi_splash.close()
                except Exception:
                    pass
            print("Error: FastAPI server failed to start.")
            sys.exit(1)
    else:
        print(f"FastAPI server already running on port {port}.")

    print("Launching native desktop window...")
    window = webview.create_window(
        title="YouTubeScheduler — YouTube Video Upload Automation",
        url=f"http://127.0.0.1:{port}",
        width=1280,
        height=820,
        min_size=(1000, 700),
        text_select=True,
    )

    window.events.closed += on_closed

    if pyi_splash:
        def _close_splash():
            try:
                pyi_splash.close()
            except Exception:
                pass
        window.events.shown += _close_splash

    webview.start()


if __name__ == "__main__":
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    try:
        main()
    except Exception as _exc:
        import traceback
        log_dir = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(log_dir, "startup_error.log"), "w", encoding="utf-8") as _f:
            traceback.print_exc(file=_f)
        raise
