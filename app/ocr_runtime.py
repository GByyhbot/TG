"""Persistent OCR child process, with an enforceable request deadline."""
import atexit
import json
import queue
import subprocess
import sys
import threading
import time


class EngineUnavailable(RuntimeError):
    pass


def _read_responses(stream, replies):
    try:
        for line in stream:
            replies.put_nowait(line)
    except (OSError, ValueError, queue.Full):
        pass
    finally:
        try:
            replies.put_nowait(None)
        except queue.Full:
            pass


class OCRClient:
    def __init__(self, command=None):
        self.command = command or [sys.executable, '-u', '-m', 'app.ocr_worker']
        self.process = None
        self.last_used = 0.0
        self.lock = threading.RLock()

    def stop(self):
        with self.lock:
            process, self.process = self.process, None
            if process is None:
                return False
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=2)
            process.stdin.close()
            self.reader.join(timeout=2)
            process.stdout.close()
            return True

    def release_idle(self, seconds=60):
        with self.lock:
            if time.monotonic() - self.last_used >= seconds:
                self.stop()

    def request(self, path=None, timeout=30):
        with self.lock:
            if self.process is None or self.process.poll() is not None:
                self.stop()
                self.replies = queue.Queue(maxsize=2)
                self.process = subprocess.Popen(
                    self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL, text=True, encoding='utf-8',
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                )
                self.reader = threading.Thread(target=_read_responses,
                    args=(self.process.stdout, self.replies), daemon=True)
                self.reader.start()
            try:
                self.process.stdin.write(json.dumps({'path': str(path) if path is not None else None}) + '\n')
                self.process.stdin.flush()
                line = self.replies.get(timeout=timeout)
                if line is None:
                    raise EngineUnavailable('OCR 子进程退出，请检查内存与模型')
                response = json.loads(line)
                if response.get('error'):
                    raise EngineUnavailable(response['error'])
                return response['result']
            except queue.Empty as exc:
                self.stop()
                raise EngineUnavailable('OCR 超时，已终止子进程并保留未完成图片，可重新扫描') from exc
            except (OSError, ValueError, KeyError, EngineUnavailable) as exc:
                self.stop()
                raise EngineUnavailable(str(exc)) from exc
            finally:
                self.last_used = time.monotonic()


CLIENT = OCRClient()
atexit.register(CLIENT.stop)
