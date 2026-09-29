"""One model family at a time across web and background worker threads."""
import threading
import gc
import sys

LOCK = threading.RLock()


def trim_memory():
    gc.collect()
    if sys.platform.startswith('linux'):
        import ctypes
        try:
            ctypes.CDLL(None).malloc_trim(0)
        except (AttributeError, OSError):
            pass


def select(family):
    """Caller holds LOCK; release the other family's resident models."""
    if family == 'clip':
        from .ocr_runtime import CLIENT
        if CLIENT.stop():
            trim_memory()
    elif family == 'ocr':
        from . import ai_classify, nude_detect
        clip = ai_classify.release_idle_model(0)
        nude = nude_detect.release_model()
        if clip or nude:
            trim_memory()


def release_idle():
    if not LOCK.acquire(blocking=False):
        return
    try:
        from . import ai_classify, nude_detect
        from .ocr_runtime import CLIENT
        if ai_classify.release_idle_model():
            nude_detect.release_model()
            trim_memory()
        CLIENT.release_idle()
    finally:
        LOCK.release()


def release_all():
    if not LOCK.acquire(blocking=False):
        return False
    try:
        from .ocr_runtime import CLIENT
        CLIENT.stop()
        select('ocr')
        return True
    finally:
        LOCK.release()
