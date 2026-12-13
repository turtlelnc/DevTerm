"""Read Win32 mouse records before PDCurses drops button-motion events."""
import ctypes
from ctypes import wintypes


class MouseRecord(ctypes.Structure):
    _fields_ = [
        ("x", wintypes.SHORT), ("y", wintypes.SHORT),
        ("buttons", wintypes.DWORD), ("modifiers", wintypes.DWORD),
        ("flags", wintypes.DWORD),
    ]


class InputRecord(ctypes.Structure):
    # MOUSE_EVENT_RECORD is the largest member of the Win32 INPUT_RECORD union.
    _fields_ = [("kind", wintypes.WORD), ("mouse", MouseRecord)]


class WindowsMouse:
    def __init__(self):
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetStdHandle.argtypes = [wintypes.DWORD]
        kernel.GetStdHandle.restype = wintypes.HANDLE
        self.handle = kernel.GetStdHandle(-10)
        kernel.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        mode = wintypes.DWORD()
        if not kernel.GetConsoleMode(self.handle, ctypes.byref(mode)):
            raise ctypes.WinError(ctypes.get_last_error())
        self.peek = kernel.PeekConsoleInputW
        self.read = kernel.ReadConsoleInputW
        for function in (self.peek, self.read):
            function.argtypes = [
                wintypes.HANDLE, ctypes.POINTER(InputRecord),
                wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
            ]
            function.restype = wintypes.BOOL
        self.wait = kernel.WaitForSingleObject
        self.wait.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        self.wait.restype = wintypes.DWORD
        self.record = InputRecord()
        self.count = wintypes.DWORD()
        self.down = False

    def poll(self):
        record = ctypes.byref(self.record)
        count = ctypes.byref(self.count)
        if not self.peek(self.handle, record, 1, count):
            raise ctypes.WinError(ctypes.get_last_error())
        if not self.count.value or self.record.kind != 2:  # MOUSE_EVENT
            return None
        if not self.read(self.handle, record, 1, count):
            raise ctypes.WinError(ctypes.get_last_error())
        event = self.record.mouse
        if event.flags in (4, 8):
            negative = bool(event.buttons & 0x80000000)
            if event.flags == 8:
                direction = "left" if negative else "right"
            elif event.modifiers & 16:
                direction = "right" if negative else "left"
            else:
                direction = "down" if negative else "up"
            return "mouse", direction, event.x, event.y, event.modifiers
        if event.flags in (0, 1, 2):  # button, motion, double-click
            pressed = bool(event.buttons & 1)
            was_down = self.down
            self.down = pressed
            if pressed:
                action = "double" if event.flags == 2 else "drag" if was_down else "press"
                return "mouse", action, event.x, event.y, event.modifiers
            if was_down:
                return "mouse", "release", event.x, event.y, event.modifiers
        return ("ignored-key",)
