import os
import sys
import urllib.error
import urllib.request


def webapi_health_url():
    """管理控制台已并入 Web API 同端口，统一检查 webapi 的 /healthz（容器内 8090）。"""
    port = os.getenv("TG_HEALTHCHECK_PORT", "8090")
    return f"http://127.0.0.1:{port}/healthz"


def main():
    try:
        with urllib.request.urlopen(webapi_health_url(), timeout=3) as response:
            return 0 if response.status == 200 else 1
    except (urllib.error.URLError, TimeoutError, OSError):
        return 1


if __name__ == "__main__":
    sys.exit(main())
