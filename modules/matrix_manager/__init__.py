import os
import time

from PIL import Image, ImageDraw
from modules import config
from modules.matrix_manager.pages import MatrixPages

matrix_pages = MatrixPages()
MATRIX_SIZE = (224, 64)
IS_EXITED = False
screen_interrupt = None


class ScreenReload(Exception):
    """Leave the current page as soon as a new deployment arrives."""


def page_wait(seconds):
    if screen_interrupt is None:
        time.sleep(seconds)
    elif screen_interrupt.wait(seconds):
        raise ScreenReload


class VirtualMatrix:
    width, height = MATRIX_SIZE

    def __init__(self, window):
        self.frame = None
        self.root = None
        self.closed = False
        if window:
            import tkinter as tk
            from PIL import ImageTk
            self.root = tk.Tk()
            self.root.title('BITP  ·  LED 미리보기 224 × 64')
            self.scale = max(1, int(os.getenv('BITP_SCALE', '4')))
            self.size = (self.width * self.scale, self.height * self.scale)
            self.photo = ImageTk.PhotoImage(Image.new('RGB', self.size))
            tk.Label(self.root, image=self.photo, borderwidth=0).pack()
            self.root.resizable(False, False)
            self.root.protocol("WM_DELETE_WINDOW", self.close)
            self.root.bind('<Escape>', lambda event: self.close())

    def close(self):
        self.closed = True
        if self.root:
            self.root.destroy()
            self.root = None

    def SetImage(self, frame):
        self.frame = frame

    def pump(self):
        # Only the main thread may interact with Tk. The LED worker owns all page timing.
        if self.frame is not None:
            self.photo.paste(self.frame.resize(self.size, Image.Resampling.NEAREST))
        if self.root:
            self.root.after(20, self.pump)


def open_display():
    global matrix, MATRIX_SIZE
    if config.DISPLAY == 'matrix':
        from rgbmatrix import RGBMatrix
        matrix = RGBMatrix(options=config.matrix_options())
        MATRIX_SIZE = (matrix.width, matrix.height)
    elif config.DISPLAY in ('window', 'headless'):
        matrix = VirtualMatrix(config.DISPLAY == 'window')
    else:
        raise ValueError('BITP_DISPLAY must be window, matrix or headless')
    return matrix


matrix = None
live = None


def print_internet_status(display):
    import modules.info_manager as info_manager
    draw = ImageDraw.Draw(display)

    if info_manager.service and not info_manager.service.network.is_internet_connected:
        set_loca = [125, 35]
        draw = ImageDraw.Draw(display)
        draw.fontmode="1"
        draw.rectangle([(set_loca[0], set_loca[1]), (set_loca[0]+95, set_loca[1]+25)], outline="white", fill="black")
        draw.bitmap((set_loca[0]+1, set_loca[1]+1),  config.NO_WIFI_ICON, "red")
        draw.text((set_loca[0]+25, set_loca[1]+2), "인터넷 연결을", "white", config.SCD4_FONT_10)
        draw.text((set_loca[0]+25 , set_loca[1]+13), "확인해주세요.", "white", config.SCD4_FONT_10)

    return display

def refresh(display, status_prt: bool = True, is_exit_signal: bool = False):
    if IS_EXITED:
        if is_exit_signal == False:
            return
    if status_prt:
        display = print_internet_status(display)

    frame = display.convert('RGB')
    matrix.SetImage(frame)
    if live is not None:
        live.frame = frame
