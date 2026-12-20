import os
import unittest
from unittest.mock import patch, call

os.environ['BITP_DISPLAY'] = 'headless'

from modules import config, info_manager, matrix_manager, utils
from modules.info_manager import playlist
from modules.info_manager.apis import bus_station, weather, everline
from modules.info_manager.apis.network import Client, BitmsError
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

    def test_virtual_panel(self):
        with patch('time.sleep'):
            matrix_manager.matrix_pages.test_page(2, 0)
        image = matrix_manager.matrix.frame
        self.assertEqual(image.size, (224, 64))
        self.assertEqual(image.getpixel((0, 1)), (255, 255, 255))
        self.assertEqual(image.getpixel((1, 1)), (0, 0, 0))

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
            pages.text_page.assert_called_with(['첫째', '둘째'], 2.5, 2.5)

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

    @patch.dict(os.environ, BITP_TTS='1')
    def test_announcements(self):
        from modules.audio_manager import Announcer
        announce = Announcer()
        buses = list(bus_station.display_rows([
            dict(routeName=7, locationNo1=3, predictTime1=2, vehId1='one'),
            dict(routeName='5002A', locationNo1=1, predictTime1=1, vehId1='two'),
            dict(routeName=9, locationNo1=6, predictTime1=8),
        ]))
        with patch.object(announce, 'tts_play') as speak:
            announce.announce('1', buses[2:], 42)
            speak.assert_not_called()
            announce.announce('1', buses, 42)
            announce.announce('1', buses, 42)
            announce.announce('1', buses[:1], 42)
            speak.assert_called_once_with(['5002A', '7'], 42)
            buses[0]['vehicle'] = 'new'
            announce.announce('1', buses[:1], 42)
            speak.assert_called_with(['7'], 42)
            announce.announce('1', buses, 42)
            speak.assert_called_with(['5002A'], 42)
            announce.announce('1', [], 42)
            announce.announce('1', buses, 42)
            announce.announce('2', buses, 75)
            self.assertEqual(speak.call_args_list[-2:], [call(['5002A', '7'], 42), call(['5002A', '7'], 75)])

    @patch('bit_app.announcer.announce')
    @patch('time.sleep')
    def test_arrival_preset_caption(self, sleep, announce):
        data = {(bus_station.station, '1'): {'stationName':'고진역입구','mobileNo':'29454'},
                (bus_station.arrivals, '1'): []}
        screen = info_manager.Screen('bus_station_arrival', ('1', ' 무수막 방면 ', '1'), 1, 1, 42)
        with patch('modules.utils.get_text_align_space', return_value=0) as align:
            BusInformationTerminal().show_screen(screen, data)
            self.assertEqual(align.call_args_list[0].args[1], '고진역입구 [29454] (무수막 방면)')
        announce.assert_called_once_with('1', [], 42)
        self.assertEqual(bus_station.BusStationAPI(data,'1',' ').init_station_data['stationDesc'], '')

    @patch('modules.info_manager.apis.network.requests.post')
    @patch('modules.audio_manager.play_wav')
    def test_announcement_audio(self, play, post):
        from modules.audio_manager import Announcer
        wav = b'RIFF' + bytes(4) + b'WAVE' + bytes(36)
        post.return_value.status_code = 200
        post.return_value.content = wav
        announcer = Announcer()
        self.addCleanup(announcer.worker.shutdown)
        announcer.tts_play(['7'], 42).result(timeout=2)
        play.assert_called_once_with(wav)
        post.assert_called_once_with(
            self.client.url + '/api/tts/arrival', headers={'Authorization': 'Bearer test'},
            json={'routes': ['7'], 'minutes': None, 'screenId': 42}, timeout=(3, 15), allow_redirects=False)
        post.return_value.content = b'not audio'
        with self.assertRaises(BitmsError):
            self.client.arrival_audio(['7'], None)
        post.return_value.status_code = 302
        with self.assertRaises(BitmsError):
            self.client.arrival_audio(['7'], None)
