"""Audio playback and BITMS-supplied Korean arrival announcements."""
from dataclasses import dataclass
import io
import logging
import os
import queue
import subprocess
import tempfile
import threading
import time
import wave

from modules import info_manager


class Playback:
    """Expose the current WAV to screen viewers while the audio device plays it."""
    current = None

    def __init__(self, wav):
        self.wav = wav
        with wave.open(io.BytesIO(wav)) as source:
            self.duration = source.getnframes() / source.getframerate()

    def _started(self):
        self.started = time.monotonic()
        self.end = self.started + self.duration + 0.1
        Playback.current = self

    def play(self):
        # Block only the speech worker. Device completion sets the cooldown,
        # even when no bus frames are being drawn.
        try:
            if os.name == 'nt':
                import winsound
                self._started()
                winsound.PlaySound(self.wav, winsound.SND_MEMORY | winsound.SND_NODEFAULT)
            else:
                with tempfile.TemporaryFile() as audio:
                    audio.write(self.wav)
                    audio.seek(0)
                    with subprocess.Popen(['aplay', '-q'], stdin=audio) as self.process:
                        self._started()
                        if self.process.wait():
                            raise subprocess.CalledProcessError(self.process.returncode, 'aplay')
        finally:
            if Playback.current is self:
                Playback.current = None


def play_wav(wav):
    Playback(wav).play()


def arriving_routes(rows):
    names = []
    for bus in sorted(rows, key=lambda row: int(row['predictTime1'])):
        route = bus['busInfo']['result']['routeName']
        if bus['isArvl'] and route and route not in names:
            names.append(route)
    return names


@dataclass
class Announcement:
    routes: list
    ready_at: float
    offset: int = 0


class Announcer:
    FIRST_DELAY = 3
    INTERVAL = 30
    PREFETCH = 2

    def __init__(self):
        self.changed = threading.Condition()
        self.worker = None
        self.screen = None
        self.routes = []
        self.queue = {}  # FIFO, with at most one waiting announcement per screen.
        self.next_allowed = 0

    def leave(self):
        """Keep eligible requests across pages. Discard only an unfinished countdown."""
        with self.changed:
            item = self.queue.get(self.screen)
            if item and time.monotonic() < item.ready_at:
                del self.queue[self.screen]
                self.changed.notify()
            self.screen = None
            self.routes = []

    def reset(self):
        """Do not start queued announcements from a replaced playlist."""
        with self.changed:
            self.screen = None
            self.routes = []
            self.queue.clear()
            self.changed.notify()

    def tick(self, screen, routes):
        """A repeated frame does not restart the delay or add another request."""
        if self.screen == screen and self.routes == routes:
            return
        with self.changed:
            if self.screen != screen:
                self.leave()
                self.screen = screen
                self.first_due = time.monotonic() + self.FIRST_DELAY
            self.routes = list(routes)
            if not routes or os.getenv('BITP_TTS', '1') == '0':
                self.queue.pop(screen, None)
            else:
                previous = self.queue.get(screen)
                if not previous or previous.routes != self.routes:
                    due = previous.ready_at if previous else self.first_due
                    self.queue[screen] = Announcement(self.routes, due)
                if self.worker is None:
                    self.worker = threading.Thread(target=self._run, name='BITP-TTS', daemon=True)
                    self.worker.start()
            self.changed.notify()

    def _run(self):
        while True:
            with self.changed:
                if not self.queue:
                    self.worker = None
                    return
                screen, item = next(iter(self.queue.items()))
                due = max(item.ready_at, self.next_allowed)
                wait = due - self.PREFETCH - time.monotonic()
                if wait > 0:
                    self.changed.wait(wait)
                    continue
            self._announce(screen, item, due)

    def _announce(self, screen, item, due):
        # Fetch outside the lock, then recheck identity to reject stale replies.
        try:
            wav = info_manager.service.client.arrival_audio(
                item.routes[item.offset:item.offset + 4], screen_id=screen.id)
            with self.changed:
                while self.queue.get(screen) is item:
                    wait = due - time.monotonic()
                    if wait <= 0:
                        del self.queue[screen]
                        break
                    self.changed.wait(wait)
                else:
                    return
            play_wav(wav)
        except Exception as error:
            logging.warning("버스 도착 안내 음성 재생 실패: %s", error)
            with self.changed:
                if self.queue.get(screen) is item:
                    del self.queue[screen]
                if self.screen == screen and self.routes == item.routes and screen not in self.queue:
                    self.queue[screen] = Announcement(item.routes, time.monotonic() + self.FIRST_DELAY, item.offset)
            return

        self.next_allowed = time.monotonic() + self.INTERVAL
        with self.changed:
            if self.screen == screen and self.routes == item.routes and screen not in self.queue:
                offset = item.offset + 4 if item.offset + 4 < len(item.routes) else 0
                self.queue[screen] = Announcement(item.routes, self.next_allowed, offset)


announcer = Announcer()


class AudioManager:
    def __init__(self):
        
        self.audio_queue = queue.Queue()
        self.audio_volume = 1
        
        self.notification_queue = queue.Queue()
        self.notification_volume = 1
        self.notificating_audio_volume = 0.3
        self.is_notificating = False
        
        self.audio_thread = threading.Thread(target=self.run_audio)
        self.audio_thread.daemon = True
        self.audio_thread.start()
        
        self.notification_thread = threading.Thread(target=self.run_notification)
        self.notification_thread.daemon = True
        self.notification_thread.start()

    def add_audio_path(self, _path):
        self.audio_queue.put(_path)
        
    def add_notification(self, _path):
        self.notification_queue.put(_path)

    def run_audio(self):
        while True:
            self.play_audio(self.audio_queue.get(), is_notification=False)
    
    def run_notification(self):
        while True:
            current_path = self.notification_queue.get()
            self.is_notificating = True
            try:
                self.play_audio(current_path, is_notification=True)
            finally:
                self.is_notificating = False

    def play_audio(self, path, is_notification):
        if not os.path.exists(path):
            print(f"오류: 파일 {path} 이(가) 존재하지 않습니다.")
            return
        
        import pygame
        if not pygame.mixer.get_init():
            pygame.mixer.init()
        sound = pygame.mixer.Sound(path)

        if is_notification:
            notification_channel = pygame.mixer.Channel(1)
            notification_channel.set_volume(self.notification_volume)
            notification_channel.play(sound)
            
            while notification_channel.get_busy():
                notification_channel.set_volume(self.notification_volume)
                time.sleep(0.1)
        else:
            audio_channel = pygame.mixer.Channel(0)
            audio_channel.set_volume(self.audio_volume)
            audio_channel.play(sound)

            while audio_channel.get_busy():
                if self.is_notificating or Playback.current is not None:
                    audio_channel.set_volume(self.notificating_audio_volume)
                else:
                    audio_channel.set_volume(self.audio_volume)
                time.sleep(0.1)
                
service = AudioManager()
