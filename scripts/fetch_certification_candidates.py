"""Retrieve externally produced, signed candidate attestations; never synthesize picks.

The endpoint is private, HTTPS only, and must be controlled by an independent
evidence supplier. A fetched record is NOT certified until the separate
certification gate validates signatures, release approval, market and timing.
"""
import argparse
import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, HTTPRedirectHandler, build_opener


MAX_FEED_BYTES = 1_000_000
MAX_CANDIDATES = 500
SCHEMA = "signed-certification-candidates-v1"


class AccessLoginRequired(ValueError):
    pass


class _RejectRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if (urlsplit(newurl).hostname or "").endswith(".cloudflareaccess.com"):
            raise AccessLoginRequired("Interactive Cloudflare Access login refused")
        raise ValueError("redirected evidence source is not allowed")


def fetch(endpoint, bearer_token, *, open_request=None):
    """Return attested candidate rows. Only a strict HTTPS feed is accepted."""
    url = urlsplit(endpoint)
    if (url.scheme != "https" or not url.hostname or url.username or
            url.password or url.fragment or not url.netloc):
        raise ValueError("invalid https feed url")
    if not isinstance(bearer_token, str) or len(bearer_token) < 32:
        raise ValueError("missing source authentication token")
    request = Request(endpoint, headers={
        "Authorization": "Bearer " + bearer_token,
        "Accept": "application/json",
        "User-Agent": "FreddysPicks-EvidenceReader/1.0",
        "Cache-Control": "no-store",
        "Accept-Encoding": "identity",
    })
    if endpoint == READER + "/v1/candidates":
        client_id = os.getenv("CERT_READER_ACCESS_CLIENT_ID")
        secret = os.getenv("CERT_READER_ACCESS_CLIENT_SECRET")
        if client_id and secret:
            request.add_unredirected_header("CF-Access-Client-Id", client_id)
            request.add_unredirected_header("CF-Access-Client-Secret", secret)
    opener = open_request or build_opener(_RejectRedirect()).open
    with opener(request, timeout=12) as response:
        if response.geturl() != endpoint:
            raise ValueError("unexpected feed redirect")
        if endpoint == READER + "/v1/candidates" and hasattr(response, "headers"):
            if response.headers.get("Content-Encoding","identity") != "identity":
                raise ValueError("encoded feed")
            if response.headers.get_content_type() != "application/json":
                raise ValueError("non-json feed")
        raw = response.read(MAX_FEED_BYTES + 1)
    if len(raw) > MAX_FEED_BYTES:
        raise ValueError("feed is oversized")
    payload = json.loads(raw.decode("utf-8"))
    if not isinstance(payload, dict) or payload.get("schema") != SCHEMA:
        raise ValueError("invalid feed schema")
    candidates = payload.get("candidates")
    if not isinstance(candidates, list) or len(candidates) > MAX_CANDIDATES:
        raise ValueError("invalid candidate batch")
    if any(not isinstance(c, dict) for c in candidates):
        raise ValueError("invalid candidate row")
    return candidates


def collect(endpoint, token, *, out, status_out, open_request=None):
    diagnostic = None
    status = "FEED_NOT_CONFIGURED"
    candidates = []
    if endpoint:
        if not isinstance(token, str) or len(token) < 32:
            status = "FEED_AUTH_NOT_CONFIGURED"
        else:
            try:
                candidates = fetch(endpoint, token, open_request=open_request)
                status = "FEED_RECEIVED" if candidates else "FEED_EMPTY"
            except AccessLoginRequired:
                status = "FEED_ACCESS_LOGIN_REQUIRED"
                diagnostic = "interactive_login_refused"
            except HTTPError as exc:
                status = "FEED_UNAVAILABLE_OR_INVALID"
                diagnostic = "http_" + str(exc.code)
                # Never log response bodies, request headers, token claims or URLs.
                code = exc.headers.get("X-Reader-Status") if exc.headers else None
                exc.close()
                if code in ("format", "issuer", "audience", "repository", "workflow", "event",
                            "time", "key", "signature", "storage", "validation"):
                    diagnostic += "_" + code
            except URLError as exc:
                status = "FEED_UNAVAILABLE_OR_INVALID"
                diagnostic = type(exc.reason).__name__
            except (OSError, ValueError) as exc:
                diagnostic = type(exc).__name__
                if str(exc) in ("non-json feed", "encoded feed", "redirected evidence source is not allowed",
                                "unexpected feed redirect", "invalid feed schema", "invalid candidate batch",
                                "invalid candidate row", "feed is oversized"):
                    diagnostic = str(exc).replace(" ", "_")
                status = "FEED_UNAVAILABLE_OR_INVALID"
    out = Path(out)
    if out.exists():
        out.unlink()  # fail-closed: never reuse older candidate records
    if candidates:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(candidates), encoding="utf-8")
        out.chmod(0o600)
    summary = {
        "status": status,
        "diagnostic": diagnostic,
        "candidate_count": len(candidates),
        "certification_performed": False,
        "model_probability_generated": False,
        "checkout_quote_authenticated": False,
    }
    path = Path(status_out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


READER = "https://freddys-certification-reader.frederickwalker66.workers.dev"


def reader_credentials(env, *, open_request=None):
    """Preserve configured private feeds. Never send OIDC tokens to custom hosts."""
    endpoint = env.get("SHARP_CERTIFICATION_FEED_URL", "")
    token = env.get("SHARP_CERTIFICATION_FEED_TOKEN", "")
    if endpoint or token or env.get("SHARP_USE_GITHUB_READER") != "1":
        return endpoint, token, "configured_feed"
    url, key = env.get("ACTIONS_ID_TOKEN_REQUEST_URL", ""), env.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    try:
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or not parsed.hostname or not key
                or not parsed.hostname.endswith(".actions.githubusercontent.com")
                or parsed.username or parsed.password or parsed.fragment or parsed.port not in (None, 443)):
            raise ValueError("unavailable GitHub identity")
        url += ("&" if parsed.query else "?") + "audience=" + quote(READER, safe="")
        request = Request(url, headers={"Authorization": "Bearer " + key})
        opener = open_request or build_opener(_RejectRedirect()).open
        with opener(request, timeout=10) as response:
            if response.geturl() != url:
                raise ValueError("redirected identity request")
            jwt = json.loads(response.read(65536))["value"]
        if not isinstance(jwt, str) or not 32 <= len(jwt) <= 16384:
            raise ValueError("unavailable GitHub token")
        return READER + "/v1/candidates", jwt, "github_oidc"
    except (ValueError, TypeError, OSError, KeyError):
        return "", "", "github_identity_unavailable"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default="certification_input/candidates.json")
    parser.add_argument("--status", default="validation_output/certification_feed_status.json")
    args = parser.parse_args()
    endpoint, token, transport = reader_credentials(os.environ)
    report = collect(endpoint, token, out=args.input, status_out=args.status)
    report["transport"] = transport
    if transport == "github_identity_unavailable":
        report["status"] = "GITHUB_IDENTITY_UNAVAILABLE"
    Path(args.status).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
