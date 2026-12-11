"""Docket evaluation dataset generator, metrics, baselines, and benchmark CLI package."""

from eval.dataset import (
    SCENARIO_CATEGORIES,
    EvalClaimInput,
    EvalDatasetBundle,
    EvalDatasetCase,
    EvalPolicyChunkFixture,
    EvalPolicyFixture,
    EvalRuleFixture,
    generate_dataset_v1,
)

__all__ = [
    "SCENARIO_CATEGORIES",
    "EvalClaimInput",
    "EvalDatasetBundle",
    "EvalDatasetCase",
    "EvalPolicyChunkFixture",
    "EvalPolicyFixture",
    "EvalRuleFixture",
    "generate_dataset_v1",
]
