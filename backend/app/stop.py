import time
from urllib.error import URLError

from .__main__ import PORT, call, own_instance
from .main import ROOT

def main():
    marker = ROOT / "data" / "run" / "server.json"
    data = own_instance(marker, PORT)
    if data is None:
        print("找不到可確認身分的 Personal AI Studio 服務。")
        return 1
    try:
        call(PORT, "system/shutdown", data["instance"], {"confirmed": True})
    except (OSError, URLError):
        print("服務未確認停止。")
        return 1
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if not marker.exists():
            print("Personal AI Studio 已停止。")
            return 0
        time.sleep(.15)
    print("服務仍在停止中。")
    return 1

if __name__ == "__main__":
    raise SystemExit(main())
