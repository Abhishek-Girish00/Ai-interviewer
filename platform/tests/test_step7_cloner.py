"""Step 7 tests: local fake git HTTP host exercising SSRF, private/404, timeout, size cap, master->main, hooks, symlinks, allow-list."""

import http.server
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Tuple

import pytest

PLATFORM_ROOT = Path(__file__).resolve().parents[1]
PROJECT_ROOT = PLATFORM_ROOT.parent
SUBMISSION_DIR = PROJECT_ROOT / "submission"
sys.path.insert(0, str(PLATFORM_ROOT))
sys.path.insert(0, str(SUBMISSION_DIR))
sys.path.insert(0, str(SUBMISSION_DIR / "src"))

from fetch.cloner import (  # noqa: E402
    CloneFetchError,
    ClonePolicy,
    CloneSecurityError,
    preflight_with_redirects,
    safe_clone,
)
from fetch.store import RepoStore, make_tree_writable  # noqa: E402


def _make_git_bare_repo(
    root: Path,
    name: str,
    *,
    default_branch: str = "master",
    add_symlink: bool = False,
    big_bytes: int = 0,
    hostile_attrs: bool = False,
) -> Path:
    work = root / f"{name}_work"
    bare = root / f"{name}.git"
    work.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-b", default_branch, str(work)], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["git", "-C", str(work), "config", "user.name", "Test"], check=True)
    subprocess.run(["git", "-C", str(work), "config", "user.email", "test@local"], check=True)
    (work / "README.md").write_text("# Sample App\n", encoding="utf-8")
    (work / "app.py").write_text("def hello():\n    return 'ok'\n", encoding="utf-8")
    if hostile_attrs:
        (work / ".gitattributes").write_text("* filter=evil_smudge\n", encoding="utf-8")
    if big_bytes > 0:
        (work / "blob.bin").write_bytes(os.urandom(big_bytes))
    if add_symlink:
        os.symlink("/etc/passwd", str(work / "bad_link"))
    subprocess.run(["git", "-C", str(work), "add", "-A"], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["git", "-C", str(work), "commit", "-q", "-m", "initial commit"], check=True)
    subprocess.run(["git", "clone", "--bare", "-q", str(work), str(bare)], check=True)
    subprocess.run(["git", "-C", str(bare), "update-server-info"], check=True)
    return bare


def _start_fake_git_server(repos_root: Path, *, slow_delay_s: float = 0.0) -> Tuple[http.server.ThreadingHTTPServer, int]:
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *args):  # noqa: A002
            return

        def do_GET(self):  # noqa: N802
            if slow_delay_s > 0:
                time.sleep(slow_delay_s)
            if self.path.startswith("/private/"):
                self.send_response(403)
                self.end_headers()
                return
            if self.path.startswith("/redirect-private"):
                self.send_response(302)
                self.send_header("Location", "http://127.0.0.1:9/secret.git")
                self.end_headers()
                return
            if self.path.startswith("/redirect-meta"):
                self.send_response(302)
                self.send_header("Location", "http://169.254.169.254/latest/meta-data/")
                self.end_headers()
                return
            # Serve git dumb HTTP static files from bare repos
            clean = self.path.split("?", 1)[0].lstrip("/")
            fp = (repos_root / clean).resolve()
            if fp.is_file() and str(fp).startswith(str(repos_root.resolve())):
                data = fp.read_bytes()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            else:
                self.send_response(404)
                self.end_headers()

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, port


def test_cloner_policy_and_fake_git_host_cases(tmp_path: Path):
    repos_root = tmp_path / "srv_repos"
    repos_root.mkdir()
    _make_git_bare_repo(repos_root, "public-master", default_branch="master", hostile_attrs=True)
    _make_git_bare_repo(repos_root, "symlink-repo", default_branch="master", add_symlink=True)
    _make_git_bare_repo(repos_root, "huge-repo", default_branch="main", big_bytes=300_000)

    srv, port = _start_fake_git_server(repos_root)
    store_root = tmp_path / "store"
    store = RepoStore(store_root)
    pub_dns = lambda _host: ["93.184.216.34"]  # noqa: E731

    try:
        # 0. Network off by default
        with pytest.raises(CloneSecurityError, match="disabled"):
            safe_clone("https://github.com/a/b", ClonePolicy(), store)

        # 1. Host not on allow-list blocked
        policy = ClonePolicy(network_enabled=True, allow_http_schemes=("http", "https"))
        with pytest.raises(CloneSecurityError, match="allow-list"):
            preflight_with_redirects(f"http://evil.invalid:{port}/public-master.git", policy, dns_resolver=pub_dns)

        # 2. Private IP & loopback blocked
        with pytest.raises(CloneSecurityError, match="Forbidden|Blocked"):
            preflight_with_redirects("https://github.com/a/b", ClonePolicy(network_enabled=True), dns_resolver=lambda _: ["127.0.0.1"])

        # 3. Redirect to private IP / AWS metadata blocked
        red_pol = ClonePolicy(network_enabled=True, allowed_hosts=("fakegit.test",), allow_http_schemes=("http", "https"))
        with pytest.raises(CloneSecurityError, match="Forbidden|Blocked|allow-list"):
            preflight_with_redirects(
                "https://fakegit.test/owner/redirect-private",
                red_pol,
                dns_resolver=lambda h: ["127.0.0.1"] if h in ("127.0.0.1", "localhost") else ["93.184.216.34"],
                opener_builder=lambda: _MockRedirectOpener("http://127.0.0.1:9/secret.git"),
            )
        with pytest.raises(CloneSecurityError, match="Blocked|allow-list"):
            preflight_with_redirects(
                "https://fakegit.test/owner/redirect-meta",
                red_pol,
                dns_resolver=lambda h: ["169.254.169.254"] if h == "169.254.169.254" else ["93.184.216.34"],
                opener_builder=lambda: _MockRedirectOpener("http://169.254.169.254/latest/meta-data/"),
            )
        # Also test allow-listed host whose DNS resolves or redirects to private IP when host IS in allow_hosts
        red_pol_allow = ClonePolicy(network_enabled=True, allowed_hosts=("fakegit.test", "169.254.169.254"), allow_http_schemes=("http", "https"))
        with pytest.raises(CloneSecurityError, match="Blocked forbidden"):
            preflight_with_redirects(
                "https://fakegit.test/owner/redirect-meta",
                red_pol_allow,
                dns_resolver=lambda h: ["169.254.169.254"] if h == "169.254.169.254" else ["93.184.216.34"],
                opener_builder=lambda: _MockRedirectOpener("http://169.254.169.254/latest/meta-data/"),
            )

        # 4. Private (403) & Missing (404)
        local_pol = ClonePolicy(network_enabled=True, allowed_hosts=("127.0.0.1", "fakegit.test"), block_private_ips=False, allow_http_schemes=("http", "https"))
        with pytest.raises(CloneFetchError, match="403|unauthorized"):
            preflight_with_redirects(f"http://127.0.0.1:{port}/private/secret", local_pol)
        with pytest.raises(CloneFetchError, match="404|not found"):
            preflight_with_redirects(f"http://127.0.0.1:{port}/missing.git", local_pol)

        # 5. Slow server timeout
        slow_srv, slow_port = _start_fake_git_server(repos_root, slow_delay_s=2.0)
        try:
            with pytest.raises(CloneFetchError, match="[Tt]imed out"):
                preflight_with_redirects(f"http://127.0.0.1:{slow_port}/public-master.git", ClonePolicy(network_enabled=True, allowed_hosts=("127.0.0.1",), block_private_ips=False, timeout_s=0.3, allow_http_schemes=("http",)))
        finally:
            slow_srv.shutdown()

        # 6. Public repo on 'master' + hostile .gitattributes -> cloned, normalized to 'main', accepted by engine!
        stored = safe_clone(
            "https://fakegit.test/alice/public-master",
            local_pol,
            store,
            dns_resolver=pub_dns,
            clone_source_override=f"http://127.0.0.1:{port}/public-master.git",
        )
        assert stored.original_branch == "master"
        res_main = subprocess.run(["git", "-C", stored.path, "symbolic-ref", "--short", "HEAD"], capture_output=True, text=True)
        assert res_main.stdout.strip() == "main"
        res_rem = subprocess.run(["git", "-C", stored.path, "remote"], capture_output=True, text=True)
        assert res_rem.stdout.strip() == ""

        # Verify engine accepts the normalized repo cleanly
        from copilot import AIInterviewerCopilot  # type: ignore

        with tempfile.TemporaryDirectory() as td:
            res_txt = Path(td) / "res.txt"
            jd_md = Path(td) / "jd.md"
            res_txt.write_text("PROJECTS\npublic-master\nhttps://fakegit.test/alice/public-master\n- Built python app\n", encoding="utf-8")
            jd_md.write_text("# Dev\n## Requirements\n- Python app\n", encoding="utf-8")
            bot = AIInterviewerCopilot()
            brief = bot.start({"text_path": str(res_txt)}, [{"name": stored.repo, "url": stored.normalized_url, "path": stored.path}], {"path": str(jd_md)}, [], "copilot")
            assert brief["projects"][0]["repo"] == "public-master"

        # 7. Symlink repo rejected
        with pytest.raises(CloneSecurityError, match="symlink"):
            safe_clone(
                "https://fakegit.test/alice/symlink-repo",
                local_pol,
                store,
                dns_resolver=pub_dns,
                clone_source_override=f"http://127.0.0.1:{port}/symlink-repo.git",
            )

        # 8. Oversized repo rejected
        small_cap_pol = ClonePolicy(network_enabled=True, allowed_hosts=("127.0.0.1", "fakegit.test"), block_private_ips=False, max_bytes=50_000, allow_http_schemes=("http", "https"))
        with pytest.raises(CloneFetchError, match="size|byte cap"):
            safe_clone(
                "https://fakegit.test/alice/huge-repo",
                small_cap_pol,
                store,
                dns_resolver=pub_dns,
                clone_source_override=f"http://127.0.0.1:{port}/huge-repo.git",
            )
    finally:
        srv.shutdown()
        make_tree_writable(store_root)


class _MockRedirectOpener:
    def __init__(self, target_url: str):
        self.target_url = target_url

    def open(self, req, timeout=5.0):  # noqa: ARG002
        import io
        import urllib.error

        raise urllib.error.HTTPError(
            req.full_url,
            302,
            "Found",
            {"Location": self.target_url},  # type: ignore[arg-type]
            io.BytesIO(b""),
        )
