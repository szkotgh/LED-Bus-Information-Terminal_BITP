import logging

import modules.matrix_manager as matrix_manager
import modules.info_manager as info_manager
from modules import config
from modules.audio_manager import announcer, arriving_routes
from modules.info_manager.apis.bus_station import BusStationAPI
from modules.matrix_manager.pages.bus_station_page import ArrivalTicker


class BusInformationTerminal:
    def __init__(self):
        self.arrival_tickers = {}

    def run(self):
        # show test page
        matrix_manager.matrix_pages.test_page(0, 1)
        matrix_manager.matrix_pages.test_page(1, 3)
        matrix_manager.matrix_pages.test_page(2, 3)
        self.init_internet_test_page()

        # show start page
        matrix_manager.matrix_pages.start_page(15)

        # show main content
        try:
            self.show_main_content()
        finally:
            announcer.leave()

    def init_internet_test_page(self):
        # if internet not connected
        while True:
            if info_manager.service.network.is_internet_connected:
                matrix_manager.matrix_pages.init_test_internet_connected_page(3)
                break
            else:
                matrix_manager.matrix_pages.init_test_internet_connected_page(1)

    def show_main_content(self):
        feed = info_manager.service
        while True:
            matrix_manager.screen_interrupt = feed.reload_requested
            try:
                while not feed.reload_requested.is_set():
                    self.play_cycle(feed)
            except matrix_manager.ScreenReload:
                pass
            finally:
                matrix_manager.screen_interrupt = None
            announcer.leave()
            self.arrival_tickers.clear()
            matrix_manager.matrix_pages.text_page(
                ["화면 정보가 변경되었습니다.", "갱신을 시작합니다."], 5, 0, _status_prt=False)
            feed.restart_requested.set()
            matrix_manager.matrix_pages.start_page(15)

    def play_cycle(self, feed):
        screens = feed.screens
        if not screens:
            announcer.leave()
            matrix_manager.matrix_pages.text_page(feed.message, 2, 0, _status_prt=False)
        for screen in screens:
            for _ in range(screen.repeats):
                if feed.reload_requested.is_set() or feed.screens != screens:
                    return
                try:
                    self.show_screen(screen, feed.data)
                except (KeyError, IndexError, TypeError, ValueError):
                    announcer.leave()
                    logging.exception("BITMS 화면 데이터 오류 %s", screen.command)
                    matrix_manager.matrix_pages.text_page("화면 정보를 확인하세요.", 2, 0)

    def show_screen(self, screen, data):
        pages = matrix_manager.matrix_pages
        first, second, third = screen.values
        if screen.command != 'bus_station_arrival' or screen != announcer.screen:
            announcer.leave()
        if screen.command == 'bus_station_arrival':
            station = BusStationAPI(data, first, second)
            if not station.arvl_bus_data['apiSuccess']:
                announcer.leave()
                pages.text_page("버스 도착정보를 확인 중입니다.", screen.duration, 0)
            elif not station.station_data['apiSuccess']:
                announcer.leave()
                pages.bus_station_page(station, screen.duration)
            else:
                routes = arriving_routes(station.arvl_bus_data['result'])
                ticker = self.arrival_tickers.setdefault(screen, ArrivalTicker())
                pages.bus_station_page(station, screen.duration, on_frame=lambda: announcer.tick(screen, routes),
                                       ticker=ticker)
        elif screen.command == 'bus_station_weather':
            pages.bus_station_etc_page(BusStationAPI(data, first), screen.duration)
        elif screen.command == 'everline':
            config.OPTIONS['everline'] = dict(backStation=first, baseStation=second, nextStation=third)
            pages.everline_page(screen.duration)
        elif screen.command == 'text':
            lines = first.replace('\\n', '\n').splitlines()
            pages.text_page(lines, screen.duration / 2, screen.duration / 2, _color_codes=True)


service = BusInformationTerminal()
