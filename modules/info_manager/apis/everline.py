from time import monotonic

TRAIN_POLL_INTERVAL = 3

# Station Code List
STATION_CODE = {
    "Y110": "기흥",
    "Y111": "강남대",
    "Y112": "지석",
    "Y113": "어정",
    "Y114": "동백",
    "Y115": "초당",
    "Y116": "삼가",
    "Y117": "시청·용인대",
    "Y118": "명지대",
    "Y119": "김량장",
    "Y120": "용인중앙시장",
    "Y121": "고진",
    "Y122": "보평",
    "Y123": "둔전",
    "Y124": "전대·에버랜드"
}

# updownCode
TRAIN_UPWARD   = "1" # 상행
TRAIN_DOWNWARD = "2" # 하행

# Status Code
TRAIN_RETURN = "1" # 열차 회송
TRAIN_STOP   = "2" # 열차 정차
TRAIN_START  = "3" # 열차 출발

def station(client, code):
    return client.get('everline/station', code=code)


def train(client):
    return client.get('everline/train')


class EverlineAPI:
    def __init__(self, feed):
        self.feed = feed

    def get_train_info(self):
        # Advance the reported elapsed time between polls, never through an outage.
        received = self.feed.received.get((train,))
        age = min(TRAIN_POLL_INTERVAL, max(0, monotonic() - received)) if received is not None else 0
        return [as_display_train(item, age) for item in self.feed.data.get((train,), {}).get('train_list', [])]


def as_display_train(item, age=0):
    duration = int(item.get('time_arrival_remain') or 0)
    rate = (int(item.get('time') or 0) + age) * 100 / duration if duration > 0 else 0
    return {"StCode": item["st_code"], "DestCode": item["dest_code"],
            "TrainNo": item.get("train_no"), "NextStationCode": item.get("next_station_code"),
            "StatusCode": str(item["status_code"]), "updownCode": str(item["updown_code"]),
            "driveRate": min(100, max(0, rate))}


def get_train_interval(_current_time, _is_weekend=False):
    from modules import info_manager
    interval = info_manager.service.data.get((train,), {}).get("train_schedule")
    return interval if interval and interval > 0 else None
