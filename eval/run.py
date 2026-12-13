"""CLI entry point for Docket benchmark evaluation & CI regression gate (`python -m eval.run`)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from eval.real_dataset import run_capstone_real_benchmark
from eval.runner import check_ci_regression_gate, run_benchmark_evaluation

_DEFAULT_CI_BASELINE = Path(__file__).resolve().parent / "baseline_ci_small.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Docket AI expense-audit benchmark suite.")
    parser.add_argument("--dataset", default="v1", help="Dataset version label (default: v1)")
    parser.add_argument("--count", type=int, default=None, help="Override dataset claim count")
    parser.add_argument("--seed", type=int, default=42, help="Deterministic dataset seed")
    parser.add_argument(
        "--ci-small", action="store_true", help="Run fast 24-claim CI subset with regression gate"
    )
    parser.add_argument(
        "--baseline-json",
        default=str(_DEFAULT_CI_BASELINE),
        help="Baseline JSON used for --ci-small regression check",
    )
    parser.add_argument("--out", default="", help="Optional path to write JSON evaluation output")
    parser.add_argument("--md-out", default="", help="Optional path to write Markdown report summary")
    parser.add_argument(
        "--write-baseline", action="store_true", help="Write --ci-small output as new baseline"
    )
    args = parser.parse_args(argv)

    if args.dataset == "capstone-real":
        real_report = run_capstone_real_benchmark()
        if args.out:
            out_path = Path(args.out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(real_report.model_dump_json(indent=2), encoding="utf-8")
        if args.md_out:
            md_path = Path(args.md_out)
            md_path.parent.mkdir(parents=True, exist_ok=True)
            md_path.write_text(real_report.markdown_summary, encoding="utf-8")
        sys.stdout.write(real_report.markdown_summary)
        return 0

    case_count = args.count if args.count is not None else (24 if args.ci_small else 204)
    dataset_name = f"docket_synthetic_{args.dataset}" + ("_ci_small" if args.ci_small else "")
    report = run_benchmark_evaluation(
        count=case_count,
        seed=args.seed,
        dataset_name=dataset_name,
        include_chaos_probe=True,
    )

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")

    if args.md_out:
        md_path = Path(args.md_out)
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(report.markdown_summary, encoding="utf-8")

    if args.write_baseline:
        base_path = Path(args.baseline_json)
        base_path.parent.mkdir(parents=True, exist_ok=True)
        snapshot = report.model_copy(update={"case_results": []})
        base_path.write_text(snapshot.model_dump_json(indent=2), encoding="utf-8")

    sys.stdout.write(report.markdown_summary)

    if args.ci_small and not args.write_baseline:
        regressions = check_ci_regression_gate(
            report,
            baseline_path=Path(args.baseline_json),
            max_drop=0.02,
        )
        if regressions:
            sys.stderr.write("CI regression gate FAILED:\n" + "\n".join(f"- {r}" for r in regressions) + "\n")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
