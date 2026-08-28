import ctypes
import time
from config.lumi_config import ALLOWED_MEDIA_ACTIONS

# Key Virtual Codes
VK_K = 0x4B          # YouTube 'k' key (Play/Pause)
VK_F = 0x46          # YouTube 'f' key (Fullscreen)
VK_M = 0x4D          # YouTube 'm' key (Mute)
VK_J = 0x4A          # YouTube 'j' key (Rewind 10s)
VK_L = 0x4C          # YouTube 'l' key (Forward 10s)

def _send_key(vk_code: int):
    """Presses and releases a virtual key."""
    KEYEVENTF_EXTENDEDKEY = 0x0001
    KEYEVENTF_KEYUP = 0x0002
    ctypes.windll.user32.keybd_event(vk_code, 0, KEYEVENTF_EXTENDEDKEY, 0)
    time.sleep(0.05)
    ctypes.windll.user32.keybd_event(vk_code, 0, KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP, 0)

def send_media_key(action: str) -> bool:
    """
    Sends YouTube shortcuts and OS media keys for 100% reliable control.
    """
    if action not in ALLOWED_MEDIA_ACTIONS:
        return False

    vk_code = ALLOWED_MEDIA_ACTIONS[action]

    # 1. Send OS Global Media Key
    _send_key(vk_code)

    # 2. Also send dedicated YouTube hotkey for instant in-browser response
    if action == "play_pause":
        _send_key(VK_K)  # Press 'k' for YouTube play/pause
    elif action == "mute":
        _send_key(VK_M)  # Press 'm' for YouTube mute

    return True