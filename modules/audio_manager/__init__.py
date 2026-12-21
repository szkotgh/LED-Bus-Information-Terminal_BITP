"""Audio playback and BITMS-supplied Korean arrival announcements."""
from concurrent.futures import ThreadPoolExecutor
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
    """Keep the WAV alive for asynchronous playback and stop it on screen changes."""
    current = None

    def __init__(self, wav):
        with wave.open(io.BytesIO(wav)) as source:
            duration = source.getnframes() / source.getframerate()
        if os.name == 'nt':
            import ctypes
            import winsound
            self.buffer = ctypes.create_string_buffer(wav)
            self.play_sound = ctypes.windll.winmm.PlaySoundW
            flags = winsound.SND_MEMORY | winsound.SND_ASYNC | winsound.SND_NODEFAULT
            if not self.play_sound(self.buffer, None, flags):
                raise OSError('Windows 오디오 재생 실패')
        else:
            with tempfile.TemporaryFile() as audio:
                audio.write(wav)
                audio.seek(0)
                self.process = subprocess.Popen(['aplay', '-q'], stdin=audio)
        self.started = time.monotonic()
        self.end = self.started + duration + 0.1
        self.wav = wav
        Playback.current = self

    def stop(self):
        if Playback.current is self:
            Playback.current = None
        if os.name == 'nt':
            self.play_sound(None, None, 0)
        elif self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=0.2)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()


def play_wav(wav):
    """Manual one-off speaker test."""
    playback = Playback(wav)
    try:
        time.sleep(max(0, playback.end - time.monotonic()))
    finally:
        playback.stop()


def arriving_routes(rows):
    names = []
    for bus in sorted(rows, key=lambda row: int(row['predictTime1'])):
        route = bus['busInfo']['result']['routeName']
        if bus['isArvl'] and route and route not in names:
            names.append(route)
    return names


class Announcer:
    FIRST_DELAY = 5
    INTERVAL = 30

    def __init__(self):
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='BITP-TTS')
        self.screen = None
        self.last_start = float('-inf')
        self.pending = None
        self.playing = None
        self.routes = []

    def discard_request(self):
        if self.pending is not None:
            self.pending.cancel()
            self.pending = None

    def leave(self):
        self.screen = None
        self.discard_request()
        if self.playing is not None:
            self.playing.stop()
            self.playing = None

    def tick(self, screen, routes):
        """Called after an actual bus frame. Only the display thread may start audio."""
        now = time.monotonic()
        if self.screen != screen:
            self.leave()
            self.screen = screen
            self.due = max(now + self.FIRST_DELAY, self.last_start + self.INTERVAL)
            self.offset = 0
        if self.routes != routes:
            self.discard_request()
            self.routes = routes
            self.offset = 0
        if self.playing is not None and (now >= self.playing.end or not routes):
            self.playing.stop()
            self.playing = None
        if not routes or self.playing is not None or os.getenv('BITP_TTS', '1') == '0':
            return
        if self.pending is None and now >= self.due - 2:
            # Fetch off-thread just before the deadline. A late response cannot play on another screen.
            self.pending = self.worker.submit(info_manager.service.client.arrival_audio,
                                              routes[self.offset:self.offset + 4], screen_id=screen.id)
        if now < self.due or self.pending is None or not self.pending.done():
            return
        pending, self.pending = self.pending, None
        try:
            self.playing = Playback(pending.result())
        except Exception as error:
            logging.warning("버스 도착 안내 음성 재생 실패: %s", error)
            self.due = now + self.FIRST_DELAY
            return
        self.last_start = time.monotonic()
        self.due = self.last_start + self.INTERVAL
        self.offset = self.offset + 4 if self.offset + 4 < len(routes) else 0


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
                if self.is_notificating or announcer.playing is not None:
                    audio_channel.set_volume(self.notificating_audio_volume)
                else:
                    audio_channel.set_volume(self.audio_volume)
                time.sleep(0.1)
                
service = AudioManager()
