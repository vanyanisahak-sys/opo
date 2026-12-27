from __future__ import annotations

import uvicorn

from .config import Settings


def main() -> None:
    settings = Settings()
    uvicorn.run(
        "usiar.server.app:app",
        host="0.0.0.0",
        port=8080,
        workers=1,
        proxy_headers=False,
        server_header=False,
        date_header=True,
        timeout_keep_alive=5,
        limit_concurrency=200,
        limit_max_requests=10_000,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    main()
