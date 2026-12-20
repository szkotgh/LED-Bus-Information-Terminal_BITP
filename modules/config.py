import os
import json
from PIL import Image, ImageFont
from dotenv import load_dotenv

PWR_PATH = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(PWR_PATH, '.env'))
DISPLAY = os.getenv('BITP_DISPLAY', 'window' if os.name == 'nt' else 'matrix')
BITMS_URL = os.getenv('BITMS_URL', 'http://127.0.0.1:5000').strip().rstrip('/')
BITMS_TOKEN = os.getenv('BITMS_TOKEN', '').strip()
OPTION_PATH = os.path.join(PWR_PATH, 'src', 'option.json')
VERSION_PATH = os.path.join(PWR_PATH, 'VERSION')

# Required variables
with open(OPTION_PATH, 'r', encoding='utf-8') as f:
    OPTIONS = json.load(f)
with open(VERSION_PATH, 'r', encoding='utf-8') as f:
    VERSION = f.read().strip()

# Matrix option
def matrix_options():
    from rgbmatrix import RGBMatrixOptions
    options = RGBMatrixOptions()
    options.hardware_mapping = 'adafruit-hat'  # If you have an Adafruit HAT: 'adafruit-hat'
    options.rows = 32
    options.cols = 64
    options.chain_length = 7
    options.pixel_mapper_config = "V-mapper;Rotate:90" # https://github.com/hzeller/rpi-rgb-led-matrix/tree/master/examples-api-use#remapping-coordinates
    options.pwm_lsb_nanoseconds = 50
    options.gpio_slowdown = 4
    options.pwm_bits = 4
    options.pwm_dither_bits = 0
    options.show_refresh_rate = False
    return options

# Font path
FONT_PATH = os.path.join(PWR_PATH, 'src', 'fonts')
SCD4_FONT_8  = ImageFont.truetype(os.path.join(FONT_PATH, 'SCDream4.otf'), 8)
SCD4_FONT_9  = ImageFont.truetype(os.path.join(FONT_PATH, 'SCDream4.otf'), 9)
SCD4_FONT_10 = ImageFont.truetype(os.path.join(FONT_PATH, 'SCDream4.otf'), 11)
SCD4_FONT_11 = ImageFont.truetype(os.path.join(FONT_PATH, 'SCDream4.otf'), 11)
SCD4_FONT_12 = ImageFont.truetype(os.path.join(FONT_PATH, 'SCDream4.otf'), 12)
SCD4_FONT_14 = ImageFont.truetype(os.path.join(FONT_PATH, 'SCDream4.otf'), 14)
SCD4_FONT_16 = ImageFont.truetype(os.path.join(FONT_PATH, 'SCDream5.otf'), 16)
SCD4_FONT_26 = ImageFont.truetype(os.path.join(FONT_PATH, 'SCDream8.otf'), 26)

# Icon load
ICON_PATH = os.path.join(PWR_PATH, 'src', 'icon')
## bus icon
BUS_ICON_PATH = os.path.join(ICON_PATH, 'bus.png')
BUS_ICON = Image.open(BUS_ICON_PATH)
BUS_LP_ICON_PATH = os.path.join(ICON_PATH, 'bus_lp.png')
BUS_LP_ICON = Image.open(BUS_LP_ICON_PATH)
NO_WIFI_ICON_PATH = os.path.join(ICON_PATH, 'no_wifi.png')
NO_WIFI_ICON = Image.open(NO_WIFI_ICON_PATH)
## everline icon
EVERLINE_STATION_ICON_PATH = os.path.join(ICON_PATH, 'everline_station.png')
EVERLINE_STATION_ICON = Image.open(EVERLINE_STATION_ICON_PATH)
EVERLINE_TRAIN_ICON_PATH = os.path.join(ICON_PATH, 'everline_train.png')
EVERLINE_TRAIN_ICON = Image.open(EVERLINE_TRAIN_ICON_PATH)
