from datetime import datetime
import time
from PIL import Image, ImageDraw
import modules.matrix_manager as matrix_manager
import modules.utils as utils
import modules.config as config
from modules.info_manager.apis.bus_station import BusStationAPI
from datetime import timedelta


def seat_label(bus):
    seats = str(bus.get('remainSeatCnt1', '')).strip()
    # 일반형 시내버스와 마을버스는 좌석 미제공 시 0을 반환한다.
    if not seats.isdecimal() or (seats == '0' and str(bus.get('routeTypeCd')) in ('13', '30')):
        return ''
    return f'({seats})'


def show_station_page(_show_station_struct: BusStationAPI, _show_page_time_sec: int, on_frame=None):
    bus_type_color = {
        None: "white",
        "11": "red",
        "13": "lime",
        "14": "red",
        "30": "yellow",
        "43": "darkviolet",
        "51": "sienna"
    }
    
    init_station_data = _show_station_struct.init_station_data
    station_data = _show_station_struct.station_data
    arvl_bus_data = _show_station_struct.arvl_bus_data
    
    # 필수 정보가 누락되었을 경우
    station_title = None
    if not station_data['errorOcrd'] and station_data['apiSuccess']:
        station_title = f"{station_data['result']['stationName']} [{station_data['result']['mobileNo']}] {init_station_data['stationDesc']}"
    else:
        matrix_manager.matrix_pages.text_page(
            [
                "실시간 정류소 페이지 오류",
                "필수 정보가 누락되어 화면을 표시할 수 없습니다.",
                f"[{station_data['resCode']}] {station_data['resMsg']}",
                "",
                "정보가 준비되면 화면을 표시하겠습니다."
            ],
            1, 1, _text_color="orange"
        )
        return 1
    
    # 버스 정보 갱신 시간 확인
    if utils.text_to_datetime(arvl_bus_data['queryTime']) < (datetime.now() - timedelta(minutes=3)):
        ## 갱신 시간이 3분 이상일 경우 경고 출력
        time_diff = int(float((datetime.now() - utils.text_to_datetime(arvl_bus_data['queryTime'])).total_seconds()))
        matrix_manager.matrix_pages.text_page(
            [
                "실시간 정류소 페이지 오류",
                f"화면에 표시되는 {station_data['result']['stationName']}[{station_data['result']['mobileNo']}]역의 마지막 정보 갱신이 오래되었습니다.",
                f"마지막 정보 갱신: {time_diff}초 전",
                "",
                "앱을 통해 버스 정보를 확인하십시오 . . ."
            ],
            1, 1, _text_color="orange"
        )
    if utils.text_to_datetime(arvl_bus_data['queryTime']) < (datetime.now() - timedelta(seconds=config.OPTIONS['bus']['refreshCycleErrorTime'])):
        ## option.json 설정값에 따른 갱신 시간 초과 시 재시작
        notice_repeat = 3
        for i in range(notice_repeat):
            time_diff = int(float((datetime.now() - utils.text_to_datetime(arvl_bus_data['queryTime'])).total_seconds()))
            matrix_manager.matrix_pages.text_page(
                [
                    "실시간 정류소 페이지 오류",
                    f"화면에 표시되는 {station_data['result']['stationName']}[{station_data['result']['mobileNo']}]역의 마지막 정보 갱신이 너무 오래되었습니다.",
                    f"마지막 정보 갱신: {time_diff}초 전",
                    "",
                    "앱을 통해 버스 정보를 확인하십시오 . . .",
                    f"프로그램을 재시작합니다. ({notice_repeat}/{i+1})"
                ]
            , _text_color="red")
        matrix_manager.matrix_pages.exit_page(['오류 발생', '버스 데이터 갱신이 오래되었습니다.', '', '', 'BIT를 더 이상 실행할 수 없습니다 . . . 프로그램을 재시작합니다.'], 1, 1, 2, _text_color='orange', _status_prt=False, _exit_code=1)
    
    # 곧 도착 버스 정보 준비
    arvl_bus_infos = []
    if arvl_bus_data.get('apiSuccess'):
        for arvl_bus in arvl_bus_data['result']:
            bus_info = arvl_bus
            arvl_bus_info = arvl_bus.get('busInfo', {})
            if arvl_bus_info.get('apiSuccess'):
                bus_info.update(arvl_bus_info.get('result'))
            else:
                continue
            
            arvl_bus_route_info = arvl_bus.get('busRouteInfo', {})
            if arvl_bus_route_info.get('apiSuccess'):
                bus_info.update({"route_list": arvl_bus_route_info.get('result')})
            
            if arvl_bus.get('route_list') and arvl_bus.get('staOrder') and arvl_bus.get('locationNo1'):
                bus_now_station_info = arvl_bus['route_list'][(int(arvl_bus['staOrder'])-1) - int(arvl_bus['locationNo1'])]
                bus_info.update({"nowStationId": bus_now_station_info.get('stationId')})
                bus_info.update({"nowStationName": bus_now_station_info.get('stationName')})
            
            bus_info['seatLabel'] = seat_label(bus_info)
            
            arvl_bus_infos.append(bus_info)
        
        arvl_bus_infos = sorted(arvl_bus_infos, key=lambda info: int(info["predictTime1"]))
    
    x_loca = [0, 10, 63, 93, 130]
    y_loca = [0, 13, 26, 39, 52]
    x_loca_bus_arvl = [0, 40]
    
    arvl_str_infos = {
        "text": "",
        "x_loca": x_loca_bus_arvl[1],
        "overflow": False,
        "frame_cnt": 0,
        "mv_cnt": 0
    }
    
    # 곧 도착 버스 정보 선별
    arvl_infos = []   # 곧 도착 버스 정보(도착까지 3정거장 이하)
    normal_infos = [] # 도착 예정 버스 정보
    for arvl_bus_info in arvl_bus_infos:
        if arvl_bus_info.get('isArvl'):
            arvl_infos.append(arvl_bus_info)
        else:
            normal_infos.append(arvl_bus_info)
    
    arvl_str_infos['text'] = ', '.join(f"{bus['routeName']}{bus['seatLabel']}" for bus in arvl_infos)
    
    arvl_str_infos['of_size'] = utils.get_text_volume(arvl_str_infos['text'], config.SCD4_FONT_12) - (matrix_manager.MATRIX_SIZE[0] - x_loca_bus_arvl[1])
    if arvl_str_infos['of_size'] > 0:
        arvl_str_infos['overflow'] = True
    
    display = Image.new('RGB', matrix_manager.MATRIX_SIZE, "black")
    draw = ImageDraw.Draw(display)
    draw.fontmode = "1"
    
    station_title_align = utils.get_text_align_space(matrix_manager.MATRIX_SIZE[0], station_title, config.SCD4_FONT_12)
    station_title_info = {
        'text': station_title,
        'x_loca': station_title_align,
        'overflow': False,
        'frame_cnt': 0,
        'mv_cnt': 0
    }
    if utils.get_text_volume(station_title, config.SCD4_FONT_12) > matrix_manager.MATRIX_SIZE[0]:
        station_title_info['overflow'] = True
        station_title_info['x_loca'] = 0
        station_title_info['of_size'] = utils.get_text_volume(station_title, config.SCD4_FONT_12) - matrix_manager.MATRIX_SIZE[0]
    draw.text((station_title_info['x_loca'], y_loca[0]), station_title, "white", config.SCD4_FONT_12)
    
    pages = utils.chunk_list(normal_infos) or ([[]] if arvl_infos else [])
    for bus_data_list in pages:
        arvl_bus_end_mv_cnt = None
        station_title_end_mv_cnt = None
        
        arvl_bus_now_station_str_infos = []
        bus_now_station_str_width = matrix_manager.MATRIX_SIZE[0] - x_loca[4]
        for bus_dict in bus_data_list:
            arvl_bus_now_station_str_info = {
                'text': bus_dict.get('nowStationName', ''),
                'overflow': False,
                'x_loca': x_loca[4]
            }
            
            if bus_now_station_str_width < utils.get_text_volume(bus_dict.get('nowStationName', ''), config.SCD4_FONT_12):
                arvl_bus_now_station_str_info['overflow'] = True
                arvl_bus_now_station_str_info['text'] = f"{arvl_bus_now_station_str_info['text']} " * 3
            
            arvl_bus_now_station_str_infos.append(arvl_bus_now_station_str_info)
    
        started = time.monotonic()
        for frame in range(round(_show_page_time_sec * 50)):
            station_title_info['frame_cnt'] += 1
            if station_title_info['frame_cnt'] >= 39 and station_title_info['overflow']:
                if frame % 2 == 1:
                    if station_title_info['mv_cnt'] < station_title_info['of_size']:
                        station_title_info['x_loca'] -= 1
                        station_title_info['mv_cnt'] += 1
                    else:
                        if station_title_end_mv_cnt is None:
                            station_title_end_mv_cnt = 40
                        else:
                            station_title_end_mv_cnt -= 1
                            if station_title_end_mv_cnt == 0:
                                station_title_info['frame_cnt'] = 0
                                station_title_info['mv_cnt'] = 0
                                station_title_info['x_loca'] = 0
                                station_title_end_mv_cnt = None
                    draw.rectangle([(0, y_loca[0]), (matrix_manager.MATRIX_SIZE[0], y_loca[1]-1)], fill="black")
                    draw.text((station_title_info['x_loca'], y_loca[0]), station_title_info['text'], "white", config.SCD4_FONT_12)
                    
            draw.rectangle([(0, y_loca[1]), (matrix_manager.MATRIX_SIZE[0], y_loca[4]-1)], fill="black")
            for index, bus_dict in enumerate(bus_data_list):
                if frame >= 40 and arvl_bus_now_station_str_infos[index]['overflow']:
                    arvl_bus_now_station_str_infos[index]['x_loca'] -= 1
                
                bus_routeTypeCd = bus_dict.get("routeTypeCd", "-1")
                
                draw.text((arvl_bus_now_station_str_infos[index]['x_loca'], y_loca[index+1]), arvl_bus_now_station_str_infos[index]['text'], "white", config.SCD4_FONT_12)
                draw.rectangle((x_loca[0], y_loca[index+1], x_loca[4]-1, y_loca[index+2]-1), fill="black")
                
                draw.bitmap((x_loca[0], y_loca[index+1]), config.BUS_ICON, bus_type_color.get(bus_routeTypeCd, "white"))
                draw.text((x_loca[1], y_loca[index+1]), bus_dict.get('routeName', 'Null'), "white", config.SCD4_FONT_12)
                
                if bus_dict['seatLabel']:
                    offset = utils.get_text_align_space(x_loca[3]-x_loca[2], bus_dict['seatLabel'], config.SCD4_FONT_12)
                    draw.text((x_loca[2]+offset, y_loca[index+1]), bus_dict['seatLabel'], bus_type_color.get(bus_routeTypeCd, 'white'), config.SCD4_FONT_12)
                
                predict_time_str_align_val = utils.get_text_align_space(x_loca[4]-x_loca[3], f"{bus_dict.get('predictTime1', '')}분", config.SCD4_FONT_12)
                draw.text((x_loca[3]+predict_time_str_align_val, y_loca[index+1]), f"{bus_dict.get('predictTime1', '')}분", "aqua", config.SCD4_FONT_12)
            
            draw.rectangle(((x_loca_bus_arvl[1], y_loca[4]), (matrix_manager.MATRIX_SIZE[0], matrix_manager.MATRIX_SIZE[1])), fill="black")
            draw.text((arvl_str_infos['x_loca'], y_loca[4]), arvl_str_infos['text'], "white", config.SCD4_FONT_12)
            
            draw.rectangle(((0, y_loca[4]), (x_loca_bus_arvl[1]-1, matrix_manager.MATRIX_SIZE[1])), fill="black")
            draw.text((x_loca_bus_arvl[0], y_loca[4]), "곧도착:", "white", config.SCD4_FONT_12)
            
            arvl_str_infos['frame_cnt'] += 1
            if arvl_str_infos['frame_cnt'] >= 39 and arvl_str_infos['overflow']:
                if frame % 2 == 1:
                    if not (arvl_str_infos['mv_cnt'] >= arvl_str_infos['of_size']):
                        arvl_str_infos['x_loca'] -= 1
                        arvl_str_infos['mv_cnt'] += 1
                    else:
                        if arvl_bus_end_mv_cnt is None:
                            arvl_bus_end_mv_cnt = 40
                        else:
                            arvl_bus_end_mv_cnt -= 1
                            if arvl_bus_end_mv_cnt == 0:
                                arvl_str_infos['frame_cnt'] = 0
                                arvl_str_infos['mv_cnt'] = 0
                                arvl_str_infos['x_loca'] = x_loca_bus_arvl[1]
                                arvl_bus_end_mv_cnt = None
            
            matrix_manager.refresh(display)
            if on_frame:
                on_frame()
            matrix_manager.page_wait(max(0, started + (frame + 1) * 0.02 - time.monotonic()))
    
    if not arvl_bus_infos:
        draw.text((x_loca_bus_arvl[0], y_loca[4]), "곧도착:", "white", config.SCD4_FONT_12)
        matrix_manager.refresh(display)
        if on_frame:
            on_frame()
        matrix_manager.page_wait(_show_page_time_sec)
    
    return 0
