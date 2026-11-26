"""Read-only model smoke check, run in a resource-limited release container."""
import argparse
import json
from pathlib import Path
import tempfile


def check(config_path, reserve_mib=64):
    import yaml
    from PIL import Image, ImageDraw, ImageFont
    from . import ai_classify as ai, model_runtime
    from .ocr_runtime import CLIENT
    from .junk_detect import detect_text
    from .runtime_utils import anon_memory_bytes, current_memory_bytes
    cfg = (yaml.safe_load(Path(config_path).read_text(encoding='utf-8')) or {}).get('ai_classify') or {}
    # Reserve resident memory for the collector/web runtime absent from this test process.
    reserve = bytearray(reserve_mib * 1024 * 1024)
    results = []
    with tempfile.TemporaryDirectory(prefix='model-check-') as directory:
        path = str(Path(directory) / 'sample.png')
        sample = Image.new('RGB', (640, 480), 'white')
        draw = ImageDraw.Draw(sample)
        draw.multiline_text((20,20), 'TG image test 123\nOCR recovery check\nMemory budget text sample',
                            font=ImageFont.load_default(size=24), fill='black', spacing=20)
        sample.save(path)
        sample.close()
        try:
            for stage in ('clip', 'ocr', 'clip', 'text'):
                if stage == 'clip':
                    if not ai.clip_model_configured(cfg):
                        results.append({'stage': stage, 'state': 'not_configured'})
                        continue
                    output = ai.clip_analyze(path, cfg)
                    if not output.get('ok'):
                        raise RuntimeError(output.get('error') or 'CLIP failed')
                    nude = cfg.get('nudenet') or {}
                    if nude.get('enabled'):
                        from .nude_detect import _get_session
                        # The optional detector normally suppresses failures; check its runtime explicitly.
                        import numpy as np
                        session = _get_session(nude.get('model_path') or '/data/model/320n.onnx')
                        session.run(None, {'images': np.zeros((1,3,320,320), dtype=np.float32)})
                        del session
                elif stage == 'ocr':
                    detect_text(path, strict=True)
                else:
                    model = cfg.get('model') or {}
                    encoder = model.get('text_encoder')
                    if not encoder:
                        results.append({'stage': stage, 'state': 'not_configured'})
                        continue
                    with model_runtime.LOCK:
                        model_runtime.select('ocr')
                        CLIENT.stop()
                        import numpy as np
                        session = ai._create_onnx_session(encoder)
                        inputs = {}
                        for item in session.get_inputs():
                            shape = [n if isinstance(n, int) and n > 0 else
                                     (1 if i == 0 else int(model.get('text_context_length') or 52))
                                     for i, n in enumerate(item.shape)]
                            inputs[item.name] = np.ones(shape, dtype=np.int64)
                        if not all(np.isfinite(value).all() for value in session.run(None, inputs)):
                            raise RuntimeError('text encoder returned invalid values')
                        del session
                        model_runtime.trim_memory()
                peak_file = Path('/sys/fs/cgroup/memory.peak')
                peak = int(peak_file.read_text()) if peak_file.exists() else None
                results.append({'stage': stage, 'state': 'ok', 'memory_bytes': current_memory_bytes(),
                                'anon_bytes': anon_memory_bytes(), 'cgroup_peak_bytes': peak})
                print(json.dumps(results[-1]), flush=True)
        finally:
            with model_runtime.LOCK:
                CLIENT.stop()
                model_runtime.select('ocr')
    events_file = Path('/sys/fs/cgroup/memory.events')
    events = dict(line.split() for line in events_file.read_text().splitlines()) if events_file.exists() else {}
    if int(events.get('oom_kill', 0)):
        raise RuntimeError('model acceptance triggered OOM kill')
    return {'ok': True, 'reserve_mib': len(reserve)//1048576, 'stages': results, 'memory_events': events}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', default='/tmp/config.yaml')
    args = parser.parse_args()
    print(json.dumps(check(args.config)))
