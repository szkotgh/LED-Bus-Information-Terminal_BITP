from concurrent.futures import Future
import os
import unittest
from unittest.mock import Mock, patch, call

os.environ['BITP_DISPLAY'] = 'headless'

from modules import config, info_manager, matrix_manager, utils
from modules.audio_manager import Announcer, arriving_routes
from modules.info_manager import playlist
from modules.info_manager.apis import bus_station, weather, everline
from modules.info_manager.apis.network import Client, BitmsError
from modules.matrix_manager.pages.everline_page import TrainPositions
from bit_app import BusInformationTerminal


class TerminalTests(unittest.TestCase):
    def setUp(self):
        matrix_manager.open_display()
        self.client = Client("http://127.0.0.1:5000", "test")
        self.client.is_internet_connected = True
        self.feed = info_manager.Feed(self.client)
        info_manager.service = self.feed
        self.addCleanup(self.feed.close)

    def test_boot_sequence(self):
        self.assertRegex(config.VERSION, r'^[0-9]+\.[0-9]+\.[0-9]+\Z')
        app = BusInformationTerminal()
        with patch.object(matrix_manager, 'matrix_pages') as pages, patch.object(app, 'show_main_content'):
            app.run()
        self.assertEqual(pages.method_calls, [
            call.test_page(0, 1), call.test_page(1, 3), call.test_page(2, 3),
            call.init_test_internet_connected_page(3), call.start_page(15)
        ])

    def test_boot_message_fits_the_led_panel_with_countdown(self):
        with patch.object(matrix_manager.matrix_pages, 'text_page') as render:
            matrix_manager.matrix_pages.start_page(15)
        lines = [entry.args[0][0] for entry in render.call_args_list]
        self.assertEqual(lines[0], '초기화 중. 잠시만 기다리세요 . . . (14s)')
        self.assertIn('초기화 중. 잠시만 기다리세요 . . . (4.9s)', lines)
        self.assertTrue(all(config.SCD4_FONT_12.getlength(line) <= 223 for line in lines))

    def test_virtual_panel(self):
        with patch('time.sleep'):
            matrix_manager.matrix_pages.test_page(2, 0)
        image = matrix_manager.matrix.frame
        self.assertEqual(image.size, (224, 64))
        self.assertEqual(image.getpixel((0, 1)), (255, 255, 255))
        self.assertEqual(image.getpixel((1, 1)), (0, 0, 0))

    def test_panel_skips_serial_buttons_and_relays_by_default(self):
        with patch('time.sleep'):
            from modules.control_manager import ControlPannel
        serial = Mock()
        for flag in (None, '0'):
            with patch.dict(os.environ), patch.object(config, 'DISPLAY', 'matrix'), \
                    patch.dict('sys.modules', serial=serial), patch('time.sleep'), \
                    patch.object(ControlPannel, 'button_auto_detect') as buttons, \
                    patch.object(matrix_manager.matrix_pages, 'text_page',
                                 wraps=matrix_manager.matrix_pages.text_page) as show:
                if flag is None:
                    os.environ.pop('BITP_CONTROL_PANEL', None)
                else:
                    os.environ['BITP_CONTROL_PANEL'] = flag
                panel = ControlPannel('/dev/ttyUSB0', 115200)
                show.assert_called_once_with(['제어판 연결 상태 확인 중', '건너뜀'], 0, 1,
                                             _text_color='gray', _status_prt=False)
                colors = {color for _, color in matrix_manager.matrix.frame.getcolors()}
                self.assertEqual(colors, {(0, 0, 0), (128, 128, 128)})
                self.assertEqual(panel.get_state(), {})
                self.assertEqual(panel.init_device(), {})
                panel.led_control(_internet=True)
                panel.audio_control(_on=True)
                buttons.assert_not_called()
                serial.Serial.assert_not_called()

    @patch('modules.info_manager.monotonic')
    def test_arrivals_poll_once_per_minute_per_station_even_after_error(self, clock):
        screen = info_manager.Screen('bus_station_arrival', ('123', '', ''), 5, 3)
        self.feed.screens = [screen, screen]
        key = (bus_station.arrivals, '123')
        self.feed.schedule = dict(info_manager.resources(self.feed.screens))
        self.feed.due = {k: 1000 for k in self.feed.schedule}
        self.feed.due[(info_manager.display_state, 'start')] = 1000
        with patch.object(self.feed.pool, 'submit', side_effect=lambda *args: Future()) as submit:
            for now in (0, 60):
                clock.return_value = now
                job = Future()
                self.feed.jobs[key] = job
                if now == 0:
                    job.set_result([])
                    self.feed.tick()
                else:
                    job.set_exception(BitmsError('quota', 502))
                    with self.assertLogs(level='WARNING'):
                        self.feed.tick()
                clock.return_value = now + 59.9
                self.feed.tick()
                submit.assert_not_called()
                clock.return_value = now + 60
                self.feed.tick()
                submit.assert_called_once_with(bus_station.arrivals, self.client, '123')
                submit.reset_mock()

    def test_publish_signal_and_poll_fallback(self):
        row = dict(id=42, order_id=1, is_active=1, preset_info={'command':'text'}, value1='기존')
        current = {'revision': 1, 'screens': [row]}
        def response(path, mode):
            self.assertEqual(path, 'terminal/screen_preset')
            return current if mode == 'start' else {'revision': current['revision']}

        def fetch():
            self.feed.tick()
            for job in list(self.feed.jobs.values()):
                job.result(timeout=2)
            self.feed.tick()

        with patch.object(self.client, 'get', side_effect=response):
            fetch()
            self.assertEqual(self.feed.screens[0].values[0], '기존')
            row['value1'] = '수정'
            self.feed.due.clear()
            fetch()
            self.assertFalse(self.feed.reload_requested.is_set())
            self.assertEqual(self.feed.screens[0].values[0], '기존')
            self.feed.request_reload({'revision': 1})
            self.assertFalse(self.feed.reload_requested.is_set())
            current['revision'] = 2
            self.feed.due.clear()
            fetch()
            self.assertTrue(self.feed.reload_requested.is_set())
            self.assertEqual(self.feed.screens[0].values[0], '기존')
            self.feed.data['old'] = 'stale'
            self.feed.restart_requested.set()
            fetch()
            self.assertNotIn('old', self.feed.data)
            self.assertEqual(self.feed.screens[0].values[0], '수정')
            self.assertFalse(self.feed.reload_requested.is_set())
            self.feed.request_reload({'revision': 3})
            self.assertTrue(self.feed.reload_requested.is_set())
            # A startup result queues a follow-up check. Finish it before restoring the HTTP client.
            for job in self.feed.jobs.values():
                job.result(timeout=2)

    def test_publish_interrupts_long_page(self):
        app = BusInformationTerminal()
        self.feed.screens = [info_manager.Screen('text', ('이전', '', ''), 300, 1, 1)]
        self.feed.revision = 1
        with patch.object(matrix_manager, 'refresh', side_effect=lambda *a, **kw: self.feed.request_reload({'revision':2})), \
                patch.object(matrix_manager.matrix_pages, 'start_page', side_effect=StopIteration) as prepare, \
                patch.object(matrix_manager.matrix_pages, 'text_page', wraps=matrix_manager.matrix_pages.text_page) as show, \
                patch('time.sleep') as sleep, patch('bit_app.announcer') as voice:
            with self.assertRaises(StopIteration):
                app.show_main_content()
        self.assertEqual(show.call_args_list, [
            call(['이전'], 150, 150, _color_codes=True),
            call(['화면 정보가 변경되었습니다.', '갱신을 시작합니다.'], 5, 0, _status_prt=False)
        ])
        voice.reset.assert_called_once()
        sleep.assert_any_call(5)
        self.assertTrue(self.feed.restart_requested.is_set())
        prepare.assert_called_once_with(15)
        self.assertIsNone(matrix_manager.screen_interrupt)

    def test_playlist(self):
        def row(i, command, active, value):
            return dict(id=i, order_id=i, is_active=active, preset_info={'command':command},
                        value1=value, value2='', value3='3', value4='5')
        result = playlist([row(3, 'text', True, r'첫째\n둘째'), row(1, 'bus_station_arrival', True, '228000319'),
                           row(2, 'text', False, '제외'), row(4, 'everline', True, 'invalid')])
        self.assertEqual([s.command for s in result], ['bus_station_arrival', 'text'])
        self.assertEqual((result[0].id, result[0].duration, result[0].repeats), (1, 5, 3))
        with patch.object(matrix_manager, 'matrix_pages') as pages:
            BusInformationTerminal().show_screen(result[1], {})
            pages.text_page.assert_called_with(['첫째', '둘째'], 2.5, 2.5, _color_codes=True)

    def test_text_color_codes(self):
        from modules.matrix_manager.pages.text_page import TEXT_COLORS, layout_line
        from PIL import ImageColor
        self.assertEqual(len(set(TEXT_COLORS)), 10)
        self.assertEqual([TEXT_COLORS[i] for i in (0, 1, 2, 4, 9)],
                         ['#ff0000', '#00ff00', '#0000ff', '#00ffff', '#ffffff'])
        width, runs = layout_line('기본c0;빨강c3;c4;청록c9;흰색')
        self.assertEqual(width, utils.get_text_volume('기본빨강청록흰색', config.SCD4_FONT_12))
        self.assertEqual([(s, c) for _, s, c in runs],
                         [('기본', 'white'), ('빨강', '#ff0000'), ('청록', '#00ffff'), ('흰색', '#ffffff')])
        self.assertEqual(layout_line('c10;co;c1')[1], [(0, 'c10;co;c1', 'white')])
        self.assertEqual(layout_line('c0;', 'orange', False)[1], [(0, 'c0;', 'orange')])
        self.assertEqual(layout_line('c0;c2;'), (0, []))
        message = ''.join(f'c{i};버' for i in range(10)) + r'\n흰색c1;초록' + '\n다시 흰색'
        screen = info_manager.Screen('text', (message, '', ''), 2, 1)
        with patch('time.sleep') as sleep:
            BusInformationTerminal().show_screen(screen, {})
        self.assertEqual(sleep.call_count, 2)
        frame = matrix_manager.matrix.frame
        def colors(box):
            return {color for _, color in frame.crop(box).getcolors()} - {(0, 0, 0)}
        # The Pi uses fractional glyph advances with RAQM. Windows may use whole pixels.
        advance = config.SCD4_FONT_12.getlength('버')
        for i, color in enumerate(TEXT_COLORS):
            left, right = 1 + round(i * advance), 1 + round((i + 1) * advance)
            self.assertEqual(colors((left, 0, right, 13)), {ImageColor.getrgb(color)})
        self.assertEqual(colors((0, 13, 224, 26)), {(255, 255, 255), (0, 255, 0)})
        self.assertEqual(colors((0, 26, 224, 39)), {(255, 255, 255)})

    def test_text_colors_scroll_and_page_break(self):
        frames = []
        def record(frame, **kwargs):
            frames.append(frame)
        message = 'c0;' + '버' * 10 + 'c4;' + '스' * 10 + '\n고정\n\n\nc2;파랑\n흰색'
        with patch('time.sleep'), patch.object(matrix_manager, 'refresh', side_effect=record):
            BusInformationTerminal().show_screen(info_manager.Screen('text', (message, '', ''), 2, 1), {})
        width = utils.get_text_volume('버' * 10 + '스' * 10, config.SCD4_FONT_12)
        self.assertEqual(len(frames), 1 + 224 + width + 1 + 1)
        for frame in (frames[0], frames[1 + 224 + 24]):
            colors = {color for _, color in frame.crop((0, 0, 224, 13)).getcolors()}
            self.assertEqual(colors, {(0, 0, 0), (255, 0, 0), (0, 255, 255)})
        self.assertEqual(frames[0].crop((0, 13, 224, 26)).tobytes(),
                         frames[100].crop((0, 13, 224, 26)).tobytes())
        self.assertEqual({color for _, color in frames[-1].getcolors()}, {(0, 0, 0), (255, 255, 255)})

    def test_v2_arrivals_and_air(self):
        station = bus_station.BusStationAPI({
            (bus_station.station, '1'): {'stationName':'고진역입구', 'mobileNo':' 29454'},
            (bus_station.arrivals, '1'): [
                {'predictTime1':'', 'flag':'PASS'},
                dict(routeName=7, routeTypeCd=13, predictTime1=2, locationNo1=1,
                     remainSeatCnt1=0, stationNm1='고진역')],
            (weather.air,): {'pm10': 20, 'pm2_5': 9},
            (weather.weather, '1'): {'tomorrow': {'min': -2, 'max': 7}},
        }, '1')
        self.assertEqual(station.station_data['result']['mobileNo'], '29454')
        self.assertEqual(len(station.arvl_bus_data['result']), 1)
        self.assertEqual(station.arvl_bus_data['result'][0]['remainSeatCnt1'], '0')
        self.assertEqual(station.station_weather_data['result'][0]['fcstValue'], '-2.0')
        with patch('time.sleep'):
            matrix_manager.matrix_pages.bus_station_page(station, 1)
        self.assertIsNotNone(matrix_manager.matrix.frame.crop((40, 52, 224, 64)).getbbox())

    @patch.dict(os.environ, BITP_TTS='0')
    def test_arrival_ticker_keeps_phase_across_repeats_and_other_screens(self):
        app = BusInformationTerminal()
        screen = info_manager.Screen('bus_station_arrival', ('1', '', '1'), 1, 3, 7)
        other = info_manager.Screen('bus_station_arrival', ('2', '', '1'), 1, 1, 8)
        rows = [dict(routeName=str(5000 + i), locationNo1=2, predictTime1=1) for i in range(12)]
        data = {(bus_station.station, station): {'stationName': '정류소', 'mobileNo': station}
                for station in ('1', '2')}
        data[bus_station.arrivals, '1'] = data[bus_station.arrivals, '2'] = rows

        def render(page):
            frames = []
            def capture(frame):
                frames.append(frame.crop((40, 52, 224, 64)).tobytes())
            with patch.object(matrix_manager, 'refresh', capture), patch('time.sleep'):
                app.show_screen(page, data)
            return frames

        uninterrupted = render(info_manager.Screen('bus_station_arrival', screen.values, 3, 1, 9))
        a = render(screen)
        b = render(screen)
        self.assertEqual(render(other), a)
        c = render(screen)
        self.assertNotEqual(a[0], b[0])
        self.assertEqual(a + b + c, uninterrupted)
        data[bus_station.arrivals, '1'] = rows[1:]
        self.assertEqual(render(screen), render(info_manager.Screen('bus_station_arrival', screen.values, 1, 1, 10)))

    def test_seat_labels(self):
        from modules.matrix_manager.pages.bus_station_page import seat_label
        for kind, count, label in [(13, 0, ''), ('13', '0', ''), (30, 0, ''), (13, -1, ''),
                                   (13, None, ''), (11, '', ''), (11, 0, '(0)'), ('11', '48', '(48)')]:
            with self.subTest(kind=kind, count=count):
                self.assertEqual(seat_label({'routeTypeCd': kind, 'remainSeatCnt1': count}), label)

    def test_seat_column_and_arriving_list(self):
        def render(stops):
            rows = [dict(routeTypeCd=kind, routeName=name, locationNo1=stops, predictTime1=i,
                         remainSeatCnt1=0) for i, (kind, name) in enumerate([(13, '66'), (13, '66-4'), (11, '5002A')], 1)]
            station = bus_station.BusStationAPI({
                (bus_station.station, '1'): {'stationName': '고진역입구', 'mobileNo': '29454'},
                (bus_station.arrivals, '1'): rows,
            }, '1')
            with patch('time.sleep'):
                matrix_manager.matrix_pages.bus_station_page(station, 1)
            return matrix_manager.matrix.frame

        frame = render(4)
        self.assertIsNone(frame.crop((63, 13, 93, 39)).getbbox())
        self.assertIsNotNone(frame.crop((63, 39, 93, 52)).getbbox())
        with patch.object(utils, 'get_text_volume', wraps=utils.get_text_volume) as measure:
            render(3)
            measure.assert_any_call('66, 66-4, 5002A(0)', config.SCD4_FONT_12)

    def test_train_progress(self):
        mapped = everline.as_display_train(dict(st_code='Y121', dest_code='Y110', time=40,
                                               time_arrival_remain=80, updown_code=1, status_code=3))
        self.assertEqual((mapped['StCode'], mapped['driveRate'], mapped['StatusCode']), ('Y121', 50, '3'))

    def test_trains_approach_both_edges_before_stopping(self):
        positions = TrainPositions('Y120', 'Y121', 'Y122')
        trains = [dict(train_no=n, st_code=origin, next_station_code=entry, dest_code=dest,
                       status_code=3, updown_code=n, time=70, time_arrival_remain=100)
                  for n, origin, entry, dest in [(2, 'Y119', 'Y120', 'Y124'), (1, 'Y123', 'Y122', 'Y110')]]
        self.feed.data[(everline.train,)] = {'train_list': trains}

        def frame(now):
            return positions.frame(self.feed.everline_api.get_train_info(), now)

        self.assertEqual(frame(0), [])
        for train in trains:
            train['time'] = 85
        self.assertEqual(frame(3), [(-13, '2'), (217, '1')])
        for train in trains:
            train['time'] = 120
        self.assertEqual(frame(6), [(0, '2'), (204, '1')])
        for train in trains:
            train.update(st_code=train['next_station_code'], status_code=2, time=0)
        self.assertEqual(frame(6.08), [(1, '2'), (203, '1')])
        self.assertEqual(frame(7), [(2, '2'), (202, '1')])
        self.assertEqual(frame(8), [(2, '2'), (202, '1')])

    def test_early_arrival_moves_from_outside_without_a_jump(self):
        positions = TrainPositions('Y120', 'Y121', 'Y122')
        train = everline.as_display_train(dict(train_no=42, st_code='Y119', next_station_code='Y120',
            dest_code='Y124', status_code=3, updown_code=2, time=50, time_arrival_remain=100))
        self.assertEqual(positions.frame([train], 0), [])
        train.update(StCode='Y120', StatusCode='2')
        xs = [positions.frame([train], i / 12)[0][0] for i in range(1, 23)]
        self.assertEqual(xs, list(range(1 - config.EVERLINE_TRAIN_ICON.width, 3)) + [2])
        self.assertEqual(positions.frame([], 2), [])
        train.update(StCode='Y119', StatusCode='3', driveRate=97, NextStationCode='Y118')
        self.assertEqual(positions.frame([train], 3), [])
        train.update(StatusCode='1', StCode='Y120')
        self.assertEqual(positions.frame([train], 4), [])

    def test_train_progress_between_polls_is_bounded(self):
        self.feed.data[(everline.train,)] = {'train_list': [
            dict(train_no=1, st_code='Y123', next_station_code='Y122', dest_code='Y110',
                 status_code=3, updown_code=1, time=80, time_arrival_remain=100)]}
        self.feed.received[(everline.train,)] = 10
        with patch.object(everline, 'monotonic', side_effect=[10, 11, 12, 30]):
            self.assertEqual([self.feed.everline_api.get_train_info()[0]['driveRate'] for _ in range(4)],
                             [80, 81, 82, 83])

    def test_late_first_observation_does_not_pop_in_or_replay_at_page_start(self):
        positions = TrainPositions('Y120', 'Y121', 'Y122')
        train = everline.as_display_train(dict(train_no=7, st_code='Y122', next_station_code='Y121',
            dest_code='Y110', status_code=2, updown_code=1, time=0, time_arrival_remain=77))
        self.assertEqual(positions.frame([train], 0), [(202, '1')])
        self.assertEqual(positions.frame([], 1), [])
        self.assertEqual(positions.frame([train], 1.08), [(223, '1')])
        self.assertEqual(positions.frame([train], 3), [(202, '1')])

    @patch('modules.info_manager.apis.network.requests.get')
    def test_only_bitms(self, get):
        get.return_value.status_code = 200
        get.return_value.json.return_value = {'code':200, 'data':[]}
        info_manager.presets(self.client)
        bus_station.arrivals(self.client, '1')
        weather.weather(self.client, '1')
        weather.air(self.client)
        everline.station(self.client, 'Y121')
        everline.train(self.client)
        for request in get.call_args_list:
            self.assertTrue(request.args[0].startswith(self.client.url + '/api/'))
            self.assertEqual(request.kwargs['headers']['Authorization'], 'Bearer test')
            self.assertFalse(request.kwargs['allow_redirects'])
        get.return_value.status_code = 401
        with self.assertRaises(BitmsError):
            info_manager.presets(self.client)

    def test_arriving_routes(self):
        buses = list(bus_station.display_rows([
            dict(routeName=7, locationNo1=3, predictTime1=2),
            dict(routeName='5002A', locationNo1=1, predictTime1=1),
            dict(routeName=9, locationNo1=6, predictTime1=8),
            dict(routeName=7, locationNo1=3, predictTime1=3),
        ]))
        self.assertEqual(arriving_routes(buses), ['5002A', '7'])

    def announcement_clock(self):
        # Run the actual queue worker synchronously, advancing simulated time
        # only when it waits for playback eligibility or device completion.
        announce = Announcer()
        self.now = 0
        self.starts = []

        def advance(seconds):
            self.assertGreater(seconds, 0)
            self.now += seconds

        def fetch(routes, screen_id):
            return (screen_id, routes)

        def play(wav):
            self.starts.append((self.now, wav))
            self.now += 8

        for change in (patch.dict(os.environ, BITP_TTS='1'),
                       patch('modules.audio_manager.threading.Thread.start'),
                       patch('modules.audio_manager.time.monotonic', lambda: self.now),
                       patch.object(announce.changed, 'wait', advance),
                       patch.object(self.client, 'arrival_audio', fetch),
                       patch('modules.audio_manager.play_wav', play)):
            change.start()
            self.addCleanup(change.stop)
        return announce

    def test_announcement_timing(self):
        announce = self.announcement_clock()
        first = info_manager.Screen('bus_station_arrival', ('1', '', '1'), 5, 1, 42)
        second = info_manager.Screen('bus_station_arrival', ('2', '', '1'), 5, 1, 75)
        third = info_manager.Screen('bus_station_arrival', ('3', '', '1'), 5, 1, 76)
        train = info_manager.Screen('everline', ('Y120', 'Y121', 'Y122'), 20, 1, 77)

        def play(wav):
            self.starts.append((self.now, wav))
            if len(self.starts) == 1:
                self.assertEqual(self.now, 3)
                self.now = 4
                announce.tick(second, ['7'])
                self.now = 8
                with patch('bit_app.announcer', announce), patch.object(matrix_manager, 'matrix_pages'):
                    BusInformationTerminal().show_screen(train, {})
                self.now = 11
            elif len(self.starts) == 2:
                self.now += 6

        def wait(seconds):
            if self.now == 11:
                self.now = 12
                announce.tick(third, ['9'])
                self.now = 16
                announce.leave()
                self.now = 19
                announce.tick(second, ['7', '8'])
                self.now = 24
                announce.leave()
            else:
                self.now += seconds

        with patch('modules.audio_manager.play_wav', play), patch.object(announce.changed, 'wait', wait):
            announce.tick(first, ['66'])
            announce._run()
        self.assertEqual(self.starts, [(3, (42, ['66'])), (41, (75, ['7', '8'])), (77, (76, ['9']))])
        self.assertIsNone(announce.worker)

    def test_repeated_bus_pages_and_non_bus_gap(self):
        announce = self.announcement_clock()
        app = BusInformationTerminal()
        screen = info_manager.Screen('bus_station_arrival', ('1', '', '3'), 2, 3, 42)
        text = info_manager.Screen('text', ('안내', '', ''), 2, 1, 43)
        data = {(bus_station.station, '1'): {'stationName': '고진역입구', 'mobileNo': '29454'},
                (bus_station.arrivals, '1'): [dict(routeName='66', locationNo1=1, predictTime1=1)]}

        def sleep(seconds):
            self.now += seconds

        with patch('bit_app.announcer', announce), patch('time.sleep', sleep):
            app.show_screen(screen, data)
            app.show_screen(text, {})
            self.assertFalse(announce.queue)
            self.assertAlmostEqual(self.now, 4)
            app.show_screen(screen, data)
            app.show_screen(screen, data)
            app.show_screen(text, {})
            self.assertAlmostEqual(self.now, 10)
        self.assertEqual(announce.queue[screen].ready_at, 7)
        announce._run()
        self.assertEqual(self.starts, [(10, (42, ['66']))])

    def test_repeating_announcements_continue_four_routes_at_a_time(self):
        announce = self.announcement_clock()
        screen = info_manager.Screen('bus_station_arrival', ('1', '', '1'), 100, 1, 42)

        def play(wav):
            self.starts.append((self.now, wav))
            self.now += 8
            if len(self.starts) >= 2:
                announce.tick(screen, [])

        with patch('modules.audio_manager.play_wav', play):
            announce.tick(screen, ['1', '2', '3', '4', '5'])
            announce._run()
        self.assertEqual(self.starts, [(3, (42, ['1', '2', '3', '4'])), (41, (42, ['5']))])

    def test_stale_speech_never_starts(self):
        announce = self.announcement_clock()
        screen = info_manager.Screen('bus_station_arrival', ('1', '', '1'), 10, 1, 9)

        def fetch(routes, screen_id):
            self.assertEqual(self.now, 1)
            announce.leave()
            return b'obsolete'

        with patch.object(self.client, 'arrival_audio', fetch):
            announce.tick(screen, ['66'])
            announce._run()
        self.assertFalse(self.starts)
        announce.tick(screen, ['7'])
        self.now = 5
        announce.leave()
        self.assertIn(screen, announce.queue)
        announce.reset()
        announce._run()
        self.assertFalse(self.starts)

    @patch('bit_app.announcer.tick')
    @patch('time.sleep')
    def test_arrival_preset_caption(self, sleep, announce):
        data = {(bus_station.station, '1'): {'stationName':'고진역입구','mobileNo':'29454'},
                (bus_station.arrivals, '1'): []}
        screen = info_manager.Screen('bus_station_arrival', ('1', ' 무수막 방면 ', '1'), 1, 1, 42)
        with patch('modules.utils.get_text_align_space', return_value=0) as align:
            BusInformationTerminal().show_screen(screen, data)
            self.assertEqual(align.call_args_list[0].args[1], '고진역입구 [29454] (무수막 방면)')
        announce.assert_called_once_with(screen, [])
        self.assertEqual(bus_station.BusStationAPI(data,'1',' ').init_station_data['stationDesc'], '')

    @patch('modules.info_manager.apis.network.requests.post')
    def test_announcement_audio(self, post):
        wav = b'RIFF' + bytes(4) + b'WAVE' + bytes(36)
        post.return_value.status_code = 200
        post.return_value.content = wav
        self.assertEqual(self.client.arrival_audio(['7'], screen_id=42), wav)
        post.assert_called_once_with(
            self.client.url + '/api/tts/arrival', headers={'Authorization': 'Bearer test'},
            json={'routes': ['7'], 'minutes': None, 'screenId': 42}, timeout=(3, 15), allow_redirects=False)
        post.return_value.content = b'not audio'
        with self.assertRaises(BitmsError):
            self.client.arrival_audio(['7'], None)
        post.return_value.status_code = 302
        with self.assertRaises(BitmsError):
            self.client.arrival_audio(['7'], None)
