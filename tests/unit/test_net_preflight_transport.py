"""Offline transport regressions: real curl, loopback HTTPS, ephemeral test CA."""

import os
import shutil
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "ci" / "net-preflight.sh"


class ProbeHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass

    def do_GET(self) -> None:
        if self.path in ("/loop", "/redirect", "/downgrade"):
            target = {
                "/loop": "/loop",
                "/redirect": "/ok",
                "/downgrade": "http://127.0.0.1:1/forbidden",
            }[self.path]
            self.send_response(302)
            self.send_header("Location", target)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Length", "100" if self.path != "/ok" else "2")
        self.end_headers()
        self.wfile.write(b"ok")
        self.wfile.flush()
        if self.path == "/stall":
            time.sleep(2)
        # /partial closes with only 2 of the promised 100 bytes.


class NetPreflightTransportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.curl = shutil.which("curl")
        cls.openssl = shutil.which("openssl")
        cls.bash = shutil.which("bash")
        if not cls.curl or not cls.openssl or not cls.bash:
            raise RuntimeError("transport tests require bash, curl and openssl")
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.root = Path(cls.temp.name)
        cls.cert = cls.root / "cert.pem"
        key = cls.root / "key.pem"
        subprocess.run(  # noqa: S603 — fixed tool/arguments, private temporary fixture paths
            [
                cls.openssl,
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-keyout",
                str(key),
                "-out",
                str(cls.cert),
                "-days",
                "1",
                "-subj",
                "/CN=localhost",
                "-addext",
                "subjectAltName=IP:127.0.0.1",
            ],
            check=True,
            capture_output=True,
            timeout=15,
        )
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cls.cert, key)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), ProbeHandler)
        cls.addClassCleanup(cls.server.server_close)
        cls.server.socket = context.wrap_socket(cls.server.socket, server_side=True)
        thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join, 5)
        cls.addClassCleanup(cls.server.shutdown)
        cls.url = f"https://127.0.0.1:{cls.server.server_port}"

    def probe(self, path: str, *, trusted: bool = True) -> subprocess.CompletedProcess[str]:
        """Run strict mode against one reference endpoint; capture rc and diagnostics."""
        with tempfile.TemporaryDirectory(dir=self.root) as directory:
            root = Path(directory)
            manifest = root / "sources.tsv"
            manifest.write_text(f"reference\t{self.url}{path}\tlocal fixture\n")
            # An inherited curlrc must NOT disable verification of an untrusted CA.
            (root / ".curlrc").write_text("insecure\n")
            env = {
                k: v
                for k, v in os.environ.items()
                if not k.startswith(("WLB_NET_", "GITHUB_"))
                and k.lower()
                not in (
                    "http_proxy",
                    "https_proxy",
                    "all_proxy",
                    "no_proxy",
                    "curl_ca_bundle",
                    "ssl_cert_file",
                    "ssl_cert_dir",
                )
            }
            env.update(
                WLB_NET_CURL=self.curl,
                WLB_NET_SOURCES=str(manifest),
                WLB_NET_TIMEOUT="1",
                WLB_NET_RETRIES="0",
                WLB_NET_GATING="1",
                CURL_HOME=str(root),
                NO_PROXY="127.0.0.1",
            )
            if trusted:
                env["CURL_CA_BUNDLE"] = str(self.cert)
            return subprocess.run(  # noqa: S603 — repository script, no shell interpolation
                [self.bash, str(SCRIPT)],
                env=env,
                text=True,
                capture_output=True,
                timeout=8,
            )

    def assert_transfer_failure(self, path: str, code: int | tuple[int, ...]) -> None:
        result = self.probe(path)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        codes = (code,) if isinstance(code, int) else code
        self.assertTrue(any(f"curl rc={value}," in result.stdout for value in codes), result.stdout)
        self.assertNotIn("  OK ", result.stdout)

    def test_partial_body_after_200(self) -> None:
        # TLS backends can report either a short body or an abrupt TLS EOF.
        self.assert_transfer_failure("/partial", (18, 56))

    def test_timeout_after_200(self) -> None:
        self.assert_transfer_failure("/stall", 28)

    def test_redirect_loop(self) -> None:
        self.assert_transfer_failure("/loop", 47)

    def test_https_to_http_is_rejected(self) -> None:
        self.assert_transfer_failure("/downgrade", 1)

    def test_curlrc_cannot_disable_certificate_check(self) -> None:
        result = self.probe("/ok", trusted=False)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("curl rc=60", result.stdout)

    def test_trusted_https_redirect_succeeds(self) -> None:
        result = self.probe("/redirect")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("HTTP 200", result.stdout)


if __name__ == "__main__":
    unittest.main()
