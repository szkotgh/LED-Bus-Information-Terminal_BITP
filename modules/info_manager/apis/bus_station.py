from modules import config, utils
from . import weather


def arrivals(client, station_id):
    return client.get('bus/busArrivalList', stationId=station_id)


def station(client, station_id):
    result = client.get('bus/getBusStation', stationId=station_id)
    return result[0] if result else {}


def display_rows(rows):
    """GBIS v2 already supplies route name/type and current stop in the arrival list."""
    for item in rows:
        try:
            minutes = int(item['predictTime1'])
            stops = int(item['locationNo1'])
        except (KeyError, TypeError, ValueError):
            continue  # PASS/STOP records can have no ETA, especially after service.
        if minutes < 0 or stops < 0:
            continue
        seats = item.get('remainSeatCnt1')
        yield {
            'predictTime1': str(minutes), 'locationNo1': str(stops), 'isArvl': stops <= 3,
            'remainSeatCnt1': str(seats) if seats not in ('', None) else '-1',
            'nowStationName': str(item.get('stationNm1') or ''),
            'vehicle': item.get('vehId1') or item.get('plateNo1') or '',
            'busInfo': {'apiSuccess': True, 'result': {
                'routeTypeCd': str(item.get('routeTypeCd') or ''),
                'routeName': str(item.get('routeName') or item.get('routeId') or ''),
            }},
        }


class BusStationAPI:
    """Read-only presentation adapter for the original BITP matrix pages."""
    def __init__(self, data, station_id, value2=''):
        info = data.get((station, station_id), {})
        arrivals_data = data.get((arrivals, station_id))
        mobile = str(info.get('mobileNo', '')).strip()
        self.init_station_data = next((item for item in config.OPTIONS['bus'].get('stations', [])
                                       if item['keyword'] == mobile), {'stationDesc': ''})
        if value2.strip():
            self.init_station_data = dict(self.init_station_data, stationDesc=f'({value2.strip()})')
        self.station_data = {
            'apiSuccess': bool(info), 'errorOcrd': not info,
            'result': dict(info, mobileNo=mobile),
            'resCode': 'BITMS', 'resMsg': '정류소 정보를 확인하세요.',
        }
        self.arvl_bus_data = {
            'apiSuccess': arrivals_data is not None, 'queryTime': utils.get_now_ftime(),
            'result': list(display_rows(arrivals_data or [])),
        }
        air = data.get((weather.air,), {})
        forecast = data.get((weather.weather, station_id), {}).get('tomorrow', {})
        self.station_finedust_data = {
            'apiSuccess': bool(air),
            'result': {'pm10Value': air.get('pm10'), 'pm25Value': air.get('pm2_5')},
        }
        self.station_weather_data = {
            'apiSuccess': bool(forecast),
            'result': [{'category': name, 'fcstValue': f"{forecast[key]:.1f}"}
                       for name, key in [('TMN', 'min'), ('TMX', 'max')] if forecast.get(key) is not None],
        }
