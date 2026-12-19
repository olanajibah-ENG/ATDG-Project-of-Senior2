"""First-parent baseline lookup. Only committed, complete snapshots are eligible."""
from django.conf import settings

from core_upm.models.affected import PublicationManifest, ScmVersionBinding


def resolve_baseline(github, binding, head, previous_head="", force_push=False):
    candidates = {
        item.commit_sha: item.version_number
        for item in PublicationManifest.objects.filter(
            project=binding.project, operation__attempt__run__binding=binding,
            baseline_eligible=True, snapshot_id__isnull=False,
        ).exclude(commit_sha=head)
    }
    known = {mapping.commit_sha: mapping.version_number for mapping in ScmVersionBinding.objects.filter(
        project=binding.project, source_ready=True, analysis_ready=True
    )}
    verified = {sha: version for sha, version in candidates.items() if known.get(sha) == version}
    result = {"base_commit": None, "base_version": None, "baseline_available": False,
              "ancestry_verified": True, "compare_complete": False, "force_push": force_push, "files": [], "ancestry_versions": [known[head]] if head in known else []}
    if not (set(known) - {head}) and not previous_head:
        return result
    seen = {head}
    cursor = head
    previous_seen = previous_head in ("", head)
    reached_root = False
    try:
        for _ in range(settings.F4_BASELINE_MAX_ANCESTORS):
            parent = github.get_first_parent(binding.repository.repo_url, cursor)
            if parent is None:
                reached_root = True
                break
            if parent in seen:
                raise ValueError("Invalid commit ancestry cycle")
            seen.add(parent)
            cursor = parent
            previous_seen = previous_seen or parent == previous_head
            if parent in known:
                result["ancestry_versions"].append(known[parent])
            if parent in verified and not result["baseline_available"]:
                result.update(base_commit=parent, base_version=verified[parent], baseline_available=True)
            if previous_seen and set(known) <= seen:
                break
        if not previous_seen:
            result["force_push"] = result["force_push"] or reached_root
            if not reached_root:
                result["ancestry_verified"] = False
        if result["baseline_available"]:
            compare = github.get_affected_compare(binding.repository.repo_url, result["base_commit"], head)
            result["files"] = compare["files"]
            result["compare_complete"] = compare["complete"]
            result["ancestry_verified"] = result["ancestry_verified"] and compare["merge_base_commit"] == result["base_commit"]
    except Exception:
        result["ancestry_verified"] = False
        result["compare_complete"] = False
    return result
