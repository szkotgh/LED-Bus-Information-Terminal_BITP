"""Audio playback and BITMS-supplied Korean arrival announcements."""
from concurrent.futures import ThreadPoolExecutor
import logging
import os
import queue
import subprocess
import threading
import time

from modules import info_manager


def play_wav(wav):
    if os.name == 'nt':
        import winsound
        winsound.PlaySound(wav, winsound.SND_MEMORY | winsound.SND_NODEFAULT)
    else:
        subprocess.run(['aplay', '-q'], input=wav, timeout=40, check=True)


class Announcer:
    def __init__(self):
        self.nearby = {}
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='BITP-TTS')
        self.lock = threading.Lock()

    def announce(self, station_id, arrivals, screen_id=None):
        if os.getenv('BITP_TTS', '1') == '0':
            return
        previous = self.nearby.get(station_id, set())
        current = set()
        names = []
        for bus in sorted(arrivals, key=lambda row: int(row['predictTime1'])):
            route = bus['busInfo']['result']['routeName']
            if not bus['isArvl'] or not route:
                continue
            key = (route, bus['vehicle'])
            current.add(key)
            if key not in previous and route not in names:
                names.append(route)
        self.nearby[station_id] = current
        # BITMS accepts four routes per request. Keep new arrivals queued during playback.
        for start in range(0, len(names), 4):
            self.tts_play(names[start:start + 4], screen_id)

    def tts_play(self, routes, screen_id):
        return self.worker.submit(self._play, routes, screen_id)

    def _play(self, routes, screen_id):
        try:
            wav = info_manager.service.client.arrival_audio(routes, screen_id=screen_id)
            with self.lock:
                play_wav(wav)
        except Exception as error:
            logging.warning("버스 도착 안내 음성 재생 실패: %s", error)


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
                if self.is_notificating or announcer.lock.locked():
                    audio_channel.set_volume(self.notificating_audio_volume)
                else:
                    audio_channel.set_volume(self.audio_volume)
                time.sleep(0.1)
                
service = AudioManager()
