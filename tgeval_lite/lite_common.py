"""Shared helpers for the TestGenEvalLite hand-off pipeline.

The docker image name is derived by the official harness
(swebench_docker/run_docker.py at the pinned commit) from repo + version +
instance_id; the plan job cannot import the harness, so the same rule is
replicated here. Only scikit-learn uses per-instance images at that commit.
"""
NAMESPACE = "kdjain"
INSTANCE_IMAGE_REPOS = {"scikit-learn/scikit-learn"}


def harness_image(repo, version, instance_id):
    repo_name = repo.replace("/", "_")
    if repo in INSTANCE_IMAGE_REPOS:
        return f"{NAMESPACE}/swe-bench-{repo_name}-instance:{instance_id}"
    return f"{NAMESPACE}/swe-bench-{repo_name}-testbed:{version}"
