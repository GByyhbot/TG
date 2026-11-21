FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    MALLOC_ARENA_MAX=2 \
    MALLOC_TRIM_THRESHOLD_=131072 \
    TZ=Asia/Shanghai

# opencv-python（rapidocr OCR 依赖）与 OpenVINO Runtime 所需的系统运行库；apt 源切清华镜像加速
RUN sed -i 's|deb.debian.org|mirrors.tuna.tsinghua.edu.cn|g; s|security.debian.org|mirrors.tuna.tsinghua.edu.cn/debian-security|g' /etc/apt/sources.list.d/debian.sources 2>/dev/null || true; \
    apt-get update && apt-get install -y --no-install-recommends \
    libgl1 libglib2.0-0 \
    libxcb1 libxcb-shm0 libxcb-render0 libxcb-render-util0 libxcb-xkb1 \
    libxkbcommon0 libxkbcommon-x11-0 libxext6 libsm6 libice6 libxrender1 \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt /app/requirements.txt

RUN pip install --no-cache-dir --no-compile \
    -i https://pypi.tuna.tsinghua.edu.cn/simple \
    --trusted-host pypi.tuna.tsinghua.edu.cn \
    -r /app/requirements.txt

COPY app /app/app

# Intel 核显推理运行时（compute-runtime 26.35.39758.10 + IGC 2.41.5 + gmmlib 22.10）。
# 飞牛自带的 26.27 及以下在容器内设备枚举段错误（Gen12 核显已知 bug，
# 见 openvino#38101，26.35 官方修复）；镜像内自包含这套驱动后不依赖系统 GPU 栈版本。
# deb 来源 https://github.com/intel/compute-runtime/releases/tag/26.35.39758.10，sha256 已核对；
# 重新拉取/校验用 scripts/fetch_gpu_debs.sh（URL + sha256 清单，含 ghfast.top 镜像回退）。
COPY vendor/gpu/*.deb /tmp/gpu-debs/
RUN apt-get update -qq && apt-get install -y --no-install-recommends -qq \
      libze1 ocl-icd-libopencl1 >/dev/null 2>&1; \
    dpkg -i /tmp/gpu-debs/*.deb >/dev/null 2>&1; \
    ldconfig && rm -rf /var/lib/apt/lists/* /tmp/gpu-debs

# read_only 根文件系统下运行时 /root 不可写：预置 OpenVINO telemetry opt-out 文件
# （内容 0 = DECLINED），消除 “Failed to create openvino_telemetry file” 告警并关闭遥测。
# 放在 COPY app 之后，避免使前面的 pip 依赖层缓存失效。
RUN mkdir -p /root/intel && printf '0' > /root/intel/openvino_telemetry

CMD ["python", "-m", "app.main"]
