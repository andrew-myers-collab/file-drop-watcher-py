"""One JSON alert POST after a pass that quarantines a file."""
import hashlib
import hmac
import urllib.error
import urllib.request

from . import goish

DEFAULT_TIMEOUT = 5.0


class Webhook:
    def __init__(self, url, timeout=DEFAULT_TIMEOUT, secret=""):
        self.url = url
        self.timeout = timeout
        self.secret = secret

    def body(self, stamp, directory, summary, failures):
        """The JSON body. failures is a list of (file, rule, message)."""
        return goish.dumps({
            "time": stamp, "dir": directory, "scanned": summary.scanned, "accepted": summary.accepted,
            "quarantined": summary.quarantined, "skipped": summary.skipped,
            "failures": [{"file": f, "rule": r, "message": m} for f, r, m in failures],
        }).encode("utf-8")

    def send(self, stamp, directory, summary, failures):
        """Post the pass result. Raise RuntimeError for a transport error or a non-2xx answer."""
        body = self.body(stamp, directory, summary, failures)
        req = urllib.request.Request(self.url, data=body, method="POST")
        req.add_header("Content-Type", "application/json")
        if self.secret:
            mac = hmac.new(self.secret.encode("utf-8"), body, hashlib.sha256)
            req.add_header("X-Signature-256", "sha256=" + mac.hexdigest())
        timeout = self.timeout if self.timeout > 0 else DEFAULT_TIMEOUT
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                resp.read(64 << 10)
                code = resp.status
        except urllib.error.HTTPError as exc:
            exc.close()
            raise RuntimeError("server answered %d %s" % (exc.code, exc.reason))
        except urllib.error.URLError as exc:
            # Leave the URL out of the message. It can hold a token.
            raise RuntimeError(str(exc.reason))
        except OSError as exc:
            raise RuntimeError(str(exc))
        if code < 200 or code > 299:
            raise RuntimeError("server answered %d" % code)
