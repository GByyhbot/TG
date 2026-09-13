FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    MALLOC_ARENA_MAX=2 \
    MALLOC_TRIM_THRESHOLD_=131072 \
    TZ=Asia/Shanghai

# opencv-python（rapidocr OCR 依赖）与 OpenVINO Runtime 所需的系统运行库；apt 源切清华镜像加速
# intel-opencl-icd + ocl-icd-libopencl1：Intel 核显 GPU 推理（OpenVINO GPU / ONNX AzureExecutionProvider）所需 OpenCL 运行时
RUN sed -i 's|deb.debian.org|mirrors.tuna.tsinghua.edu.cn|g; s|security.debian.org|mirrors.tuna.tsinghua.edu.cn/debian-security|g' /etc/apt/sources.list.d/debian.sources 2>/dev/null || true; \
    apt-get update && apt-get install -y --no-install-recommends \
    libgl1 libglib2.0-0 \
    libxcb1 libxcb-shm0 libxcb-render0 libxcb-render-util0 libxcb-xkb1 \
    libxkbcommon0 libxkbcommon-x11-0 libxext6 libsm6 libice6 libxrender1 \
    libgomp1 \
    ocl-icd-libopencl1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt /app/requirements.txt

RUN pip install --no-cache-dir --no-compile \
    -i https://pypi.tuna.tsinghua.edu.cn/simple \
    --trusted-host pypi.tuna.tsinghua.edu.cn \
    -r /app/requirements.txt

COPY app /app/app

CMD ["python", "-m", "app.main"]
