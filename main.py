import logging
import os
import threading

from modules import config, info_manager, matrix_manager
from modules.info_manager.apis.network import Client


def play(client, finished):
    feed = info_manager.Feed(client)
    info_manager.service = feed
    control_manager = None
    try:
        import modules.control_manager as control_manager
        feed.worker.start()
        import modules.web_manager  # starts the original BITP local web service and its boot pages
        import bit_app

        if os.getenv("BITP_LIVE", "1") == "1":
            from modules.live import Live
            matrix_manager.live = Live(client, feed)
        bit_app.service.run()
    except Exception:
        logging.exception("BITP 실행 오류")
        if config.DISPLAY == 'matrix' and control_manager:
            control_manager.service.led_control(_error=True)
        matrix_manager.matrix_pages.text_page(['오류 발생', '프로그램을 재시작합니다.'], 3, 0,
                                              _text_color='orange', _status_prt=False)
        raise
    finally:
        finished.set()
        feed.close()
        if matrix_manager.live:
            matrix_manager.live.close()


def run():
    client = Client(config.BITMS_URL, config.BITMS_TOKEN)
    display = matrix_manager.open_display()
    finished = threading.Event()
    if config.DISPLAY != 'window':
        try:
            play(client, finished)
        finally:
            if config.DISPLAY == 'matrix':
                display.Clear()
        return

    # All original blocking boot and LED routines run together, Tk stays responsive.
    worker = threading.Thread(target=play, args=(client, finished), daemon=True)
    worker.start()
    display.pump()

    def watch():
        if finished.is_set():
            display.close()
        else:
            display.root.after(200, watch)

    watch()
    try:
        display.root.mainloop()
    finally:
        if not finished.is_set():
            # Page sleeps stay on the daemon thread. Stop network jobs immediately on window close.
            if info_manager.service:
                info_manager.service.close()
            if matrix_manager.live:
                matrix_manager.live.close()


if __name__ == '__main__':
    try:
        run()
    except KeyboardInterrupt:
        pass
    except ValueError as error:
        raise SystemExit(str(error)) from None
