"""A minimal curses stand-in so the editor frame can be tested without a terminal."""

A_NORMAL = 0
A_BOLD = 1 << 13
A_DIM = 1 << 12
A_REVERSE = 1 << 14
A_UNDERLINE = 1 << 15
A_ITALIC = 1 << 16

COLOR_BLACK = 0
COLOR_RED = 1
COLOR_GREEN = 2
COLOR_YELLOW = 3
COLOR_BLUE = 4
COLOR_MAGENTA = 5
COLOR_CYAN = 6
COLOR_WHITE = 7

KEY_DOWN = 258
KEY_UP = 259
KEY_LEFT = 260
KEY_RIGHT = 261
KEY_HOME = 262
KEY_BACKSPACE = 263
KEY_F1 = 265
KEY_F2 = 266
KEY_F3 = 267
KEY_F4 = 268
KEY_F5 = 269
KEY_F6 = 270
KEY_F7 = 271
KEY_F8 = 272
KEY_F9 = 273
KEY_DC = 330
KEY_NPAGE = 338
KEY_PPAGE = 339
KEY_ENTER = 343
KEY_END = 360
KEY_SEND = 386
KEY_SHOME = 391
KEY_SLEFT = 393
KEY_SRIGHT = 402
KEY_MOUSE = 409
KEY_BTAB = 353

BUTTON1_RELEASED = 0x00000001
BUTTON1_PRESSED = 0x00000002
BUTTON1_CLICKED = 0x00000004
BUTTON1_DOUBLE_CLICKED = 0x00000008
BUTTON1_TRIPLE_CLICKED = 0x00000010
BUTTON4_PRESSED = 0x00080000
BUTTON5_PRESSED = 0x00100000
BUTTON6_PRESSED = 0x00200000
BUTTON7_PRESSED = 0x00400000
REPORT_MOUSE_POSITION = 0x01000000
BUTTON_SHIFT = 0x04000000


class error(Exception):
    """Raised where the real curses would raise."""


def has_colors():
    return True


def start_color():
    pass


def use_default_colors():
    pass


def init_pair(number, foreground, background):
    pass


def color_pair(number):
    return number << 20


def curs_set(value):
    return 1


def raw():
    pass


def cbreak():
    pass


def noecho():
    pass


def set_escdelay(milliseconds):
    pass


def mousemask(mask, *arguments):
    return mask, 0


def mouseinterval(milliseconds):
    return 0


mouse_queue = []


def getmouse():
    if not mouse_queue:
        raise error("no mouse events are queued")
    return mouse_queue.pop(0)


def def_prog_mode():
    pass


def reset_prog_mode():
    pass


def endwin():
    pass


pushback = []


def unget_wch(character):
    pushback.insert(0, character)


def ungetch(key):
    pushback.insert(0, key)


def keypad(flag):
    pass


def nodelay(window, flag):
    pass


def wrapper(function):
    return function(None)
