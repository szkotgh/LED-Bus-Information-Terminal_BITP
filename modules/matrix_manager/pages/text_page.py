import re

from PIL import Image, ImageDraw

import modules.config as config
import modules.matrix_manager as matrix_manager
import modules.utils as utils

# c0; through c9; in the BITMS text editor. Use full brightness for the LED primaries.
TEXT_COLORS = (
    '#ff0000', '#00ff00', '#0000ff', '#ffff00', '#00ffff',
    '#ff00ff', '#ff8000', '#a060ff', '#ff6699', '#ffffff',
)
COLOR_CODE = re.compile(r'c([0-9]);')
ROW_Y = (0, 13, 26, 39, 51)


def layout_line(text, default='white', color_codes=True):
    """Resolve colors and pixel offsets once, independently for each line."""
    font = config.SCD4_FONT_12
    if not color_codes or not COLOR_CODE.search(text):
        return utils.get_text_volume(text, font), [(0, text, default)]

    runs = []
    color = default
    start = 0
    offset = 0
    for match in COLOR_CODE.finditer(text):
        if match.start() > start:
            part = text[start:match.start()]
            runs.append((round(offset), part, color))
            offset += font.getlength(part)
        color = TEXT_COLORS[int(match[1])]
        start = match.end()
    if start < len(text):
        runs.append((round(offset), text[start:], color))
    visible = ''.join(part for _, part, _ in runs)
    return utils.get_text_volume(visible, font), runs


def show_text_page(_set_text: str | list = "", _first_show_time: int | float = 1,
                   _end_show_time: int | float = 1, _repeat: int = 1, _text_color: str = 'white',
                   _status_prt: bool = True, _is_exit_signal: bool = False, *, _color_codes=False):
    texts = [_set_text] if isinstance(_set_text, str) else _set_text
    display_width = matrix_manager.MATRIX_SIZE[0]

    def render(lines, scroll_x=None):
        canvas = Image.new('RGB', matrix_manager.MATRIX_SIZE, 'black')
        draw = ImageDraw.Draw(canvas)
        draw.fontmode = '1'
        for i, (width, runs) in enumerate(lines):
            moving = scroll_x is not None and width > display_width
            x, y = (scroll_x, i * 13) if moving else (1, ROW_Y[i])
            if x + width <= 0:
                continue
            for offset, part, color in runs:
                if x + offset >= display_width:
                    break
                draw.text((x + offset, y), part, color, config.SCD4_FONT_12)
        matrix_manager.refresh(canvas, status_prt=_status_prt, is_exit_signal=_is_exit_signal)

    for first in range(0, max(1, len(texts)), len(ROW_Y)):
        lines = [layout_line(text, _text_color, _color_codes) for text in texts[first:first + len(ROW_Y)]]
        widest = max((width for width, _ in lines), default=0)
        # Static pages have a single hold. BITP repeats the screen in the playlist loop.
        for _ in range(_repeat if widest > display_width else 1):
            render(lines)
            matrix_manager.page_wait(_first_show_time)
            if widest > display_width:
                for x in range(display_width, -widest - 1, -1):
                    render(lines, x)
                    matrix_manager.page_wait(0.01)
            matrix_manager.page_wait(_end_show_time)
    return 0
