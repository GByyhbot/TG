"""No application, credentials or database initialization in the OCR child."""
import contextlib
import json
import sys


def load_engine():
    """ONNXRUNTIME 而非 OpenVINO：旧 512MiB 额度下的历史实测，OV 峰值 ~510MB
    （与图片尺寸无关的运行时地板 ~460MB），叠加主进程必触发 memcg OOM
    （2026-11-20 两次击杀垃圾图扫描子进程）；ORT@1280 峰值 362MB，
    检出框数与 OV 完全一致，代价是单图推理慢 ~2.5 倍（仅后台扫描感知）。
    当前容器额度以 docker-compose.yml 的 mem_limit 为准，结论仍沿用 ORT。"""
    # 线程收敛：ORT intra 已固定 2，这里同步约束 OpenCV 预处理线程（默认按可见核数，
    # 宿主 4 核时会抢主进程配额）与 OpenMP（rapidocr/onnxruntime 依赖链）。
    import os
    os.environ.setdefault('OMP_NUM_THREADS', '2')
    from rapidocr import RapidOCR, EngineType
    try:
        import cv2
        cv2.setNumThreads(2)
    except Exception:
        pass
    return RapidOCR(params={
        'Det.engine_type': EngineType.ONNXRUNTIME,
        'Cls.engine_type': EngineType.ONNXRUNTIME,
        'Rec.engine_type': EngineType.ONNXRUNTIME,
        'EngineConfig.onnxruntime.intra_op_num_threads': 2,
        'EngineConfig.onnxruntime.inter_op_num_threads': 1,
        'Global.log_level': 'error',
    })


def detect(engine, path):
    import numpy as np
    from PIL import Image
    with Image.open(path) as original:
        original.draft('RGB', (1280, 1280))
        img = original.convert('RGB')
    try:
        img.thumbnail((1280, 1280))
        width, height = img.size
        result = engine(np.asarray(img))
        if result is None or not result.txts:
            return [0, 0.0, []]
        area, texts = 0.0, []
        for box, text in zip(result.boxes, result.txts):
            points = np.asarray(box, dtype=np.float32)
            area += max(0.0, float(points[:, 0].max()-points[:, 0].min())) * max(0.0, float(points[:, 1].max()-points[:, 1].min()))
            if text:
                texts.append(str(text)[:20])
        return [len(result.boxes), area / max(1, width * height), texts]
    finally:
        img.close()


def main():
    engine = None
    for line in sys.stdin:
        try:
            request = json.loads(line)
            with contextlib.redirect_stdout(sys.stderr):
                if engine is None:
                    engine = load_engine()
                result = True if request['path'] is None else detect(engine, request['path'])
            response = {'result': result}
        except Exception as exc:
            response = {'error': f'OCR {type(exc).__name__}: {exc}'[:500]}
        print(json.dumps(response, ensure_ascii=True), flush=True)


if __name__ == '__main__':
    main()
