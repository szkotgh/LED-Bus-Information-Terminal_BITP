import os
import uuid
import datetime
import modules.config as config
from dotenv import load_dotenv
from hashlib import md5
from PIL import Image, ImageDraw, ImageFont

# Variables
log_time_format = "%Z %x %X"
log_format = "%(asctime)s %(levelname)8s %(message)s"
default_timef = "%Y%m%d%H%M%S"
ENV_PATH = os.path.join(os.getcwd(), '.env')

# Excute
load_dotenv(ENV_PATH)

# Functions
def get_env_key(key_name: str) -> dict:
    value = os.getenv(key_name)
    if value is None:
        raise ValueError(f"Key Error: {key_name}")
        
    return value

def gen_hash() -> str:
    random_uuid = uuid.uuid4()
    hash_value = md5(random_uuid.bytes).hexdigest()
    return str(hash_value)

def get_mac_address() -> str:
    mac = ':'.join(['{:02x}'.format((uuid.getnode() >> elements) & 0xff) for elements in range(0,2*6,2)])
    return mac

def get_now_datetime() -> datetime.datetime:
    return datetime.datetime.now()

def get_now_iso_time() -> str:
    return datetime.datetime.now().isoformat()

def get_now_ftime(format: str = default_timef) -> str:
    return datetime.datetime.now().strftime(format)

def text_to_datetime(format: str = default_timef):
    return datetime.datetime.strptime(format, default_timef)

def chunk_list(lst: list, _chunk_size=3) -> list:
    return [lst[i:i + _chunk_size] for i in range(0, len(lst), _chunk_size)]

def get_text_volume(text, font) -> int:
    dummy_img = Image.new('RGB', (1, 1))
    draw = ImageDraw.Draw(dummy_img)
    text_bbox = draw.textbbox((0, 0), text, font=font)
    text_width = text_bbox[2] - text_bbox[0]  # Right - Left
    return text_width

def get_text_align_space(_width, _text, _font) -> tuple:
    return int( (_width - get_text_volume(_text, _font)) / 2 )
