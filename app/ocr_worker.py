"""No application, credentials or database initialization in the OCR child."""
import contextlib
import json
import sys


def load_engine():
    from rapidocr import RapidOCR, EngineType
    return RapidOCR(params={
        'Det.engine_type': EngineType.OPENVINO,
        'Cls.engine_type': EngineType.OPENVINO,
        'Rec.engine_type': EngineType.OPENVINO,
        'EngineConfig.openvino.inference_num_threads': 2,
        'EngineConfig.openvino.num_streams': 1,
        'Global.log_level': 'error',
    })


def detect(engine, path):
    import numpy as np
    from PIL import Image
    with Image.open(path) as original:
        original.draft('RGB', (1600, 1600))
        img = original.convert('RGB')
    try:
        img.thumbnail((1600, 1600))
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
