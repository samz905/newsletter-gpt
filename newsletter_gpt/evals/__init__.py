"""Eval registry. Each eval writes eval_results/<name>.json; the report renders them all."""
import importlib

NAMES = ["detection", "extraction_faithfulness", "clustering", "digest_faithfulness", "judge_validity", "retrieval"]


def run(conn, llm, name: str = "all"):
    from . import report
    for n in (NAMES if name == "all" else [name]):
        print(f"== eval: {n}")
        importlib.import_module(f".{n}", __name__).run(conn, llm)
    report.write()
