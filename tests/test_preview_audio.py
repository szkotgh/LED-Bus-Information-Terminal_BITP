"""Live output tests use generated audio only, never the host's sound devices."""
import array
import asyncio
import base64
import importlib.util
import io
import os
import unittest
import wave
from types import SimpleNamespace
from unittest.mock import Mock, patch

from modules.live import AnnouncementPreview, AudioPreview, PREVIEW


class AudioWorkerTests(unittest.TestCase):
    @patch.dict(os.environ, BITP_LIVE_AUDIO='bitp')
    @patch('modules.live.monotonic', return_value=1.5)
    def test_relay_is_silent_until_playback_and_skips_old_sound(self, now):
        from modules.audio_manager import Playback

        buf = io.BytesIO()
        with wave.open(buf, 'wb') as wav:
            wav.setparams((1, 2, 24000, 0, 'NONE', 'NONE'))
            wav.writeframes(bytes(24000) + b'\x00\x04' * 12000)
        playing = SimpleNamespace(wav=buf.getvalue(), started=1, end=2)
        relay = AnnouncementPreview()
        self.assertTrue(relay.enabled)
        socket = Mock()
        with patch.object(Playback, 'current', None):
            relay.request(True)
            relay.send(socket)
            socket.emit.assert_not_called()
            Playback.current = playing
            relay.send(socket)
            relay.send(socket)
            socket.emit.assert_called_once_with('announcement_frame', {
                'rate': 24000, 'pcm': base64.b64encode(b'\x00\x04' * 2400).decode('ascii')}, namespace=PREVIEW)
            Playback.current = None
            relay.send(socket)
            socket.emit.assert_called_with('announcement_frame', None, namespace=PREVIEW)
            relay.request(False)
            Playback.current = playing
            now.return_value = 1.7
            relay.send(socket)
            self.assertEqual(socket.emit.call_count, 2)

    @patch.dict(os.environ, BITP_LIVE_AUDIO='0')
    def test_disabled_worker_never_starts(self):
        worker = AudioPreview(Mock())
        worker.request({'key': 'first'})
        self.assertFalse(worker.enabled)
        self.assertIsNone(worker.loop)
        worker.close()

    @patch('modules.live.importlib.util.find_spec', return_value=None)
    def test_missing_dependency_preserves_screen_only_mode(self, _find):
        self.assertFalse(AudioPreview(Mock()).enabled)


@unittest.skipUnless(importlib.util.find_spec('aiortc'), 'WebRTC dependencies are optional')
class AudioPreviewTests(unittest.IsolatedAsyncioTestCase):
    async def test_pi_reads_only_the_default_output_monitor_and_releases_it(self):
        from modules import preview_audio
        from unittest.mock import AsyncMock

        process = Mock(returncode=None)
        process.stdout.readexactly = AsyncMock(return_value=bytes(1920))
        process.communicate = AsyncMock()
        with (patch.dict(os.environ, BITP_LIVE_AUDIO='auto'),
              patch.object(preview_audio.os, 'name', 'posix'),
              patch('shutil.which', return_value='/usr/bin/parec'),
              patch('subprocess.check_output', return_value='alsa_output.hdmi\n') as sink,
              patch('asyncio.create_subprocess_exec', return_value=process) as spawn):
            frames = preview_audio.output_source()()
            frame = await anext(frames)
            self.assertEqual(frame.samples, 960)
            self.assertIn('--device=alsa_output.hdmi.monitor', spawn.call_args.args)
            await frames.aclose()
            process.terminate.assert_called_once()
            process.communicate.assert_awaited_once()
            sink.side_effect = OSError
            self.assertIs(preview_audio.output_source(), preview_audio.announcements)

    async def test_bitp_fallback_follows_current_position_and_stop(self):
        from modules.audio_manager import Playback
        from modules.preview_audio import announcements

        data = io.BytesIO()
        with wave.open(data, 'wb') as wav:
            wav.setparams((1, 2, 24000, 0, 'NONE', 'NONE'))
            wav.writeframes(bytes(24000) + b'\x00\x04' * 12000)
        playing = SimpleNamespace(wav=data.getvalue(), started=1, end=2)
        frames = announcements()
        with patch.object(Playback, 'current', playing), patch('modules.preview_audio.monotonic', return_value=1.5):
            frame = await anext(frames)
            self.assertEqual(frame.sample_rate, 24000)
            self.assertEqual(bytes(frame.planes[0]), b'\x00\x04' * 480)
            Playback.current = None
            frame = await anext(frames)
            self.assertFalse(any(bytes(frame.planes[0])))
        await frames.aclose()

    async def test_two_webrtc_listeners_share_capture_until_last_mute(self):
        from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription
        from modules.preview_audio import AudioHub, pcm

        capture = []

        async def generated_audio():
            capture.append('start')
            try:
                while True:
                    yield pcm((b'\x00\x04' * 24 + b'\x00\xfc' * 24) * 20)
                    await asyncio.sleep(.02)
            finally:
                capture.append('stop')

        inbox, out = asyncio.Queue(), asyncio.Queue()
        hub = AudioHub(out.put_nowait)
        peers = []

        async def listen(key):
            pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
            peers.append(pc)
            pc.addTransceiver('audio', direction='recvonly')
            await pc.setLocalDescription(await pc.createOffer())
            await inbox.put({'key': key, 'sdp': pc.localDescription.sdp, 'ice': []})
            answer = await asyncio.wait_for(out.get(), 5)
            self.assertEqual(answer['key'], key)
            self.assertIn('a=sendonly', answer['sdp'])
            self.assertIn('opus/48000', answer['sdp'])
            await pc.setRemoteDescription(RTCSessionDescription(sdp=answer['sdp'], type='answer'))
            return pc.getReceivers()[0].track

        async def audible(track):
            frame = await asyncio.wait_for(track.recv(), 5)
            self.assertEqual(frame.sample_rate, 48000)
            samples = array.array('h', bytes(frame.planes[0])[:frame.samples * 4])
            self.assertGreater(max(samples), 100)

        with patch('modules.preview_audio.output_source', return_value=generated_audio) as source:
            worker = asyncio.create_task(hub.serve(inbox))
            try:
                first = await listen('first')
                await audible(first)
                second = await listen('second')
                await audible(second)
                source.assert_called_once()
                self.assertEqual(capture, ['start'])
                await inbox.put('first')
                await asyncio.wait_for(inbox.join(), 5)
                self.assertEqual(len(hub.listeners), 1)
                await audible(second)
                self.assertEqual(capture, ['start'])
                await inbox.put('second')
                await asyncio.wait_for(inbox.join(), 5)
                self.assertIsNone(hub.pump)
                self.assertFalse(hub.sessions)
                self.assertEqual(capture, ['start', 'stop'])
            finally:
                await inbox.put(None)
                await asyncio.wait_for(worker, 5)
                for pc in peers:
                    await pc.close()
