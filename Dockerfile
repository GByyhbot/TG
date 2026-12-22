FROM node:22-slim AS fe

# 前端构建阶段（方案 docs/frontend-refactor-plan.md §2.7）：
# 产物放进 /app/dist（app 包之外），门户 / 图库两个公开页由 app/webapi.py 的
# _serve_dist_html / _serve_dist_asset 提供。
# 只 COPY 构建需要的文件，node_modules 由 npm ci 按 package-lock.json 重建，
# 不依赖宿主机的 node_modules（也不把它塞进构建上下文）。
WORKDIR /fe
COPY frontend/package.json frontend/package-lock.json /fe/
RUN npm ci --no-audit --no-fund
COPY frontend/ /fe/
RUN npm run build

FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    MALLOC_ARENA_MAX=2 \
    MALLOC_TRIM_THRESHOLD_=131072 \
    TZ=Asia/Shanghai \
    XDG_CACHE_HOME=/data/ov_cache/xdg \
    NEO_CACHE_DIR=/data/ov_cache/neo \
    NEO_CACHE_PERSISTENT=1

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
COPY --from=fe /fe/dist /app/dist

# Intel 核显推理运行时（compute-runtime 26.35.39758.10 + IGC 2.41.5 + gmmlib 22.10）。
# 飞牛自带的 26.27 及以下在容器内设备枚举段错误（Gen12 核显已知 bug，
# 见 openvino#38101，26.35 官方修复）；镜像内自包含这套驱动后不依赖系统 GPU 栈版本。
# deb 来源 https://github.com/intel/compute-runtime/releases/tag/26.35.39758.10，sha256 已核对；
# 重新拉取/校验用 scripts/fetch_gpu_debs.sh（URL + sha256 清单，含 ghfast.top 镜像回退）。
COPY vendor/gpu/*.deb /tmp/gpu-debs/
# GPU deb 安装层：&& 串联 + 不静默吞错（原分号写法会让 apt/dpkg 失败被静默跳过，
# 镜像里只剩一套残缺驱动，运行期才发现）。安装后自检：dpkg --audit 无半装包、
# libze_intel_gpu.so.1 依赖全部可解析——驱动残缺时构建立即失败。
RUN apt-get update -qq && apt-get install -y --no-install-recommends -qq \
      libze1 ocl-icd-libopencl1 \
    && dpkg -i /tmp/gpu-debs/*.deb \
    && dpkg --audit \
    && ldconfig \
    && test -f /usr/lib/x86_64-linux-gnu/libze_intel_gpu.so.1 \
    && ! ldd /usr/lib/x86_64-linux-gnu/libze_intel_gpu.so.1 | grep -q "not found" \
    && rm -rf /var/lib/apt/lists/* /tmp/gpu-debs

# read_only 根文件系统下运行时 /root 不可写：预置 OpenVINO telemetry opt-out 文件
# （内容 0 = DECLINED），消除 “Failed to create openvino_telemetry file” 告警并关闭遥测。
# 放在 COPY app 之后，避免使前面的 pip 依赖层缓存失效。
RUN mkdir -p /root/intel && printf '0' > /root/intel/openvino_telemetry

# O-01/O-02 的前置条件：stage 目录里的源码经 SFTP+ZFS 落盘后 mode 位是 000，COPY 只带模式位
# 不带 ACL，所以镜像里 /app/app/*.py 全是 `----------`。今天能跑全靠 root 默认持有
# CAP_DAC_OVERRIDE；一旦 cap_drop: ALL（实测连 root 自己都读不了源文件）或换成非 root，
# 应用会在 import 阶段直接 PermissionError。这里把代码树补成"所有用户可读、目录可遍历"。
# 放在 deb 层之后：不破坏 GPU 驱动层缓存（实测 chmod 前置会让 112MB 的 deb 层重跑）。
RUN chmod -R a+rX,u+w /app/app /app/requirements.txt /app/dist

# O-01 非 root：uid/gid 1000 与 NAS 上数据目录的所有者一致。判定依据是实测而不是 mode 位——
# uid 1000 + CapEff=0 对 /data 全部写点（tmp/thumbs/sessions/ov_cache/recycle-bin/config-backups/
# db-backups/static/library）、collector.db、tgcollector.session、/app/config 原子替换、
# OpenVINO GPU 枚举与真实推理全部通过（ZFS ACL 授予 1000，000 的 mode 位是假信号）。
# HOME 用 /home/tgapp：根文件系统只读，所以 opt-out 文件必须在构建期放好，
# 运行期不写 HOME（OpenVINO 的 JIT 缓存在 /data/ov_cache，由 TG_DATA_DIR 推出）。
RUN groupadd --gid 1000 tgapp \
    && useradd --uid 1000 --gid 1000 --home-dir /home/tgapp --no-create-home --shell /usr/sbin/nologin tgapp \
    && mkdir -p /home/tgapp/intel && printf '0' > /home/tgapp/intel/openvino_telemetry \
    && chown -R 1000:1000 /home/tgapp

USER 1000:1000

CMD ["python", "-m", "app.main"]
