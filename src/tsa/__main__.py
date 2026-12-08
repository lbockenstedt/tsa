from __future__ import annotations
from tsa.config import get_settings
import uvicorn

settings = get_settings()
uvicorn.run("tsa.app:create_app", factory=True, host=settings.host, port=settings.port, proxy_headers=True, forwarded_allow_ips="127.0.0.1")
