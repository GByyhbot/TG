"""停机闸门（批次 7）：收到信号 → 停止接单 → 等在途收尾 → 退出。

单独成模块是为了能真测：`import app.main` 会 `ensure_dirs()` + `load_config()`，
在开发机上直接 FileNotFoundError，历史上只能靠 AST 抽取 + exec 测它的内部函数
（IMPROVEMENT_PLAN 批次 7 的 T-04）。本模块只依赖 asyncio 原语，测试用真锁、真任务、
真信号跑同一段代码，`app/main.py` 负责把 NAMED_TASKS / HEAVY_TASK_LOCK / CLIENT 接进来。

信号链路的实测背景（2026-11-26）：compose 开了 `init: true`，docker-init 会把 SIGTERM
转给主线程；而 uvicorn 跑在后台线程（`app/webapi.py` 的 start_webapi，它的
capture_signals 只在主线程安装）、telethon 1.45 的 run_until_disconnected 也不挂处理器，
于是主线程仍是 SIG_DFL → 进程 0.643s 就以 143 退出，finally 里的清理一行都没跑到。
"""
from __future__ import annotations

import asyncio
import logging
import signal

log = logging.getLogger("tg.shutdown")

# 等在途重任务释放锁的上限。必须明显小于 docker-compose.yml 的 `stop_grace_period: 30s`：
# 超过它就不是我们在收尾，而是 Docker 直接 SIGKILL（退出码 137），后面每一步都不算数。
# 12s 的余量依据见 docs/OPERATIONS.md「停机收尾」。
DRAIN_SECONDS = 12

# 容器编排停服用 SIGTERM；SIGINT 一并接住，便于 `docker attach` / 前台调试。
SIGNALS = ("SIGTERM", "SIGINT")


class ShutdownGate:
    """一个事件 + 四件与它配套的事：接单拒收、通知在途、等锁释放、替代主循环阻塞。"""

    def __init__(self, drain_seconds=DRAIN_SECONDS):
        self.drain_seconds = int(drain_seconds)
        self.event = asyncio.Event()
        self.reason = ""

    def requested(self) -> bool:
        return self.event.is_set()

    def begin(self, reason="", job_names=(), cancel_job=None, disconnect=None, loop=None):
        """置位并通知在途任务。重入（第二次 SIGTERM）返回 False 且不做任何事。

        只通知不等待：信号回调可能连按，回调里阻塞事件循环会把收尾拖成长尾。
        等待在 `drain()` 里做。
        """
        if self.requested():
            return False
        self.reason = reason or ""
        self.event.set()
        log.info("开始优雅停机%s：停止接单，等待在途后台任务收尾（最多 %ds）",
                 "（%s）" % reason if reason else "", self.drain_seconds)
        if cancel_job is not None:
            for name in list(job_names or ()):
                try:
                    cancel_job(name)
                except Exception:
                    # 一个任务取消失败不能连累其余任务，否则停机只收一半。
                    log.warning("停机时取消后台任务失败：%s", name, exc_info=True)
        if disconnect is not None and loop is not None:
            self.schedule(loop, disconnect)
        return True

    @staticmethod
    def schedule(loop, factory):
        """在同步回调里发起异步动作，并把异常吃掉——否则它会悬在未取的 future 上。"""
        try:
            asyncio.run_coroutine_threadsafe(_call_quietly(factory), loop)
        except Exception:
            log.warning("停机时发起异步收尾失败", exc_info=True)

    def reject(self, jobs, label, persist=None, stamp=None,
               detail="容器正在停机，未接受新任务"):
        """停机期间的新任务处置：写 cancelled 状态、落盘、返回 True 表示已拒收。

        未置位时返回 False 且不改任何状态，所以调用点可以直接把它当条件用。
        """
        if not self.requested():
            return False
        if label is not None and jobs is not None:
            jobs[label] = {
                "label": label,
                "state": "cancelled",
                "detail": detail,
                "time": stamp() if stamp is not None else "",
            }
        if persist is not None:
            persist()
        return True

    def install(self, loop, signals=SIGNALS):
        """把 SIGTERM/SIGINT 接到 begin，返回真正接管的信号名列表。

        posix 走 `loop.add_signal_handler`（回调在事件循环里跑，可以安全发起协程）；
        Windows 的 ProactorEventLoop 不支持它，回退 `signal.signal`。两条路径都要留住，
        否则本地与镜像各测一半。
        """
        handled = []
        for name in signals:
            sig = getattr(signal, name, None)
            if sig is None:
                continue
            try:
                loop.add_signal_handler(sig, self.begin, name)
            except (NotImplementedError, RuntimeError, ValueError):
                try:
                    signal.signal(sig, lambda _num, _frame, _name=name: self.begin(_name))
                except (ValueError, OSError, RuntimeError):
                    # 非主线程装不了处理器：宁可继续跑，也不要因为装处理器而启动失败。
                    log.warning("无法为 %s 安装停机处理器（不在主线程或平台不支持）", name)
                    continue
            handled.append(name)
        if handled:
            log.info("优雅停机处理器已安装：%s（收尾上限 %ds）",
                     "/".join(handled), self.drain_seconds)
        else:
            log.warning("没有接住任何停机信号，容器停止时仍是默认处置")
        return handled

    async def drain(self, lock, timeout=None):
        """等 `lock` 释放，让持锁任务的收尾跑完；返回 idle / drained / timeout。

        传进来的通常是 `HEAVY_TASK_LOCK`：M-03 之后重任务的 `to_thread` 被 shield 住、
        锁释放即代表线程真跑完，所以「等这把锁」就是「等在途写盘」，不必另设登记表。
        """
        if not lock.locked():
            return "idle"
        limit = self.drain_seconds if timeout is None else timeout
        log.info("等待在途任务释放锁（最多 %ds）", limit)
        try:
            await asyncio.wait_for(lock.acquire(), limit)
        except (asyncio.TimeoutError, TimeoutError):
            log.warning("等了 %ds 在途任务仍未收尾，继续停机（该任务下次启动会被标为 interrupted）",
                        limit)
            return "timeout"
        lock.release()
        log.info("在途任务已收尾")
        return "drained"

    async def until_stopped(self, primary):
        """等 `primary` 结束或停机置位，谁先到都返回；`primary` 的异常照旧抛出。

        主连接断开与收到信号是两条独立的线：只等前者的话，网络卡住时
        `CLIENT.disconnect()` 也唤不醒它，最后仍然会被 SIGKILL。
        """
        task = asyncio.ensure_future(primary)
        waiter = asyncio.ensure_future(self.event.wait())
        try:
            done, _pending = await asyncio.wait(
                {task, waiter}, return_when=asyncio.FIRST_COMPLETED)
            if task in done and not task.cancelled():
                error = task.exception()
                if error is not None:
                    raise error
        finally:
            for item in (task, waiter):
                if not item.done():
                    item.cancel()
            await asyncio.gather(task, waiter, return_exceptions=True)


async def _call_quietly(factory):
    try:
        awaitable = factory()
        if asyncio.iscoroutine(awaitable) or isinstance(awaitable, asyncio.Future):
            await awaitable
    except Exception:
        log.debug("停机回调失败（忽略）", exc_info=True)
