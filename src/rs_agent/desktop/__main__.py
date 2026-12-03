"""允许通过 ``python -m rs_agent.desktop`` 启动桌面窗口。"""

from __future__ import annotations

from rs_agent.desktop.app import main

if __name__ == "__main__":
    raise SystemExit(main())
