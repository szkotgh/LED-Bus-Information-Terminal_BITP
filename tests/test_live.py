import io
import unittest
from unittest.mock import Mock, patch

from PIL import Image

from modules.live import FRAME_INTERVAL, PREVIEW, Preview, measure_server_ping


class PreviewTests(unittest.TestCase):
    @patch('modules.live.monotonic', side_effect=[10, 10.01234, 11])
    def test_terminal_ping_uses_display_round_trip(self, _clock):
        from socketio.exceptions import TimeoutError
        socket = Mock()
        socket.call.side_effect = [True, TimeoutError()]
        self.assertEqual(measure_server_ping(socket), 12.3)
        socket.call.assert_called_once_with('terminal_ping', namespace=PREVIEW, timeout=4)
        self.assertIs(measure_server_ping(socket), False)

    @patch('modules.live.monotonic')
    def test_only_changed_pixels_while_viewing(self, clock):
        clock.return_value = 0
        socket = Mock()
        stream = Preview()
        frame = Image.new('RGB', (224, 64), 'green')
        with patch.object(frame, 'tobytes', wraps=frame.tobytes) as pixels:
            stream.send(socket, frame)
            pixels.assert_not_called()
        socket.emit.assert_not_called()
        stream.request(True)
        stream.send(socket, frame)
        event, payload = socket.emit.call_args.args
        self.assertEqual(event, 'frame')
        self.assertEqual(socket.emit.call_args.kwargs['namespace'], PREVIEW)
        with Image.open(io.BytesIO(bytes.fromhex(payload['screen']))) as decoded:
            self.assertEqual(decoded.tobytes(), frame.tobytes())

        clock.return_value = 1
        stream.send(socket, frame)
        clock.return_value = 2
        stream.send(socket, frame.copy())
        stream.request(False)
        clock.return_value = 3
        stream.send(socket, Image.new('RGB', frame.size))
        socket.emit.assert_called_once()
        stream.request(True)
        stream.send(socket, frame)
        self.assertEqual(socket.emit.call_count, 2)

    @patch('modules.live.monotonic')
    def test_rate_limit_and_no_backlog(self, clock):
        stream = Preview()
        stream.request(True)
        socket = Mock()
        sent = []
        socket.emit.side_effect = lambda *args, **kwargs: sent.append(clock.return_value)
        for i in range(200):
            clock.return_value = i / 200
            stream.send(socket, Image.new('RGB', (4, 4), (i, 0, 0)))
        self.assertTrue(27 <= len(sent) <= 30)
        for a, b in zip(sent, sent[1:]):
            self.assertGreaterEqual(b - a, FRAME_INTERVAL)
        clock.return_value = 10
        stream.send(socket, Image.new('RGB', (4, 4), 'white'))
        stream.send(socket, Image.new('RGB', (4, 4), 'blue'))
        self.assertEqual(sent.count(10), 1)
