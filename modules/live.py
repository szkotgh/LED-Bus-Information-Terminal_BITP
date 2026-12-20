"""Publish preview frames and status to BITMS without delaying the LED loop."""
import io
import json
import logging
import threading
from datetime import datetime
from time import monotonic

import socketio


class Live:
    def __init__(self, client, feed):
        self.client = client
        self.feed = feed
        self.frame = None
        self.stop = threading.Event()
        self.start = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        while not self.stop.is_set():
            socket = socketio.Client(reconnection=False)
            socket.on('reload_screens', self.feed.request_reload, namespace='/terminal')
            try:
                socket.connect(self.client.url, headers=self.client.headers,
                               namespaces=['/terminal', '/terminal/livescreen'], wait_timeout=5)
                self.feed.signal_connected.set()
                next_status = 0
                while socket.connected and not self.stop.wait(.5):
                    frame = self.frame
                    if frame is not None:
                        output = io.BytesIO()
                        frame.save(output, format='WEBP', lossless=True)
                        socket.emit('frame', {'screen': output.getvalue().hex()}, namespace='/terminal/livescreen')
                    if monotonic() >= next_status:
                        status = {'start_datetime': self.start,
                                  'service_info': [{'service_name': 'BITP', 'service_enabled': 'enabled',
                                                    'service_active': 'active'}]}
                        socket.emit('status', json.dumps(status), namespace='/terminal')
                        next_status = monotonic() + 4
            except (socketio.exceptions.SocketIOError, OSError, ValueError, KeyError):
                logging.warning('BITMS 실시간 연결 재시도 예정')
            finally:
                self.feed.signal_connected.clear()
                socket.disconnect()
            self.stop.wait(15)

    def close(self):
        self.stop.set()
        self.thread.join(timeout=2)
