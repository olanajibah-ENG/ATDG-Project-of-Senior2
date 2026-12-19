"""
github_service.py  ← تعديل: إصلاح _parse_repo_url
=================
التغيير الوحيد: _parse_repo_url الآن يحذف .git من آخر اسم الـ repo
لأن GitHub يقبل الـ URL بصيغتين:
    https://github.com/user/repo
    https://github.com/user/repo.git   ← نفس الـ repo لكن كان يسبب 404
"""

import logging
import base64
import os
from pathlib import PurePosixPath
from typing import List, Tuple, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

logger = logging.getLogger(__name__)

EXTENSION_MAP = {
    '.py':    'python',
    '.java':  'java',
    '.js':    'javascript',
    '.ts':    'typescript',
    '.cpp':   'cpp',
    '.c':     'c',
    '.h':     'c',
    '.hpp':   'cpp',
    '.cs':    'csharp',
    '.php':   'php',
    '.rb':    'ruby',
    '.go':    'go',
    '.rs':    'rust',
    '.swift': 'swift',
    '.kt':    'kotlin',
    '.scala': 'scala',
    '.html':  'html',
    '.css':   'css',
    '.sql':   'sql',
    '.sh':    'shell',
    '.json':  'json',
    '.xml':   'xml',
    '.yaml':  'yaml',
    '.yml':   'yaml',
    '.md':    'markdown',
    '.txt':   'text',
}

IGNORED_DIRS = (
    'node_modules/', '.git/', '__pycache__/',
    '.vscode/', '.idea/', 'venv/', 'env/',
    'dist/', 'build/', '.pytest_cache/',
)

IGNORED_EXTENSIONS = (
    '.pyc', '.pyo', '.pyd',
    '.jpg', '.jpeg', '.png', '.gif', '.bmp',
    '.mp3', '.wav', '.mp4', '.avi',
    '.zip', '.tar', '.gz', '.rar',
    '.exe', '.dll', '.so', '.dylib',
)

MAX_FILE_SIZE = 500 * 1024  # 500 KB

# The internal AI source endpoint stores these code files and Python support files.
# Keep this scope aligned with core_ai.views.folder_upload.SUPPORTED_EXTENSIONS.
F4_SOURCE_EXTENSIONS = frozenset({'.py', '.js', '.ts', '.tsx', '.java', '.cs', '.cpp', '.c',
                                  '.go', '.rb', '.php', '.kt', '.rs'})


class GitHubService:

    def __init__(self, token: Optional[str] = None):
        self.token = token
        self.session = requests.Session()
        if self.token:
            self.session.headers.update({'Authorization': f'token {self.token}'})
        self.session.headers.update({
            'Accept': 'application/vnd.github.v3+json',
            'User-Agent': 'Code-Analyzer-App/1.0',
        })

    # ── دالة مساعدة ──────────────────────────────────────────────────────────
    def _parse_repo_url(self, repo_url: str) -> Tuple[str, str]:
        """
        يحلّل repo_url ويرجع (owner, repo).
        يدعم:
            https://github.com/user/repo
            https://github.com/user/repo.git   ← يحذف .git تلقائياً
        """
        clean = repo_url.strip().rstrip('/')
        # إزالة .git من الآخر لو موجود
        if clean.endswith('.git'):
            clean = clean[:-4]
        clean = clean.replace('https://github.com/', '')
        parts = clean.split('/')
        if len(parts) < 2:
            raise ValueError(f"Invalid GitHub repo URL: {repo_url}")
        owner = parts[0]
        repo  = parts[1]
        return owner, repo

    # ── 1. آخر commit SHA ────────────────────────────────────────────────────
    def get_latest_commit_sha(self, repo_url: str, branch: str = 'main') -> str:
        owner, repo = self._parse_repo_url(repo_url)
        url = f'https://api.github.com/repos/{owner}/{repo}/commits/{branch}'
        try:
            response = self.session.get(url, timeout=30)
            response.raise_for_status()
            sha = response.json().get('sha', '')
            if not sha:
                raise ValueError("Could not retrieve commit SHA from GitHub.")
            logger.info(f"[GITHUB] Latest SHA for {repo_url}@{branch}: {sha[:7]}")
            return sha
        except requests.exceptions.HTTPError as e:
            if response.status_code == 404:
                raise ValueError(
                    f"Branch '{branch}' not found in repo '{repo_url}'. "
                    f"Check the branch name (case-sensitive) and that the repo is accessible."
                )
            elif response.status_code == 401:
                raise ValueError("GitHub token is invalid or expired.")
            elif response.status_code == 403:
                raise ValueError("GitHub API rate limit exceeded. Add a github_token to increase the limit.")
            raise ValueError(f"GitHub API error ({response.status_code}): {str(e)}")
        except Exception as e:
            logger.error(f"[GITHUB] get_latest_commit_sha error: {e}")
            raise

    # ── 2. الملفات المتغيرة بين commitين ─────────────────────────────────────
    def get_changed_files(
        self,
        repo_url: str,
        branch: str,
        old_sha: str,
        new_sha: str,
        removed_out: list = None,
    ) -> List[Tuple[str, str, str]]:
        """Changed files with their content. When `removed_out` is a list, the paths GitHub reports
        as removed — and the old path of a renamed file — are appended to it."""
        owner, repo = self._parse_repo_url(repo_url)

        if not old_sha:
            logger.info("[GITHUB] No old SHA — fetching all files")
            return self.get_all_files(repo_url, branch)

        url = f'https://api.github.com/repos/{owner}/{repo}/compare/{old_sha}...{new_sha}'
        try:
            response = self.session.get(url, timeout=30)
            response.raise_for_status()
            compare_data = response.json()
        except Exception as e:
            raise ValueError(f"Failed to compare commits: {str(e)}")

        changed = compare_data.get('files', [])
        if not changed:
            return []

        files_to_fetch = []
        for f in changed:
            filepath    = f.get('filename', '')
            file_status = f.get('status', '')
            if file_status == 'removed':
                if removed_out is not None and filepath:
                    removed_out.append(filepath)
                continue
            if file_status == 'renamed' and removed_out is not None and f.get('previous_filename'):
                removed_out.append(f['previous_filename'])
            if not self._should_include_file(filepath):
                continue
            if f.get('size', 0) > MAX_FILE_SIZE:
                continue
            files_to_fetch.append(filepath)

        if not files_to_fetch:
            return []

        results = []

        def fetch_one(filepath):
            content = self._get_file_content(owner, repo, filepath, new_sha)
            if content:
                ext = os.path.splitext(filepath)[1].lower()
                return (filepath, content, EXTENSION_MAP.get(ext, 'text'))
            return None

        with ThreadPoolExecutor(max_workers=10) as executor:
            futures = {executor.submit(fetch_one, fp): fp for fp in files_to_fetch}
            for future in as_completed(futures):
                try:
                    result = future.result(timeout=60)
                    if result:
                        results.append(result)
                except Exception as e:
                    logger.warning(f"[GITHUB] Failed to fetch {futures[future]}: {e}")

        return results

    # ── 3. كل ملفات الـ repo ─────────────────────────────────────────────────
    def get_all_files(self, repo_url: str, branch: str = 'main') -> List[Tuple[str, str, str]]:
        owner, repo = self._parse_repo_url(repo_url)
        logger.info(f"[GITHUB] Fetching all files from {owner}/{repo}@{branch}")

        tree_files = self._get_files_via_tree_api(owner, repo, branch)
        if tree_files is not None:
            logger.info(f"[GITHUB] Tree API: {len(tree_files)} files")
            return self._download_files(owner, repo, tree_files, branch)

        logger.info("[GITHUB] Tree truncated — using Contents API")
        return self._get_files_via_contents_api(owner, repo, branch)

    def _get_files_via_tree_api(self, owner, repo, branch) -> Optional[List[str]]:
        url = f'https://api.github.com/repos/{owner}/{repo}/git/trees/{branch}?recursive=1'
        try:
            response = self.session.get(url, timeout=60)
            response.raise_for_status()
            data = response.json()
        except Exception as e:
            logger.error(f"[GITHUB] Tree API error: {e}")
            return None

        if data.get('truncated'):
            return None

        filepaths = []
        for item in data.get('tree', []):
            if item.get('type') != 'blob':
                continue
            filepath = item.get('path', '')
            if item.get('size', 0) > MAX_FILE_SIZE:
                continue
            if not self._should_include_file(filepath):
                continue
            filepaths.append(filepath)

        return filepaths

    def _get_files_via_contents_api(self, owner, repo, branch, path='') -> List[Tuple[str, str, str]]:
        results  = []
        processed = set()

        def process_dir(dir_path):
            if dir_path in processed:
                return
            processed.add(dir_path)
            url = f'https://api.github.com/repos/{owner}/{repo}/contents/{dir_path}'
            try:
                r = self.session.get(url, params={'ref': branch}, timeout=30)
                r.raise_for_status()
                items = r.json()
                if not isinstance(items, list):
                    return
            except Exception as e:
                logger.warning(f"[GITHUB] Contents API error at {dir_path}: {e}")
                return

            for item in items:
                if item['type'] == 'file':
                    fp = item['path']
                    if item.get('size', 0) > MAX_FILE_SIZE:
                        continue
                    if self._should_include_file(fp):
                        content = self._get_file_content(owner, repo, fp, branch)
                        if content:
                            ext = os.path.splitext(fp)[1].lower()
                            results.append((fp, content, EXTENSION_MAP.get(ext, 'text')))
                elif item['type'] == 'dir':
                    process_dir(item['path'])

        process_dir(path)
        return results

    def _download_files(self, owner, repo, filepaths, ref) -> List[Tuple[str, str, str]]:
        results = []

        def fetch(fp):
            content = self._get_file_content(owner, repo, fp, ref)
            if content:
                ext = os.path.splitext(fp)[1].lower()
                return (fp, content, EXTENSION_MAP.get(ext, 'text'))
            return None

        with ThreadPoolExecutor(max_workers=10) as executor:
            futures = {executor.submit(fetch, fp): fp for fp in filepaths}
            for future in as_completed(futures):
                try:
                    r = future.result(timeout=60)
                    if r:
                        results.append(r)
                except Exception as e:
                    logger.warning(f"[GITHUB] Download error {futures[future]}: {e}")

        logger.info(f"[GITHUB] Downloaded {len(results)}/{len(filepaths)} files")
        return results

    # ── helpers ──────────────────────────────────────────────────────────────
    def _get_file_content(self, owner, repo, path, ref='main') -> Optional[str]:
        url = f'https://api.github.com/repos/{owner}/{repo}/contents/{path}'
        try:
            r = self.session.get(url, params={'ref': ref}, timeout=30)
            r.raise_for_status()
            data = r.json()
            if data.get('encoding') == 'base64':
                return base64.b64decode(data['content']).decode('utf-8', errors='ignore')
            return data.get('content', '')
        except Exception as e:
            logger.warning(f"[GITHUB] _get_file_content error {path}: {e}")
            return None

    def _should_include_file(self, filepath: str) -> bool:
        lower = filepath.lower()
        for d in IGNORED_DIRS:
            if d in lower:
                return False
        ext = os.path.splitext(lower)[1]
        if ext in IGNORED_EXTENSIONS:
            return False
        return True
    @staticmethod
    def _f4_api_base():
        from django.conf import settings
        return settings.F4_GITHUB_API_URL.rstrip("/")

    def _should_include_f4_source(self, filepath):
        if not self._should_include_file(filepath):
            return False
        path = PurePosixPath(filepath.lower())
        support = (path.name in {"pyproject.toml", "setup.cfg", "pytest.ini", "conftest.py"}
                   or path.suffix == ".txt" and (path.name.startswith("requirements")
                                                 or "requirements" in path.parts[:-1]))
        return path.suffix in F4_SOURCE_EXTENSIONS or support

    def get_pinned_source(self, repo_url: str, commit_sha: str) -> List[Tuple[str, str, str]]:
        """Read a complete source tree at an immutable commit, or fail explicitly."""
        import re
        from django.conf import settings

        if not re.fullmatch(r"[a-f0-9]{40}", commit_sha):
            raise ValueError("A full commit SHA is required")
        owner, repo = self._parse_repo_url(repo_url)
        base = f"{self._f4_api_base()}/repos/{owner}/{repo}/git"
        response = self.session.get(f"{base}/commits/{commit_sha}", timeout=30)
        response.raise_for_status()
        commit = response.json()
        if commit.get("sha") != commit_sha:
            raise ValueError("GitHub returned a different commit")
        tree_sha = commit["tree"]["sha"]
        response = self.session.get(f"{base}/trees/{tree_sha}", params={"recursive": "1"}, timeout=60)
        response.raise_for_status()
        tree = response.json()
        if tree.get("truncated"):
            raise ValueError("Pinned source tree is incomplete")
        entries = [entry for entry in tree["tree"] if entry.get("type") == "blob"
                   and self._should_include_f4_source(entry["path"])]

        oversized = next((entry for entry in entries if entry.get("size", 0) > settings.F4_MAX_SOURCE_FILE_BYTES), None)
        if oversized:
            raise ValueError(f"Pinned source file exceeds the supported size: {oversized['path']}")

        def download(entry):
            reply = self.session.get(f"{base}/blobs/{entry['sha']}", timeout=30)
            reply.raise_for_status()
            blob = reply.json()
            if blob.get("sha") != entry["sha"] or blob.get("encoding") != "base64":
                raise ValueError("Pinned source blob is invalid")
            content = base64.b64decode(blob["content"]).decode("utf-8")
            extension = os.path.splitext(entry["path"])[1].lower()
            return entry["path"], content, EXTENSION_MAP.get(extension, "text")

        with ThreadPoolExecutor(max_workers=10) as executor:
            return list(executor.map(download, sorted(entries, key=lambda item: item["path"])))

    def get_affected_compare(self, repo_url: str, base_sha: str, head_sha: str) -> dict:
        """Return compare metadata, including explicit completeness information."""
        import re

        if not all(re.fullmatch(r"[a-f0-9]{40}", sha) for sha in (base_sha, head_sha)):
            raise ValueError("Full base and head commit SHAs are required")
        owner, repo = self._parse_repo_url(repo_url)
        url = f"{self._f4_api_base()}/repos/{owner}/{repo}/compare/{base_sha}...{head_sha}"
        response = self.session.get(url, timeout=30)
        response.raise_for_status()
        data = response.json()
        files = data.get("files")
        complete = isinstance(files, list) and len(files) < 300
        return {
            "status": data.get("status"), "merge_base_commit": data.get("merge_base_commit", {}).get("sha"),
            "complete": complete,
            "files": [{"path": item["filename"], "status": item.get("status"),
                       "previous_path": item.get("previous_filename"), "patch": item.get("patch")}
                      for item in (files or [])],
        }

    def observe_tracked_head(self, repo_url, branch, *, etag="", cached_head=""):
        """Observe a branch and distinguish credential failure from rate limits."""
        from urllib.parse import quote

        owner, repo = self._parse_repo_url(repo_url)
        url = f"{self._f4_api_base()}/repos/{owner}/{repo}/commits/{quote(branch, safe='')}"
        headers = {"If-None-Match": etag} if etag and cached_head else {}
        response = self.session.get(url, headers=headers, timeout=30)
        if response.status_code == 304 and cached_head:
            return cached_head, etag
        if response.status_code == 429 or (
            response.status_code == 403 and (
                response.headers.get("X-RateLimit-Remaining") == "0" or response.headers.get("Retry-After")
            )
        ):
            raise GitHubRateLimited()
        if response.status_code in (401, 403):
            raise GitHubAuthenticationFailed()
        response.raise_for_status()
        head = response.json().get("sha")
        if not isinstance(head, str) or len(head) != 40:
            raise ValueError("GitHub did not return a full commit SHA")
        return head, response.headers.get("ETag", "")


    def get_first_parent(self, repo_url, head_sha):
        owner, repo = self._parse_repo_url(repo_url)
        response = self.session.get(f"{self._f4_api_base()}/repos/{owner}/{repo}/git/commits/{head_sha}", timeout=30)
        response.raise_for_status()
        data = response.json()
        if data.get("sha") != head_sha or not isinstance(data.get("parents"), list):
            raise ValueError("GitHub parent response could not be verified")
        parents = data["parents"]
        return parents[0]["sha"] if parents else None


class GitHubRateLimited(Exception):
    pass


class GitHubAuthenticationFailed(Exception):
    pass
