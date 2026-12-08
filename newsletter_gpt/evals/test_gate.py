import copy

from .. import config
from .gate import failures

PASSING = {
    "detection": {"models": [{"model": config.EXTRACT_MODEL, "f1": 0.9, "quote_verbatim_rate": 0.94}]},
    "extraction_faithfulness": {"unsupported_rate": 0.0},
    "digest_faithfulness": {"unsupported_rate": 0.0},
    "judge_validity": {"planted_caught": 0.8},
    "clustering": {"chosen": config.CLUSTER_THRESHOLD,
                   "by_threshold": {f"{config.CLUSTER_THRESHOLD:.2f}": {"precision": 0.94}}},
    "retrieval": {"methods": {"hybrid": {"hit@k": 1.0}}},
}


def test_passing_results_have_no_failures():
    assert failures(PASSING) == []


def test_each_regression_is_reported():
    r = copy.deepcopy(PASSING)
    r["detection"]["models"][0]["f1"] = 0.5
    r["digest_faithfulness"]["unsupported_rate"] = 0.2
    r["retrieval"]["methods"]["hybrid"]["hit@k"] = 0.5
    out = failures(r)
    assert len(out) == 3
    assert any("detection" in f and "f1" in f for f in out)


def test_missing_eval_and_missing_model_fail():
    r = copy.deepcopy(PASSING)
    del r["judge_validity"]
    r["detection"]["models"] = [{"model": "other", "f1": 1.0, "quote_verbatim_rate": 1.0}]
    out = failures(r)
    assert any("judge_validity" in f and "not run" in f for f in out)
    assert any(config.EXTRACT_MODEL in f for f in out)


def test_stale_cluster_threshold_fails():
    r = copy.deepcopy(PASSING)
    r["clustering"]["chosen"] = 0.65
    assert any("CLUSTER_THRESHOLD" in f for f in failures(r))
