"""Stopping Drop twice (tray Quit, then the tray loop ending) must not raise."""
import asyncio
import threading

from drop.main import stop_server


def test_stop_server_before_start_and_after_close():
    assert stop_server(None, None) is False
    loop = asyncio.new_event_loop()
    ev = asyncio.Event()
    loop.close()
    assert stop_server(loop, ev) is False  # used to raise "Event loop is closed"


def test_stop_server_twice_like_tray_quit():
    state = {}
    ready = threading.Event()

    def run():
        loop = asyncio.new_event_loop()
        state["loop"], state["ev"] = loop, asyncio.Event()
        ready.set()
        try:
            loop.run_until_complete(state["ev"].wait())
        finally:
            loop.close()

    t = threading.Thread(target=run)
    t.start()
    ready.wait(5)
    assert stop_server(state["loop"], state["ev"]) is True   # tray "Quit"
    t.join(5)
    assert not t.is_alive()
    assert stop_server(state["loop"], state["ev"]) is False  # tray loop ends → second stop is a no-op
