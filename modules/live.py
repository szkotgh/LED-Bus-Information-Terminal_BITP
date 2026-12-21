"""Receive deployment signals and share the latest LED frame on demand."""
import asyncio
import importlib.util
import io
import logging
import os
import threading
from time import monotonic, sleep

import socketio


PREVIEW = '/terminal/livescreen'
FRAME_INTERVAL = 1 / 30


class AudioPreview:
    """Load WebRTC off the LED thread, only after the first audio request."""

    def __init__(self, socket):
        self.socket = socket
        self.enabled = os.getenv('BITP_LIVE_AUDIO', 'auto') != '0' and importlib.util.find_spec('aiortc') is not None
        self.lock = threading.Lock()
        self.loop = None
        self.closed = False

    def request(self, message):
        with self.lock:
            if self.closed or not self.enabled:
                return
            if self.loop is None:
                if not isinstance(message, dict):
                    return
                self.loop = asyncio.new_event_loop()
                self.inbox = asyncio.Queue()
                threading.Thread(target=self.run, name='BITP-preview-audio', daemon=True).start()
            self.loop.call_soon_threadsafe(self.inbox.put_nowait, message)

    def run(self):
        try:
            from modules.preview_audio import AudioHub
            hub = AudioHub(lambda data: self.socket.emit('audio_answer', data, namespace=PREVIEW))
            self.loop.run_until_complete(hub.serve(self.inbox))
        except Exception:
            logging.exception('BITMS 오디오 열람 중단')
        finally:
            with self.lock:
                self.closed = True
            self.loop.run_until_complete(self.loop.shutdown_asyncgens())
            self.loop.close()

    def close(self):
        with self.lock:
            if not self.closed and self.loop:
                self.loop.call_soon_threadsafe(self.inbox.put_nowait, None)
            self.closed = True


def measure_server_ping(socket):
    """Time a single round trip on the display connection, even on a still frame."""
    start = monotonic()
    try:
        if socket.call('terminal_ping', namespace=PREVIEW, timeout=4) is True:
            return round((monotonic() - start) * 1000, 1)
    except (socketio.exceptions.SocketIOError, OSError):
        pass
    return False


class Preview:
    """Each subscription starts with a fresh frame, even on a static screen."""

    def __init__(self):
        self.active = threading.Event()
        self.generation = 0
        self.sent_generation = 0
        self.last_frame = None
        self.last_pixels = None
        self.next_frame = 0

    def request(self, enabled):
        if enabled:
            self.generation += 1
            self.active.set()
        else:
            self.active.clear()

    def send(self, socket, frame):
        now = monotonic()
        if not self.active.is_set() or now < self.next_frame:
            return
        self.next_frame = now + FRAME_INTERVAL
        generation = self.generation
        if frame is None or (self.sent_generation == generation and self.last_frame is frame):
            return
        pixels = frame.tobytes()
        if self.sent_generation == generation and self.last_pixels == pixels:
            self.last_frame = frame
            return

        output = io.BytesIO()
        frame.save(output, format='WEBP', lossless=True, method=0)
        if not self.active.is_set() or generation != self.generation:
            return
        socket.emit('frame', {'screen': output.getvalue().hex()}, namespace=PREVIEW)
        self.next_frame = monotonic() + FRAME_INTERVAL
        self.sent_generation = generation
        self.last_frame = frame
        self.last_pixels = pixels


class Live:
    def __init__(self, client, feed):
        self.client = client
        self.feed = feed
        self.frame = None
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        while not self.stop.is_set():
            socket = socketio.Client(reconnection=False)
            preview = Preview()
            audio = AudioPreview(socket)
            socket.on('reload_screens', self.feed.request_reload, namespace='/terminal')
            socket.on('preview', preview.request, namespace=PREVIEW)
            socket.on('latency_probe', lambda client=socket: measure_server_ping(client), namespace=PREVIEW)
            socket.on('audio_offer', audio.request, namespace=PREVIEW)
            socket.on('audio_stop', audio.request, namespace=PREVIEW)
            socket.on('disconnect', lambda *args, worker=audio: worker.close(), namespace=PREVIEW)
            try:
                socket.connect(self.client.url, headers=self.client.headers,
                               auth={'role': 'display', 'audio': audio.enabled},
                               namespaces=['/terminal', PREVIEW], wait_timeout=5)
                self.feed.signal_connected.set()
                while socket.connected and not self.stop.is_set():
                    if not preview.active.wait(.5):
                        continue
                    delay = preview.next_frame - monotonic()
                    if delay > 0:
                        sleep(delay)
                    preview.send(socket, self.frame)
            except (socketio.exceptions.SocketIOError, OSError, ValueError, KeyError):
                logging.warning('BITMS 실시간 연결 재시도 예정')
            finally:
                audio.close()
                self.feed.signal_connected.clear()
                socket.disconnect()
            self.stop.wait(15)

    def close(self):
        self.stop.set()
        self.thread.join(timeout=2)
