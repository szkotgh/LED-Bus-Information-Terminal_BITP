"""Poll active BITMS resources outside the display thread."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from time import monotonic
import logging
import threading
import re

from modules import config
from .apis import bus_station, weather, everline
from .apis.network import BitmsError

service = None


@dataclass(frozen=True)
class Screen:
    command: str
    values: tuple
    duration: int
    repeats: int
    id: int | None = None


def positive(value, default):
    try:
        n = int(value)
        return n if n > 0 else default
    except (TypeError, ValueError):
        return default


def playlist(rows):
    screens = []
    if not isinstance(rows, list):
        raise BitmsError('BITMS 화면 목록 오류')
    for row in sorted(rows, key=lambda r: (int(r['order_id']), int(r['id']))):
        if row.get('is_active') not in (True, '1', 'true'):
            continue
        command = row['preset_info']['command']
        values = tuple(str(row.get('value' + str(i)) or '') for i in (1, 2, 3))
        if command in ('bus_station_arrival', 'bus_station_weather'):
            if not values[0].strip().isdecimal():
                continue
            values = (values[0].strip(), *values[1:])
        elif command == 'everline':
            values = tuple(v.strip().upper() for v in values)
            if not all(re.fullmatch(r'Y1(?:1[0-9]|2[0-4])', v) for v in values):
                continue
        elif command != 'text' or not values[0].strip():
            continue
        repeat = positive(values[2], 1) if command in ('text', 'bus_station_arrival') else 1
        screens.append(Screen(command, values, positive(row.get('value4'), 5), repeat, int(row['id'])))
    return screens


def resources(screens):
    for screen in screens:
        first = screen.values[0]
        if screen.command == 'bus_station_arrival':
            yield (bus_station.station, first), 3600
            yield (bus_station.arrivals, first), 60
        elif screen.command == 'bus_station_weather':
            yield (weather.weather, first), 300
            yield (weather.air,), 1800
        elif screen.command == 'everline':
            for code in screen.values:
                yield (everline.station, code), 3600
            yield (everline.train,), everline.TRAIN_POLL_INTERVAL


def presets(client):
    return playlist(client.get('terminal/screen_preset'))


def display_state(client, mode):
    result = client.get('terminal/screen_preset', mode=mode)
    if isinstance(result, list):  # Older BITMS versions return the full playlist on every request.
        return 0, playlist(result)
    if type(result.get('revision')) is not int:
        raise BitmsError('BITMS 배포 번호 오류')
    return result['revision'], playlist(result['screens']) if mode == 'start' else None


class Feed:
    def __init__(self, client):
        self.client = client
        self.network = client
        self.everline = everline
        self.everline_api = everline.EverlineAPI(self)
        self.stop = threading.Event()
        self.worker = threading.Thread(target=self.poll, daemon=True)
        self.pool = ThreadPoolExecutor(max_workers=6)
        self.signal_connected = threading.Event()
        self.reload_requested = threading.Event()
        self.restart_requested = threading.Event()
        self.revision = None
        self.latest_revision = 0
        self.revision_lock = threading.Lock()
        self.schedule = {}
        self.jobs = {}
        self.due = {}
        self.received = {}
        self.data = {}
        self.screens = []
        self.message = 'BITMS 연결 중'
        self.online = False

    def request_reload(self, payload):
        if not isinstance(payload, dict) or type(payload.get('revision')) is not int:
            return
        with self.revision_lock:
            self.latest_revision = max(self.latest_revision, payload['revision'])
            if self.revision is not None and self.latest_revision > self.revision:
                self.reload_requested.set()

    def _restart(self):
        # Only the polling thread owns the futures. Drop results from the old display cycle.
        for job in self.jobs.values():
            job.cancel()
        self.jobs.clear()
        self.due.clear()
        self.received.clear()
        self.data = {}
        self.screens = []
        self.message = 'BITMS 연결 중'
        with self.revision_lock:
            self.revision = None
            self.reload_requested.clear()
        self.restart_requested.clear()

    def poll(self):
        while not self.stop.is_set():
            self.tick()
            if self.network.is_internet_connected != self.online:
                self.network.is_internet_connected = self.online
                if config.DISPLAY == 'matrix':
                    from modules import control_manager
                    control_manager.service.led_control(_internet=self.online)
            self.stop.wait(.15)

    def tick(self):
        if self.restart_requested.is_set():
            self._restart()
        now = monotonic()
        schedule = self.schedule
        for key, job in list(self.jobs.items()):
            if not job.done():
                continue
            del self.jobs[key]
            if key not in schedule:
                continue
            try:
                result = job.result()
            except (BitmsError, ValueError, KeyError, TypeError, IndexError) as error:
                logging.warning("%s: %s", key[0].__name__, type(error).__name__)
                # Keep the arrival API on its normal cadence even during quota errors.
                self.due[key] = now + (schedule[key] if key[0] is bus_station.arrivals else 10)
                # A failed refresh should not blank a still-current observation.
                if now - self.received.get(key, float('-inf')) >= schedule[key] * 2:
                    self.data.pop(key, None)
                if getattr(error, 'status', None) in (401, 403):
                    with self.revision_lock:
                        self.revision = None
                    self.screens = []
                    self.data.clear()
                    self.message = '단말기 인증을 확인하세요'
                    self.online = False
                elif key[0] is display_state:
                    self.message = 'BITMS 연결 재시도 중'
                    self.online = False
            else:
                self.due[key] = now + schedule[key]
                if key[0] is display_state:
                    revision, screens = result
                    if screens is not None:
                        self.screens = screens
                        self.message = '활성 화면이 없습니다'
                        with self.revision_lock:
                            self.revision = revision
                            if self.latest_revision > revision:
                                self.reload_requested.set()
                    else:
                        self.request_reload({'revision': revision})
                    self.online = True
                else:
                    self.data[key] = result
                    self.received[key] = now
                    if key[0] is everline.station:
                        name = result.get('name', {}).get('ko')
                        if name:
                            everline.STATION_CODE[key[1]] = name
        mode = 'start' if self.revision is None else 'check'
        interval = config.OPTIONS['preset_interval'] if self.signal_connected.is_set() else 2
        self.schedule = schedule = {(display_state, mode): interval, **dict(resources(self.screens))}
        check = (display_state, 'check')
        if check in self.due and not self.signal_connected.is_set():
            self.due[check] = min(self.due[check], now + interval)
        for key in self.due.keys() - schedule.keys():
            self.due.pop(key)
            self.received.pop(key, None)
            self.data.pop(key, None)
        for key in schedule:
            if key not in self.jobs and self.due.get(key, 0) <= now:
                self.jobs[key] = self.pool.submit(key[0], self.client, *key[1:])

    def close(self):
        self.stop.set()
        if self.worker.is_alive():
            self.worker.join()
        self.pool.shutdown(wait=False, cancel_futures=True)
