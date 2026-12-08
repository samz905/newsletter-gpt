"""Quality gate: compare saved eval results against the floors in config.GATE."""
import json

from .. import config
from . import NAMES


def _floor(out, name, label, value, floor, higher_is_better=True):
    ok = value >= floor if higher_is_better else value <= floor
    if not ok:
        sign = ">=" if higher_is_better else "<="
        out.append(f"{name}: {label} {value:.3f}, needs {sign} {floor}")


def failures(results: dict) -> list[str]:
    """One message per broken floor. `results` maps eval name to its saved JSON."""
    g, out = config.GATE, []
    out += [f"{n}: not run" for n in NAMES if n not in results]
    if d := results.get("detection"):
        prod = next((m for m in d["models"] if m["model"] == config.EXTRACT_MODEL), None)
        if prod is None:
            out.append(f"detection: no results for production model {config.EXTRACT_MODEL}")
        else:
            _floor(out, "detection", "f1", prod["f1"], g["detection_f1"])
            _floor(out, "detection", "quote_verbatim_rate", prod["quote_verbatim_rate"], g["quote_verbatim_rate"])
    if r := results.get("extraction_faithfulness"):
        _floor(out, "extraction_faithfulness", "unsupported_rate", r["unsupported_rate"],
               g["max_extraction_unsupported"], higher_is_better=False)
    if r := results.get("digest_faithfulness"):
        _floor(out, "digest_faithfulness", "unsupported_rate", r["unsupported_rate"],
               g["max_digest_unsupported"], higher_is_better=False)
    if r := results.get("judge_validity"):
        _floor(out, "judge_validity", "planted_caught", r["planted_caught"], g["judge_catch_rate"])
    if r := results.get("retrieval"):
        _floor(out, "retrieval", "hybrid hit@k", r["methods"]["hybrid"]["hit@k"], g["retrieval_hit_at_k"])
    if r := results.get("clustering"):
        if abs(r["chosen"] - config.CLUSTER_THRESHOLD) > 1e-9:
            out.append(f"clustering: eval chose {r['chosen']:.2f} but CLUSTER_THRESHOLD is {config.CLUSTER_THRESHOLD:.2f}")
    return out


def load() -> dict:
    return {n: json.loads(p.read_text()) for n in NAMES
            if (p := config.EVAL_RESULTS_DIR / f"{n}.json").exists()}
