"""On-demand output monitoring. One mono Opus encoder per BITP, no microphone."""
import asyncio
from contextlib import aclosing
from fractions import Fraction
import importlib.util
import io
import logging
import os
import shutil
import subprocess
from time import monotonic
import wave

from aiortc import (MediaStreamTrack, RTCConfiguration, RTCIceServer, RTCPeerConnection,
                    RTCRtpSender, RTCSessionDescription)
from av import AudioFrame, AudioResampler, CodecContext

RATE = 48000
SAMPLES = 960  # 20 ms
TIME_BASE = Fraction(1, RATE)


def pcm(data, rate=RATE, channels=1):
    frame = AudioFrame(format='s16', layout='mono' if channels == 1 else 'stereo',
                       samples=len(data) // (2 * channels))
    frame.planes[0].update(data)
    frame.sample_rate = rate
    return frame


async def monitor(sink):
    # Use the output's named monitor through PipeWire-Pulse or PulseAudio.
    process = await asyncio.create_subprocess_exec(
        'parec', '--device=' + sink + '.monitor', '--raw', '--format=s16le', '--rate=48000',
        '--channels=1', '--latency-msec=40', stdout=asyncio.subprocess.PIPE, limit=4 * SAMPLES)
    try:
        while True:
            yield pcm(await process.stdout.readexactly(SAMPLES * 2))
    finally:
        if process.returncode is None:
            try:
                process.terminate()
            except ProcessLookupError:
                pass
        await process.communicate()


def latest(queue, item):
    if queue.full():
        queue.get_nowait()
    queue.put_nowait(item)


async def wasapi():
    import pyaudiowpatch as pa

    loop = asyncio.get_running_loop()
    queue = asyncio.Queue(maxsize=2)

    def capture(data, count, timing, flags):
        loop.call_soon_threadsafe(latest, queue, data)
        return None, pa.paContinue

    with pa.PyAudio() as system:
        device = system.get_default_wasapi_loopback()
        if not device.get('isLoopbackDevice'):
            raise OSError('WASAPI output loopback unavailable')
        rate = int(device['defaultSampleRate'])
        channels = min(2, device['maxInputChannels'])
        with system.open(input=True, input_device_index=device['index'], format=pa.paInt16,
                         rate=rate, channels=channels, frames_per_buffer=rate // 50, stream_callback=capture):
            while True:
                yield pcm(await queue.get(), rate, channels)


async def announcements():
    # ALSA-only system services often have no per-user sound server. Read the
    # exact BITP WAV at its live position, never start another local playback.
    from modules.audio_manager import Playback

    current = source = None
    next_frame = monotonic()
    try:
        while True:
            await asyncio.sleep(max(0, next_frame - monotonic()))
            now = monotonic()
            next_frame = max(next_frame + .02, now)
            playing = Playback.current
            if playing is not current:
                if source:
                    source.close()
                current = playing
                source = wave.open(io.BytesIO(playing.wav)) if playing else None
            if (source and source.getsampwidth() == 2 and source.getnchannels() == 1
                    and now < playing.end and (not hasattr(playing, 'process') or playing.process.poll() is None)):
                rate = source.getframerate()
                position = min(int((now - playing.started) * rate), source.getnframes())
                source.setpos(max(0, position))
                yield pcm(source.readframes(rate // 50).ljust(2 * (rate // 50), b'\0'), rate)
            else:
                yield pcm(bytes(2 * SAMPLES))
    finally:
        if source:
            source.close()


def output_source():
    if os.getenv('BITP_LIVE_AUDIO') == 'bitp':
        return announcements
    if os.name == 'nt':
        return wasapi if importlib.util.find_spec('pyaudiowpatch') else announcements
    if shutil.which('parec') and shutil.which('pactl'):
        try:
            sink = subprocess.check_output(['pactl', 'get-default-sink'], text=True, timeout=2,
                                           stderr=subprocess.DEVNULL).strip()
            if sink:
                return lambda: monitor(sink)
        except (OSError, subprocess.SubprocessError):
            pass
    return announcements


async def encode(frames):
    codec = CodecContext.create('libopus', 'w')
    codec.sample_rate = RATE
    codec.layout = 'mono'
    codec.format = 's16'
    codec.bit_rate = 24000
    codec.time_base = TIME_BASE
    codec.options = {'application': 'voip', 'compression_level': '3'}
    previous = None
    pts = 0
    async for frame in frames:
        fmt = frame.sample_rate, frame.layout.name
        if previous != fmt:
            resampler = AudioResampler(format='s16', layout='mono', rate=RATE, frame_size=SAMPLES)
            previous = fmt
        for block in resampler.resample(frame):
            block.pts, block.time_base = pts, TIME_BASE
            pts += block.samples
            for packet in codec.encode(block):
                packet.pts = pts - SAMPLES
                yield packet


class Listener(MediaStreamTrack):
    kind = 'audio'

    def __init__(self, hub):
        super().__init__()
        self.hub = hub
        self.packets = asyncio.Queue(maxsize=1)
        self.ended = asyncio.Event()

    async def recv(self):
        # aiortc asks for packets only once the secure transport is ready.
        if self not in self.hub.listeners:
            self.hub.listeners.add(self)
            if self.hub.pump is None:
                self.hub.pump = asyncio.create_task(self.hub.broadcast())
        return await self.packets.get()


class AudioHub:
    def __init__(self, send):
        self.send = send
        self.sessions = {}
        self.listeners = set()
        self.pump = None

    async def broadcast(self):
        try:
            source = await asyncio.to_thread(output_source)
            async with aclosing(source()) as frames:
                async for packet in encode(frames):
                    for listener in self.listeners:
                        latest(listener.packets, packet)
        except Exception:
            logging.exception('단말기 출력 오디오 수신 실패')
            for listener in self.listeners:
                listener.ended.set()

    async def session(self, offer):
        key = offer['key']
        listener = Listener(self)
        connected = asyncio.Event()
        pc = None
        try:
            config = RTCConfiguration(iceServers=[RTCIceServer(**item) for item in offer['ice']])
            pc = RTCPeerConnection(config)

            @pc.on('connectionstatechange')
            def state():
                if pc.connectionState == 'connected':
                    connected.set()
                if pc.connectionState in ('failed', 'closed'):
                    listener.ended.set()
                    connected.set()

            transceiver = pc.addTransceiver(listener, direction='sendonly')
            codecs = RTCRtpSender.getCapabilities('audio').codecs
            transceiver.setCodecPreferences([c for c in codecs if c.mimeType.lower() == 'audio/opus'])
            await pc.setRemoteDescription(RTCSessionDescription(sdp=offer['sdp'], type='offer'))
            if len(pc.getTransceivers()) != 1 or pc.sctp is not None:
                raise ValueError('Expected one audio receiver')
            await pc.setLocalDescription(await pc.createAnswer())
            self.send({'key': key, 'sdp': pc.localDescription.sdp})
            await asyncio.wait_for(connected.wait(), timeout=20)
            await listener.ended.wait()
        except Exception as exc:
            logging.warning('BITMS 오디오 열람 실패: %s', type(exc).__name__)
        finally:
            try:
                if pc:
                    await asyncio.shield(pc.close())
            finally:
                listener.stop()
                self.listeners.discard(listener)
                if not self.listeners and self.pump:
                    task, self.pump = self.pump, None
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                if self.sessions.pop(key, None):
                    self.send({'key': key, 'error': 'closed'})

    async def serve(self, inbox):
        try:
            while True:
                message = await inbox.get()
                try:
                    if message is None:
                        break
                    if isinstance(message, str):
                        task = self.sessions.pop(message, None)
                        if task:
                            task.cancel()
                            await asyncio.gather(task, return_exceptions=True)
                    elif message['key'] not in self.sessions:
                        self.sessions[message['key']] = asyncio.create_task(self.session(message))
                finally:
                    inbox.task_done()
        finally:
            tasks = list(self.sessions.values())
            self.sessions.clear()
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
