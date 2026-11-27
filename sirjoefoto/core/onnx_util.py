"""Creazione sessioni ONNX: usa la scheda video (DirectML) se disponibile."""
import onnxruntime as ort

_use_gpu = True


def set_gpu(flag: bool):
    global _use_gpu
    _use_gpu = flag


def providers():
    av = ort.get_available_providers()
    out = []
    if _use_gpu:
        for p in ("CUDAExecutionProvider", "DmlExecutionProvider"):
            if p in av:
                out.append(p)
                break
    out.append("CPUExecutionProvider")
    return out


def session(path):
    so = ort.SessionOptions()
    so.log_severity_level = 3
    prov = providers()
    if "DmlExecutionProvider" in prov:
        so.enable_mem_pattern = False
        so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    try:
        return ort.InferenceSession(str(path), sess_options=so, providers=prov)
    except Exception:
        return ort.InferenceSession(str(path), sess_options=so, providers=["CPUExecutionProvider"])


def device_name():
    p = providers()[0]
    return {"CUDAExecutionProvider": "Scheda video (CUDA)",
            "DmlExecutionProvider": "Scheda video (DirectML)"}.get(p, "Processore (CPU)")
