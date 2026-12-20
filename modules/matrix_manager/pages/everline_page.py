import datetime
import time
from PIL import Image, ImageDraw, ImageFont
import modules.config as config
import modules.info_manager as info_manager
import modules.matrix_manager as matrix_manager
from modules.info_manager.apis import everline


class TrainPositions:
    """Project the route one station past each edge of the three-station display."""

    SPACING = 100
    MAX_SPEED = 12  # pixels per second when catching up to a new observation

    def __init__(self, back, base, next_station):
        self.stations = {back: 2, base: 102, next_station: 202}
        self.entry = {everline.TRAIN_DOWNWARD: back, everline.TRAIN_UPWARD: next_station}
        self.previous = {}
        self.last_frame = None

    def target(self, train, entry, step):
        station = train['StCode']
        if train['StatusCode'] == everline.TRAIN_STOP:
            return self.stations.get(station)
        if train['StatusCode'] != everline.TRAIN_START:
            return None

        origin = self.stations.get(station)
        if origin is None:
            if train['NextStationCode'] != entry:
                return None
            origin = self.stations[entry] - step * self.SPACING
            # Leave a small gap until the server confirms arrival.
            progress = min(train['driveRate'], 98)
        else:
            progress = min(train['driveRate'], 85)
        return origin + step * int(self.SPACING * progress / 100)

    def frame(self, trains, now):
        elapsed = 0 if self.last_frame is None else max(0, now - self.last_frame)
        positions = {}
        visible = []
        left = -config.EVERLINE_TRAIN_ICON.width
        right = matrix_manager.MATRIX_SIZE[0]
        for train in trains:
            direction = train['updownCode']
            if direction not in self.entry:
                continue
            step = 1 if direction == everline.TRAIN_DOWNWARD else -1
            entry = self.entry[direction]
            target = self.target(train, entry, step)
            if target is None:
                continue

            # Keep just the clipped edge while off screen. Even an early stop or
            # a late update then advances the same train into view pixel by pixel.
            x = min(right, max(left, target))
            if train['TrainNo'] is not None:
                key = (train['TrainNo'], direction)
                previous = self.previous.get(key)
                entering = train['StCode'] not in self.stations or (
                    train['StCode'] == entry and train['StatusCode'] == everline.TRAIN_STOP)
                # A poll may miss the approach. Don't replay existing stops on page open.
                if previous is None and self.last_frame is not None and entering:
                    previous = left if step > 0 else right
                if previous is not None:
                    distance = max(0, (x - previous) * step)
                    x = previous + step * min(distance, self.MAX_SPEED * elapsed)
                positions[key] = x
            if left < round(x) < right:
                visible.append((round(x), direction))
        self.previous = positions
        self.last_frame = now
        return visible


def show_everline_page(_show_time_sec: int = 15):
    ev_options = config.OPTIONS['everline']
    station_icon = config.EVERLINE_STATION_ICON
    train_icon = config.EVERLINE_TRAIN_ICON
    reverse_train_icon = train_icon.transpose(Image.Transpose.FLIP_LEFT_RIGHT)

    RECTANGLE_TOP = 30

    # Calculate positions to center the icon within the rectangle and at 20 pixels from left and right
    center_x = (matrix_manager.MATRIX_SIZE[0] - station_icon.width) // 2
    center_y = RECTANGLE_TOP + (RECTANGLE_TOP+4 - RECTANGLE_TOP - station_icon.height) // 2
    left_x = 5
    right_x = 206

    # Draw Image
    canvas = Image.new('RGBA', matrix_manager.MATRIX_SIZE, (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    draw.fontmode = "1"

    back_station = ev_options['backStation']
    base_station = ev_options['baseStation']
    next_station = ev_options['nextStation']

    station_title = f"[에버라인] {info_manager.service.everline.STATION_CODE[base_station]}역"
    title_bbox = config.SCD4_FONT_11.getbbox(station_title)
    title_width = title_bbox[2] - title_bbox[0]
    station_title_center = (matrix_manager.MATRIX_SIZE[0] - title_width) // 2

    positions = TrainPositions(back_station, base_station, next_station)
    start_time = time.monotonic()
    while True:
        if time.monotonic() - start_time > _show_time_sec:
            break

        now_hhmm = datetime.datetime.now().strftime('%H%M')
        title_now_hhmm = datetime.datetime.now().strftime('%H:%M')
        train_infos = (info_manager.service.everline_api.get_train_info()
                       if info_manager.service.network.is_internet_connected else [])

        draw.rectangle([(0, 0), matrix_manager.MATRIX_SIZE], fill=(0, 0, 0, 0))
        draw.text((station_title_center, 0), station_title, fill=(255, 255, 255), font=config.SCD4_FONT_11)
        draw.text((195, 0), f"{title_now_hhmm}", fill=(150, 150, 150), font=ImageFont.load_default(size=10))
        draw.line([(0, RECTANGLE_TOP+1), (matrix_manager.MATRIX_SIZE[0], RECTANGLE_TOP+1)], fill=(100, 100, 100, 255), width=5)

        for x, direction in positions.frame(train_infos, time.monotonic()):
            icon = train_icon if direction == everline.TRAIN_UPWARD else reverse_train_icon
            canvas.paste(icon, (x, center_y-4), icon)

        # Draw station icons
        canvas.paste(station_icon, (center_x, center_y), station_icon)
        draw.text((left_x, RECTANGLE_TOP+8), f"{info_manager.service.everline.STATION_CODE[back_station]}역", fill=(200, 200, 255, 255), font=config.SCD4_FONT_8)
        canvas.paste(station_icon, (left_x, center_y), station_icon)
        draw.text((center_x-5, RECTANGLE_TOP+8), f"{info_manager.service.everline.STATION_CODE[base_station]}역", fill=(200, 200, 255, 255), font=config.SCD4_FONT_8)
        canvas.paste(station_icon, (right_x, center_y), station_icon)
        draw.text((right_x-11, RECTANGLE_TOP+8), f"{info_manager.service.everline.STATION_CODE[next_station]}역", fill=(200, 200, 255, 255), font=config.SCD4_FONT_8)

        # Draw train interval
        train_interval = None
        if datetime.date.today().weekday()  >= 5:
            train_interval = info_manager.service.everline.get_train_interval(now_hhmm, True)
        else:
            train_interval = info_manager.service.everline.get_train_interval(now_hhmm)

        if train_interval != None:
            train_interval_str = f"열차는 매 {train_interval}분마다 운행합니다."
        else:
            train_interval_str = "열차가 운행하지 않는 시각입니다."
        draw.text((0, matrix_manager.MATRIX_SIZE[1]-11), train_interval_str, fill=(255, 255, 255, 255), font=config.SCD4_FONT_10)

        matrix_manager.refresh(canvas.convert("RGB"))
        matrix_manager.page_wait(0.01)
