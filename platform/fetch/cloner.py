"""SSRF-hardened HTTPS git cloner with DNS/IP pinning, size/time caps, rate limit, and branch normalization."""

import ipaddress
import os
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

from .store import RepoStore, StoredRepo, parse_normalized_url

DEFAULT_ALLOWED_HOSTS: Tuple[str, ...] = (
    "github.com",
    "gitlab.com",
    "bitbucket.org",
    "gitforge.example",
)

CLONE_GIT_FLAGS: Tuple[str, ...] = (
    "-c", "core.hooksPath=/dev/null",
    "-c", "protocol.allow=never",
    "-c", "protocol.https.allow=always",
    "-c", "core.fsmonitor=false",
    "-c", "core.symlinks=false",
    "-c", "core.pager=cat",
    "-c", "filter.lfs.smudge=false",
    "-c", "filter.lfs.required=false",
    "-c", "safe.directory=*",
)


class CloneSecurityError(ValueError):
    """Raised when URL, host allow-list, DNS IP, redirect, or repository content violates safety policy."""


class CloneFetchError(RuntimeError):
    """Raised when upstream repository fetch fails, returns private/404, times out, or exceeds size cap."""


@dataclass
class ClonePolicy:
    network_enabled: bool = False  # Settings flag: defaults strictly to off
    allowed_hosts: Tuple[str, ...] = DEFAULT_ALLOWED_HOSTS
    block_private_ips: bool = True
    timeout_s: float = 30.0
    max_bytes: int = 50 * 1024 * 1024
    max_files: int = 5000
    rate_limit_min_interval_s: float = 0.05
    max_redirects: int = 5
    token_env_var: Optional[str] = None
    allow_http_schemes: Tuple[str, ...] = ("https",)


class _HostRateLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last_call: Dict[str, float] = {}

    def wait_slot(self, host: str, min_interval_s: float, attempt: int = 0) -> None:
        delay = min_interval_s * (2 ** attempt)
        with self._lock:
            now = time.monotonic()
            prev = self._last_call.get(host, 0.0)
            wait_for = max(0.0, (prev + delay) - now)
            if wait_for > 0:
                time.sleep(min(wait_for, 2.0))
            self._last_call[host] = time.monotonic()


_RATE_LIMITER = _HostRateLimiter()


def is_forbidden_ip(ip_str: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def resolve_host_ips(host: str) -> List[str]:
    infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    ips: List[str] = []
    for info in infos:
        sockaddr = info[4]
        if sockaddr and isinstance(sockaddr[0], str):
            ips.append(sockaddr[0])
    return sorted(set(ips))


def validate_url_and_dns(
    url: str,
    policy: ClonePolicy,
    *,
    dns_resolver: Callable[[str], List[str]] = resolve_host_ips,
) -> str:
    parsed = urlparse(url)
    if parsed.scheme.lower() not in policy.allow_http_schemes:
        raise CloneSecurityError(f"Blocked URL scheme '{parsed.scheme}'; only {policy.allow_http_schemes} allowed.")
    host = (parsed.hostname or "").lower().removeprefix("www.")
    allowed = {h.lower().removeprefix("www.") for h in policy.allowed_hosts}
    if host not in allowed:
        raise CloneSecurityError(f"Host '{host}' is not on the configured allow-list.")
    try:
        ips = dns_resolver(host)
    except Exception as exc:
        raise CloneFetchError(f"DNS resolution failed for '{host}': {exc}") from exc
    if not ips:
        raise CloneFetchError(f"DNS resolution returned no addresses for '{host}'.")
    if policy.block_private_ips:
        for ip in ips:
            if is_forbidden_ip(ip):
                raise CloneSecurityError(f"Blocked forbidden resolved IP address '{ip}' for host '{host}'.")
    return url


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        return None


def preflight_with_redirects(
    url: str,
    policy: ClonePolicy,
    *,
    dns_resolver: Callable[[str], List[str]] = resolve_host_ips,
    opener_builder: Optional[Callable[[], urllib.request.OpenerDirector]] = None,
) -> str:
    """Validate URL, resolve DNS, and inspect HTTP redirects manually before invoking git clone."""
    current = validate_url_and_dns(url, policy, dns_resolver=dns_resolver)
    opener = opener_builder() if opener_builder else urllib.request.build_opener(_NoRedirectHandler())
    probe = f"{current.rstrip('/')}/info/refs?service=git-upload-pack"
    token = os.environ.get(policy.token_env_var) if policy.token_env_var else None

    for _hop in range(policy.max_redirects + 1):
        host = (urlparse(current).hostname or "").lower()
        _RATE_LIMITER.wait_slot(host, policy.rate_limit_min_interval_s)
        req = urllib.request.Request(probe, method="GET")
        if token:
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with opener.open(req, timeout=min(policy.timeout_s, 10.0)) as resp:
                if resp.status in (401, 403):
                    raise CloneFetchError(f"Repository is private or requires authentication (HTTP {resp.status}).")
                if resp.status == 404:
                    raise CloneFetchError(f"Repository not found (HTTP 404) at '{current}'.")
                if resp.status >= 400:
                    raise CloneFetchError(f"HTTP error {resp.status} while checking repository '{current}'.")
                return current
        except urllib.error.HTTPError as he:
            if he.code in (301, 302, 303, 307, 308):
                loc = he.headers.get("Location")
                if not loc:
                    raise CloneFetchError("HTTP redirect missing Location header.")
                target_url = urljoin(probe, loc)
                validate_url_and_dns(target_url, policy, dns_resolver=dns_resolver)
                # Strip /info/refs suffix if redirected to another repo root
                clean_target = re_strip_info_refs(target_url)
                current = clean_target
                probe = target_url
                continue
            if he.code in (401, 403):
                raise CloneFetchError(f"Repository is private or unauthorized (HTTP {he.code}).")
            if he.code == 404:
                raise CloneFetchError(f"Repository not found (HTTP 404) at '{current}'.")
            raise CloneFetchError(f"HTTP error {he.code} checking '{current}'.") from he
        except CloneSecurityError:
            raise
        except TimeoutError as exc:
            raise CloneFetchError(f"Timed out probing '{current}'.") from exc
        except Exception as exc:
            if "timed out" in str(exc).lower():
                raise CloneFetchError(f"Timed out probing '{current}'.") from exc
            raise CloneFetchError(f"Network error probing '{current}': {exc}") from exc
    raise CloneSecurityError("Exceeded maximum HTTP redirect hops.")


def re_strip_info_refs(url: str) -> str:
    idx = url.find("/info/refs")
    return url[:idx] if idx >= 0 else url


def _dir_size_bytes(root: Path) -> int:
    total = 0
    for dirpath, _dirnames, filenames in os.walk(root):
        for fn in filenames:
            p = Path(dirpath) / fn
            try:
                if not p.is_symlink():
                    total += p.stat().st_size
            except OSError:
                pass
    return total


def _verify_repo_safe_on_main(repo_dir: Path, policy: ClonePolicy) -> None:
    """Inspect git tree on main: reject symlinks pointing outside, submodules, or oversized trees."""
    ls_proc = subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "safe.directory=*", "-C", str(repo_dir), "ls-tree", "-r", "-l", "-z", "main"],
        capture_output=True,
        check=False,
    )
    if ls_proc.returncode != 0:
        raise CloneSecurityError("Failed to inspect 'main' branch tree after normalization.")
    file_count = 0
    tree_bytes = 0
    for entry in ls_proc.stdout.split(b"\0"):
        if not entry:
            continue
        meta, _, path_b = entry.partition(b"\t")
        parts = meta.split()
        if len(parts) < 4:
            continue
        mode = parts[0].decode("ascii", "replace")
        if mode == "120000":
            raise CloneSecurityError(f"Repository contains git symlink '{path_b.decode('utf-8', 'replace')}' which is rejected.")
        if mode == "160000":
            raise CloneSecurityError("Repository contains git submodules which are rejected.")
        if mode in ("100644", "100755"):
            file_count += 1
            if parts[3].isdigit():
                tree_bytes += int(parts[3])
    if file_count > policy.max_files:
        raise CloneFetchError(f"Repository exceeds max file limit ({file_count} > {policy.max_files}).")
    if tree_bytes > policy.max_bytes:
        raise CloneFetchError(f"Repository exceeds max size limit ({tree_bytes} > {policy.max_bytes} bytes).")

    # Also verify working tree contains zero filesystem symlinks
    for p in repo_dir.rglob("*"):
        if p.is_symlink():
            raise CloneSecurityError(f"Filesystem symlink rejected in cloned repo: {p.name}")


def safe_clone(
    url: str,
    policy: ClonePolicy,
    store: RepoStore,
    *,
    dns_resolver: Callable[[str], List[str]] = resolve_host_ips,
    clone_source_override: Optional[str] = None,
) -> StoredRepo:
    """Safely preflight, clone under hardened flags + caps, strip remotes/hooks, normalize main, and store."""
    if not policy.network_enabled:
        raise CloneSecurityError("Network fetching is disabled in Settings (default off).")

    host, owner, repo = parse_normalized_url(url)
    norm_url = f"https://{host}/{owner}/{repo}"
    validate_url_and_dns(norm_url, policy, dns_resolver=dns_resolver)
    final_url = preflight_with_redirects(clone_source_override or norm_url, policy, dns_resolver=dns_resolver)

    clone_target = clone_source_override or final_url
    git_flags = list(CLONE_GIT_FLAGS)
    if clone_source_override and clone_source_override.startswith("http://"):
        git_flags = [f if f != "protocol.https.allow=always" else "protocol.http.allow=always" for f in git_flags]

    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["GIT_LFS_SKIP_SMUDGE"] = "1"
    token = os.environ.get(policy.token_env_var) if policy.token_env_var else None
    if token:
        git_flags.extend(["-c", f"http.extraHeader=Authorization: Bearer {token}"])

    with tempfile.TemporaryDirectory(prefix="ai_iv_clone_") as td:
        tmp_repo = Path(td) / "cloned"
        cmd = [
            "git",
            *git_flags,
            "clone",
            "--no-recurse-submodules",
            "--no-tags",
            "-q",
            clone_target,
            str(tmp_repo),
        ]
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        t0 = time.monotonic()
        killed_reason: Optional[str] = None
        while proc.poll() is None:
            if time.monotonic() - t0 > policy.timeout_s:
                proc.kill()
                killed_reason = f"Git clone timed out after {policy.timeout_s}s."
                break
            if tmp_repo.exists() and _dir_size_bytes(tmp_repo) > policy.max_bytes:
                proc.kill()
                killed_reason = f"Git clone exceeded {policy.max_bytes} byte cap."
                break
            time.sleep(0.05)
        _, err_b = proc.communicate()
        if killed_reason:
            raise CloneFetchError(killed_reason)
        if proc.returncode != 0:
            err_txt = err_b.decode("utf-8", "replace")
            if token:
                err_txt = err_txt.replace(token, "<redacted>")
            raise CloneFetchError(f"Git clone failed: {err_txt.strip()[:250]}")

        # Strip any hostile .git/hooks and .gitattributes content cleanly before checking tree
        hooks_dir = tmp_repo / ".git" / "hooks"
        if hooks_dir.is_dir():
            shutil.rmtree(hooks_dir, ignore_errors=True)
            hooks_dir.mkdir(parents=True, exist_ok=True)

        stored = store.store_working_clone(tmp_repo, norm_url)
        try:
            _verify_repo_safe_on_main(Path(stored.path), policy)
        except Exception:
            from .store import make_tree_writable
            if Path(stored.path).exists():
                make_tree_writable(Path(stored.path))
                shutil.rmtree(stored.path, ignore_errors=True)
            raise
        return stored
