#!/bin/sh
# fetch_gpu_debs.sh — 拉取并校验 GPU 推理驱动 deb（构建可复现，版本留痕）。
#
# 背景：镜像内置 compute-runtime 26.35（修 Gen12 核显容器内设备枚举段错误，
# 见 openvino#38101）。deb 本体（~112MB）不入 git，仅存在于构建机
# vendor/gpu/；缺失时用本脚本重新下载校验，Dockerfile 构建即可复现。
#
# 用法:
#   scripts/fetch_gpu_debs.sh [目录] [--verify-only] [--only 关键字]
#     目录          默认 vendor/gpu
#     --verify-only 只校验已有文件的 sha256，不下载
#     --only 子串   只处理文件名含该子串的包（单个失败包重试）
#
# NAS 直连 GitHub 不通：下载自动尝试 ghfast.top 镜像前缀。来源与哈希清单
# 核对自 2026-11-21 构建（release-20261121T004630）实际入库文件。
set -eu

DIR="${1:-vendor/gpu}"
VERIFY_ONLY=0
ONLY=""
[ "${2:-}" = "--verify-only" ] && VERIFY_ONLY=1
[ "${2:-}" = "--only" ] && ONLY="${3:-}"
[ "${3:-}" = "--only" ] && ONLY="${4:-}"

# 文件名|sha256|来源 URL（URL 中 %2B 为 "+" 转义）
ENTRIES='intel-opencl-icd_26.35.39758.10-0_amd64.deb|61712caaddeba3d38e4f79e2a0fb23fea25596ca2d72c3144c6eea2331ec4301|https://github.com/intel/compute-runtime/releases/download/26.35.39758.10/intel-opencl-icd_26.35.39758.10-0_amd64.deb
libze-intel-gpu1_26.35.39758.10-0_amd64.deb|c19a641b953d55aebbf1d51bec364a84bf629f985e02fbbe6dc70224c0e88470|https://github.com/intel/compute-runtime/releases/download/26.35.39758.10/libze-intel-gpu1_26.35.39758.10-0_amd64.deb
libigdgmm12_22.10.0_amd64.deb|6031a63d6e8a12ce61c14efc15f2c8e727061286e3820b8594e6d00615e04d54|https://github.com/intel/compute-runtime/releases/download/26.35.39758.10/libigdgmm12_22.10.0_amd64.deb
intel-igc-core-2_2.41.5+22716_amd64.deb|0a6e64a663ae65a0fa02d6912ae3b6b37cf85b90c21cc423fd9fef70aaf4f628|https://github.com/intel/intel-graphics-compiler/releases/download/v2.41.5/intel-igc-core-2_2.41.5%2B22716_amd64.deb
intel-igc-opencl-2_2.41.5+22716_amd64.deb|779e1b9e88098eb25711e9a8f67c2752665bad22f134aa40ed5649f6e1b87058|https://github.com/intel/intel-graphics-compiler/releases/download/v2.41.5/intel-igc-opencl-2_2.41.5%2B22716_amd64.deb'

fetch() {
    # fetch <url> <输出路径>：curl 优先，wget 兜底；失败返回非 0
    if command -v curl >/dev/null 2>&1; then
        curl -fSL --connect-timeout 15 -o "$2" "$1"
    elif command -v wget >/dev/null 2>&1; then
        wget -q --timeout=15 -O "$2" "$1"
    else
        echo "错误：需要 curl 或 wget" >&2
        return 1
    fi
}

verify() {
    # verify <文件> <期望 sha256>：兼容无 sha256sum 的环境（certutil 兜底）
    if command -v sha256sum >/dev/null 2>&1; then
        echo "$2  $1" | sha256sum -c - >/dev/null
    elif command -v certutil >/dev/null 2>&1; then
        actual=$(certutil -hashfile "$1" SHA256 | sed -n '2p' | tr -d ' ')
        [ "$actual" = "$2" ]
    else
        echo "错误：需要 sha256sum 或 certutil" >&2
        return 1
    fi
}

mkdir -p "$DIR"
fail=0
# 用 here-doc 而非管道喂行：管道会让 while 落在子 shell，fail 标志传不回来
while IFS='|' read -r name sum url; do
    [ -n "$name" ] || continue
    if [ -n "$ONLY" ]; then
        case "$name" in *"$ONLY"*) ;; *) continue ;; esac
    fi
    path="$DIR/$name"
    if [ -f "$path" ]; then
        if verify "$path" "$sum"; then
            echo "OK      $name"
        else
            echo "FAIL    $name（sha256 不匹配，删除后重跑可重新下载）"
            fail=1
        fi
        continue
    fi
    if [ "$VERIFY_ONLY" = 1 ]; then
        echo "MISS    $name（--verify-only 模式不下载）"
        fail=1
        continue
    fi
    echo "下载 $name ..."
    if fetch "$url" "$path" || fetch "https://ghfast.top/$url" "$path"; then
        if verify "$path" "$sum"; then
            echo "OK      $name"
        else
            echo "FAIL    $name（下载后 sha256 不匹配）"
            rm -f "$path"
            fail=1
        fi
    else
        echo "FAIL    $name（下载失败：直连与 ghfast.top 镜像均不可达）"
        rm -f "$path"
        fail=1
    fi
done <<EOF
$ENTRIES
EOF

exit $fail
