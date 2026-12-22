#!/bin/bash
# Build/test isolated code; preserve the live project's config, compose and data.
#
# 两阶段模式（release.py 驱动）：
#   --validate  备份旧镜像 → 构建候选 → 隔离测试 → 配置/模型校验 → DB 预检，
#               并把 TS/CANDIDATE/OLD_IMAGE 写入 $STAGE/release-state.env
#   --switch    读取状态文件 → 候选打 latest → 重建容器 → 健康+冒烟 → 源码同步 → 镜像保留
#               （幂等：被 SSH 中断后可直接重跑，代价仅容器重建的几秒）
# 无参数默认两阶段连跑（服务器手动执行场景）。
# 连接中断典型表现为退出码 137（SIGKILL），重试 --switch 即可续跑。
set -Eeuo pipefail
cd "$(dirname "$0")"
STAGE="$PWD"
PROJECT_DIR="$PWD"
ROLLBACK=""
MODE=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --project-dir) PROJECT_DIR="$2"; shift 2;;
    --rollback) ROLLBACK="${2:-latest}"; shift "$#";;
    --validate) MODE="validate"; shift;;
    --switch) MODE="switch"; shift;;
    *) echo "Unknown argument: $1" >&2; exit 2;;
  esac
done
PROJECT_DIR=$(cd "$PROJECT_DIR" && pwd)
TS=$(date -u +%Y%m%dT%H%M%S)
IMG="tg-tgcollector:latest"
CANDIDATE="tg-tgcollector:release-$TS"
STATE="$STAGE/release-state.env"
WEB="${TG_RELEASE_WEB:-http://127.0.0.1:58231}"
compose() { docker compose --project-directory "$PROJECT_DIR" -f "$PROJECT_DIR/docker-compose.yml" "$@"; }
healthy() {
  for i in $(seq 1 12); do
    if [ "$(docker inspect -f '{{.State.Health.Status}}' tgcollector 2>/dev/null || true)" = healthy ]; then return 0; fi
    sleep 5
  done
  return 1
}
smoke() {
  for path in / /admin/login /gallery /healthz; do
    curl --fail --silent --output /dev/null --max-time 5 "$WEB$path" || return 1
  done
}

validate_phase() {
  compose config -q
  # Back up the RUNNING image before building, not the latest tag after building.
  OLD_IMAGE=$(docker inspect -f '{{.Image}}' tgcollector)
  # 验证容器内存放宽到 768m：隔离测试与 model_check 的 Python 进程 RSS ~500-520MB，
  # 贴着限额会被 cgroup OOM 杀掉（docker run 退出 137，曾连续三次让发布中断）。
  # 这里的 768m 与不给 swap 只影响验证环境；运行时是 mem_limit 1g + memswap_limit 2g，
  # 两个数字的实测依据见 docs/OPERATIONS.md「资源限制与模型」，不要在这儿跟着改。
  VALIDATE_MEM=805306368
  # H-04 之后配置随目录挂载走 $PROJECT_DIR/config/config.yaml；旧单文件布局仍兼容。
  # 必须先确认文件真实存在：Docker 会把缺失的挂载源建成空目录，校验只会留下
  # 一句难懂的 yaml 错误，而不是「配置文件在哪」这个真问题。
  CONFIG_FILE="$PROJECT_DIR/config/config.yaml"
  [ -f "$CONFIG_FILE" ] || CONFIG_FILE="$PROJECT_DIR/config.yaml"
  [ -f "$CONFIG_FILE" ] || { echo "No config.yaml in $PROJECT_DIR (expected config/config.yaml)" >&2; exit 1; }
  docker tag "$OLD_IMAGE" "tg-tgcollector:prev-$TS"
  # GPU 驱动 deb（~112MB）不随发布包上传：从运行目录复制进构建上下文。
  # 这里容错跳过（测试环境无 vendor 目录）；Dockerfile 的 COPY vendor/gpu/*.deb
  # 是硬依赖，vendor 真缺失时构建阶段会明确报错。
  mkdir -p "$STAGE/vendor/gpu"
  cp "$PROJECT_DIR"/vendor/gpu/*.deb "$STAGE/vendor/gpu/" 2>/dev/null || true
  docker build --label "tg.release=$TS" -t "$CANDIDATE" "$STAGE"
  # Candidate environment, no live credentials, data or Telegram sessions.
  # tests/ 的口径护栏要读仓库根工件（config.example.yaml / docker-compose.yml / docs/*.md），
  # 镜像里只有 /app/app：把 stage 顶层的这批文件只读挂进 /app，让镜像门禁与本地读同一份内容。
  # 上传清单在 release.py 的 ROOT_FILES / ROOT_DOC_GLOB，对应关系由
  # tests/test_release_readiness.py 钉住。
  ROOT_MOUNTS=()
  for artifact in "$STAGE"/*; do
    [ -f "$artifact" ] || continue
    case "$(basename "$artifact")" in
      requirements.txt|release.sh|release.py) continue ;;
    esac
    ROOT_MOUNTS+=(-v "$artifact:/app/$(basename "$artifact"):ro")
  done
  # `"$STAGE"/*` 不匹配点文件：两份 ignore 清单要单独挂（tests/test_build_context_ignore.py 读它们）。
  # 上传的 .dockerignore 同时会成为构建上下文的一部分，排除表只涉及凭据/数据/缓存，
  # app、requirements.txt、vendor/ 都不在其中——Dockerfile 的 COPY 源由那条护栏钉住。
  for artifact in "$STAGE"/.gitignore "$STAGE"/.dockerignore; do
    [ -f "$artifact" ] && ROOT_MOUNTS+=(-v "$artifact:/app/$(basename "$artifact"):ro")
  done
  for artifact in "$STAGE"/docs/*.md; do
    [ -f "$artifact" ] && ROOT_MOUNTS+=(-v "$artifact:/app/docs/$(basename "$artifact"):ro")
  done
  # frontend/ 是目录，上面的 `[ -f ]` 循环挂不到它；tests/ 的前端守卫（CSS/导航口径一致性）
  # 直接读 frontend/src，镜像里读不到就会 FileNotFoundError（tests/test_release_readiness.py 钉住）。
  # 注意只读挂载：镜像里的 /app/dist 是构建期产物，不能被 stage 覆盖。
  [ -d "$STAGE/frontend" ] && ROOT_MOUNTS+=(-v "$STAGE/frontend:/app/frontend:ro")
  docker run --rm --network none --read-only --memory "$VALIDATE_MEM" --memory-swap "$VALIDATE_MEM" --cpus 2 --tmpfs /tmp:size=64m \
    -e TG_DATA_DIR=/tmp/tg-test -e TG_CONFIG=/tmp/no-config.yaml \
    -v "$STAGE/tests:/app/tests:ro" -v "$STAGE/release.py:/app/release.py:ro" -v "$STAGE/release.sh:/app/release.sh:ro" \
    "${ROOT_MOUNTS[@]+"${ROOT_MOUNTS[@]}"}" "$CANDIDATE" python -m unittest discover -s tests -q
  # Validate the real config read-only with the new image before changing the service.
  docker run --rm --network none --read-only --tmpfs /tmp \
    -v "$CONFIG_FILE:/tmp/config.yaml:ro" "$CANDIDATE" \
    python -c 'import yaml; c=yaml.safe_load(open("/tmp/config.yaml")); assert isinstance(c,dict) and c'
  # Real models, read-only config/model mounts, no sessions or application database.
  # §20 记的 GPU 盲区由下面的设备探针补，不由这一步补——2026-11-26 实测把结论钉在这儿：
  # 给 model_check 直通 /dev/dri 会让发布门禁必挂（exit 137），判据是**匿名内存高水位**：带设备、
  # 无 JIT 缓存卷时 anon_peak=783 MiB（同期 cgroup memory.peak 2,542 MiB 里大半是可回收页缓存），
  # 已经超过 VALIDATE_MEM=768 MiB——要容纳它就得抬限额或让宿主为一次纯数值验证让位，不值得。
  # CPU 口径的 anon_peak 只有 453–507 MiB，768 MiB 留有约 250 MiB 真实余量；它在 768 MiB 下
  # memory.peak 顶到限额、memory_events.max 累计数千次，那是页缓存被挤的回收抖动
  # （oom_kill=0，768/1024/1536 MiB 三档复跑全部 rc=0），不是「快 OOM 了」。
  # 因此判断这一步能不能加负载要量 anon 高水位（.zwork/probe_gate_mem_anon.py），别看 memory.peak。
  # GPU 数值验证的权威场所是运行中的容器（compose 已直通设备并挂 /data/ov_cache）。
  GPU_FLAGS=()
  if [ -e /dev/dri/renderD128 ]; then
    GPU_FLAGS=(--device /dev/dri/renderD128 --device /dev/dri/card0 --group-add 44 --group-add 105 -e HOME=/tmp)
  fi
  docker run --rm --network none --read-only --memory "$VALIDATE_MEM" --memory-swap "$VALIDATE_MEM" --cpus 2 --tmpfs /tmp:size=64m \
    -v "$CONFIG_FILE:/tmp/config.yaml:ro" -v "$PROJECT_DIR/data/model:/data/model:ro" \
    "$CANDIDATE" python -m app.model_check
  # 探针只问「核显在不在」：不吃内存限额，也不当发布阻塞项（驱动故障该单独排障而不是
  # 卡死一次代码发布）；但结果必须进日志，否则又回到「CPU 通过 = 一切正常」的误读。
  GPU_PROBE=$(docker run --rm --network none --read-only --tmpfs /tmp:size=64m \
    ${GPU_FLAGS[@]+"${GPU_FLAGS[@]}"} --entrypoint python "$CANDIDATE" \
    -c 'from openvino import Core; print(",".join(Core().available_devices))' 2>&1) \
    || GPU_PROBE="probe failed: $(printf '%s' "$GPU_PROBE" | tail -1)"
  echo "model_check devices: ${GPU_PROBE:-empty}"
  # Online backups are durable; migrations execute only on disposable copies.
  mkdir -p "$STAGE/database-backup"
  docker run --rm --network none --read-only --tmpfs /tmp \
    -v "$PROJECT_DIR/data:/snapshot:ro" -v "$STAGE/database-backup:/backup:rw" \
    "$CANDIDATE" python -m app.preflight
  # Keep the validated online snapshot with the normal rotating DB backups.
  mkdir -p "$PROJECT_DIR/data/db-backups"
  cp "$STAGE/database-backup/collector.db" "$PROJECT_DIR/data/db-backups/collector-release-$TS.db"
  # 交接状态：切换阶段（可能由一次新的 SSH 会话执行）从这里读取。
  printf 'TS=%s\nCANDIDATE=%s\nOLD_IMAGE=%s\n' "$TS" "$CANDIDATE" "$OLD_IMAGE" > "$STATE"
}

switch_phase() {
  [ -f "$STATE" ] || { echo "No release-state.env in $STAGE; run --validate first" >&2; exit 1; }
  # shellcheck disable=SC1090
  . "$STATE"
  SWITCHED=0
  recover() {
    code=$?
    trap - ERR
    if [ "$SWITCHED" = 1 ]; then
      echo 'Release failed; restoring the previously running image' >&2
      docker tag "$OLD_IMAGE" "$IMG"
      compose up -d --no-build --force-recreate tgcollector
      healthy && smoke || echo 'Rollback health check failed' >&2
    fi
    exit "$code"
  }
  trap recover ERR
  SWITCHED=1
  docker tag "$CANDIDATE" "$IMG"
  compose up -d --no-build --force-recreate tgcollector
  healthy
  smoke
  [ "$(docker inspect -f '{{.Image}}' tgcollector)" = "$(docker image inspect -f '{{.Id}}' "$CANDIDATE")" ]
  # Keep the source checkout consistent with the image after successful validation.
  if [ "$STAGE" != "$PROJECT_DIR" ]; then
    cp -a "$STAGE/app/." "$PROJECT_DIR/app/"
    cp "$STAGE/Dockerfile" "$STAGE/requirements.txt" "$PROJECT_DIR/"
    # frontend/ 也要回写：下次发布的 collect() 从 $PROJECT_DIR/frontend 收集源码（镜像的
    # fe 阶段据此重建 dist）。不同步的话 NAS 上永远是旧前端，下轮发布又构建出旧界面。
    # 只回写源码 —— node_modules/dist 不在上传清单里，也不该被 stage 覆盖。
    [ -d "$STAGE/frontend" ] && { mkdir -p "$PROJECT_DIR/frontend"; cp -a "$STAGE/frontend/." "$PROJECT_DIR/frontend/"; }
  fi
  printf '%s\n' "$CANDIDATE" > "$STAGE/deployed-image.txt"
  trap - ERR
  echo "Release complete: $CANDIDATE; rollback: tg-tgcollector:prev-$TS"
  python3 "$STAGE/app/release_images.py" --apply || echo 'Image retention failed; inspect old tags manually' >&2
}

if [ -n "$ROLLBACK" ]; then
  if [ "$ROLLBACK" = latest ]; then
    ROLLBACK=$(docker images tg-tgcollector --format '{{.Tag}}' | sort | awk '/^prev-/{last=$0} END{print last}')
    [ -n "$ROLLBACK" ] || { echo 'No previous image'; exit 1; }
    ROLLBACK="tg-tgcollector:$ROLLBACK"
  fi
  docker image inspect "$ROLLBACK" >/dev/null
  docker tag "$ROLLBACK" "$IMG"
  compose up -d --no-build --force-recreate tgcollector
  healthy && smoke
  exit $?
fi

case "$MODE" in
  validate) validate_phase;;
  switch) switch_phase;;
  "")
    validate_phase
    switch_phase
    if [ "$STAGE" != "$PROJECT_DIR" ]; then
      cd "$PROJECT_DIR"
      rm -rf -- "$STAGE"
    fi
    ;;
  *) echo "Unknown mode: $MODE" >&2; exit 2;;
esac
