"""Claude through the Anthropic API or Vertex: HTTPS and server-sent events on the standard library, no SDK."""
import base64
import email.utils
import hashlib
import http.client
import json
import os
import random
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

from . import AuthError, ProviderError, RateLimited, Reply, StatusError, Unreachable

VERSION = "2026-10-21"  # the anthropic-version the SDK sent
COMPACT = "compact-2026-01-12"
FALLBACK = "fallback-credit-2026-07-01"  # a refusal then carries a credit token for the retry on the fallback model
RETRIES, TIMEOUT = 2, 600  # the SDK's defaults: two retries, ten minutes
TOKEN_URI = "https://oauth2.googleapis.com/token"
METADATA = "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token"
HOSTS = {"global": "aiplatform.googleapis.com", "us": "aiplatform.us.rep.googleapis.com",
         "eu": "aiplatform.eu.rep.googleapis.com"}  # any other region: <region>-aiplatform.googleapis.com
# Anything else (end_turn, stop_sequence, ...) ends the turn.
STOP = {"tool_use": "tool_use", "max_tokens": "max_tokens", "refusal": "refusal", "pause_turn": "pause"}
# An error event inside a stream names a type, not a status.
STATUS = {"invalid_request_error": 400, "authentication_error": 401, "permission_error": 403, "not_found_error": 404,
          "request_too_large": 413, "rate_limit_error": 429, "api_error": 500, "overloaded_error": 529}


class Provider:
    name = "anthropic"  # Vertex too: same blocks, same signatures

    def __init__(self, cfg, opener=None, sleep=time.sleep):  # tests pass fakes
        self.open = opener or urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=ssl.create_default_context())).open
        self.sleep = sleep
        self.pinned = False  # the fallback model took over once; later requests start there
        self.vertex = cfg["provider"] == "vertex" and (cfg["vertex_project"], cfg["vertex_region"])
        self.token, self.token_until = None, 0.0

    def request(self, system, messages, tools, cfg, on_text):
        body = {
            "model": cfg["fallback_model"] if self.pinned else cfg["model"],
            "max_tokens": cfg["max_tokens"],
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            "tools": tools,
            "messages": unseam(messages),
            "cache_control": {"type": "ephemeral"},  # moves the cache point to the end of the conversation
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": cfg["effort"]},
            "stream": True,
        }
        betas = []
        if cfg["compaction"] != "own":  # "own": the loop compacts, the API must not
            betas.append(COMPACT)
            body["context_management"] = {"edits": [{
                "type": "compact_20260112",
                "trigger": {"type": "input_tokens", "value": cfg["compact_at"]},
            }]}
        if cfg["fallback_model"]:
            betas.append(FALLBACK)
        first = self.stream(body, betas, on_text)
        hops = [first] + self.fall_back(body, betas, first, cfg["fallback_model"], on_text)
        final = plain(hops[-1]["usage"])  # the top-level fields count the final pass only
        # Server-side compaction is a pass of its own: it is billed, but only listed in iterations.
        passes = [plain(p) for h in hops for p in h["usage"].get("iterations") or [h["usage"]]]
        return Reply(hops[-1]["content"], STOP.get(hops[-1]["stop_reason"], "end"),
                     {k: sum(p[k] for p in passes) for k in final}, final["in"] + final["read"] + final["write"])

    def fall_back(self, body, betas, refused, model, on_text):
        """The SDK's refusal fallback with one model: after a refusal that minted a credit token or came before any
        output, ask that model with the token, after the refused output if allowed. Returns [] or [its message]."""
        details = refused.get("stop_details") or {}
        token = details.get("fallback_credit_token")
        if not model or self.pinned or refused["stop_reason"] != "refusal" or not (token or not refused["content"]):
            return []
        self.pinned = True  # before the request, as the SDK did; it did not retry this one either
        hop = {**body, "model": model, **({"fallback_credit_token": {"token": token, "mode": "best_effort"}}
                                          if token else {})}
        prefill = list(refused["content"]) if details.get("fallback_has_prefill_claim") else []
        while prefill and prefill[-1].get("type") in ("thinking", "redacted_thinking"):  # a turn can't end on one
            prefill.pop()
        for extra in ([{"role": "assistant", "content": prefill}], []) if prefill else ([],):
            try:
                served = self.stream({**hop, "messages": hop["messages"] + extra}, betas, on_text, retries=0)
            except ProviderError as e:
                if extra and getattr(e, "status", 0) == 400:  # the prefill was refused: try once without it
                    continue
                return []
            seam = {"type": "fallback", "from": {"model": body["model"]}, "to": {"model": model}, "trigger": {
                "type": "refusal", **({"category": details["category"]} if details.get("category") else {})}}
            return [{**served, "content": refused["content"] + [seam] + served["content"]}]
        return []

    def post(self, body, betas):
        """The URL, headers and bytes of one request."""
        headers = {"content-type": "application/json", "user-agent": "mote",
                   **({"anthropic-beta": ",".join(betas)} if betas else {})}
        if self.vertex:  # the model moves into the URL and the version into the body; betas stay a header
            project, region = self.vertex
            host = HOSTS.get(region, f"{region}-aiplatform.googleapis.com")
            base = os.environ.get("ANTHROPIC_VERTEX_BASE_URL") or f"https://{host}/v1"
            url = (f"{base.rstrip('/')}/projects/{project}/locations/{region}/publishers/anthropic/models/"
                   f"{urllib.parse.quote(body['model'], safe='@')}:streamRawPredict")
            body = {**{k: v for k, v in body.items() if k != "model"}, "anthropic_version": VERSION}
            return url, {**headers, "authorization": f"Bearer {self.access_token()}"}, json.dumps(body).encode()
        key, token = os.environ.get("ANTHROPIC_API_KEY"), os.environ.get("ANTHROPIC_AUTH_TOKEN")
        if not (key or token):
            raise AuthError("set ANTHROPIC_API_KEY or ANTHROPIC_AUTH_TOKEN")
        headers.update({"anthropic-version": VERSION,
                        **({"x-api-key": key} if key else {"authorization": f"Bearer {token}"})})
        base = os.environ.get("ANTHROPIC_BASE_URL") or "https://api.anthropic.com"
        return base.rstrip("/") + "/v1/messages", headers, json.dumps(body).encode()

    def access_token(self):
        """A Vertex token, kept until a minute before it expires."""
        if not self.token or time.monotonic() > self.token_until:
            self.token = None
            self.token, life = self.google_token()
            self.token_until = time.monotonic() + life - 60
        return self.token

    def google_token(self):
        """A new token and its lifetime from Google's application default credentials, without gcloud: the file
        a person names or `gcloud auth application-default login` wrote, else the metadata server of a cloud VM."""
        named = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
        path = named or os.path.join(os.environ["APPDATA"] if os.name == "nt" else os.path.expanduser("~/.config"),
                                     "gcloud", "application_default_credentials.json")
        try:
            with open(path) as f:
                creds = json.load(f)
        except FileNotFoundError:
            if named:
                raise AuthError(f"GOOGLE_APPLICATION_CREDENTIALS names {path}, which does not exist") from None
            creds = None
        except (OSError, ValueError) as e:
            raise AuthError(f"cannot read the Google credentials in {path}: {e}") from e
        if creds is None:
            req = urllib.request.Request(METADATA, headers={"Metadata-Flavor": "Google"})
            fix = ("no Google credentials: run `gcloud auth application-default login` "
                   "or set GOOGLE_APPLICATION_CREDENTIALS")
        elif creds.get("type") == "authorized_user":
            keys = ("client_id", "client_secret", "refresh_token")
            form = {"grant_type": "refresh_token", **{k: creds.get(k) for k in keys}}
            req = urllib.request.Request(TOKEN_URI, urllib.parse.urlencode(form).encode())
            fix = f"Google refused the credentials in {path}: run `gcloud auth application-default login` again"
        elif creds.get("type") == "service_account":
            try:
                now, aud = int(time.time()), creds["token_uri"]
                claims = {"iss": creds["client_email"], "scope": "https://www.googleapis.com/auth/cloud-platform",
                          "aud": aud, "iat": now, "exp": now + 3600}
                form = {"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                        "assertion": jwt(claims, creds["private_key"])}
            except (KeyError, ValueError, IndexError) as e:
                raise AuthError(f"cannot read the service account key in {path}: {e!r}") from e
            req = urllib.request.Request(aud, urllib.parse.urlencode(form).encode())
            fix = f"Google refused the service account key in {path}: create a new key for the account"
        else:
            raise AuthError(f"Google credentials of type {creds.get('type')!r} in {path} are not supported: "
                            "use a user login or a service account key")
        try:
            with self.open(req, timeout=3 if creds is None else 30) as resp:
                got = json.load(resp)
            return got["access_token"], got["expires_in"]
        except (OSError, ValueError, KeyError) as e:  # the error names the status or the field, never a secret
            raise AuthError(f"{fix} ({e})") from e

    def stream(self, body, betas, on_text, retries=RETRIES):
        """One streamed request, joined into the final message (a plain dict)."""
        try:
            resp = self.send(*self.post(body, betas), retries)
        except AuthError:
            if not (self.vertex and self.token):
                raise
            self.token = None  # revoked or expired early: one more try with a new token
            resp = self.send(*self.post(body, betas), retries)
        with resp:
            try:
                return accumulate(resp, on_text)
            except (OSError, http.client.HTTPException) as e:  # never retried: text may have been shown
                raise Unreachable(f"the stream broke off: {e}") from e

    def send(self, url, headers, data, retries):
        """The open response. Like the SDK: two retries on 408, 409, 429, 5xx or a lost connection."""
        for attempt in range(retries + 1):
            try:
                return self.open(urllib.request.Request(url, data, headers), timeout=TIMEOUT)
            except urllib.error.HTTPError as e:
                err, hints = api_error(e), e.headers
                retry = {"true": True, "false": False}.get(  # the server can say
                    hints.get("x-should-retry"), e.code in (408, 409, 429) or e.code >= 500)
            except (OSError, http.client.HTTPException) as e:
                err, hints, retry = unreachable(e), {}, True
            if not retry or attempt == retries:
                raise err
            self.sleep(pause(attempt, hints))


def pause(attempt, hints):
    """Seconds before the next try: what the server asks for, else 0.5 s doubling up to 8 s, less up to a quarter."""
    for name, unit in (("retry-after-ms", 0.001), ("retry-after", 1)):
        try:
            after = float(hints.get(name)) * unit
            break
        except (TypeError, ValueError):
            pass
    else:
        date = email.utils.parsedate_tz(hints.get("retry-after") or "")
        after = date and email.utils.mktime_tz(date) - time.time()
    if after and after > 0:
        return min(after, 4294967.0)
    return min(0.5 * 2 ** attempt, 8.0) * (1 - 0.25 * random.random())


def failure(status, message):
    """The SDK's sorting: 401 is a sign-in failure, 429 a rate limit, anything else a plain status."""
    kind = {401: AuthError, 429: RateLimited}.get(status)
    return kind(message) if kind else StatusError(status, message)


def api_error(e):
    with e:  # frees the connection
        raw = e.read().decode(errors="replace")
    try:
        return failure(e.code, json.loads(raw)["error"]["message"])
    except (ValueError, KeyError, TypeError):
        return failure(e.code, raw.strip() or f"HTTP {e.code} {e.reason}")


def unreachable(e):
    reason = getattr(e, "reason", e)
    if getattr(reason, "verify_code", None) == 20:  # unable to get local issuer certificate
        return Unreachable("TLS: this Python has no root certificates. On a python.org build for macOS, "
                           "run \"Install Certificates.command\" in its folder under /Applications.")
    return Unreachable(str(reason) or type(reason).__name__)


def events(lines):
    """The data of each server-sent event. An error event's data has the type "error" too."""
    data = []
    for raw in lines:
        line = raw.decode().rstrip("\r\n")
        if line.startswith("data:"):
            data.append(line[6:] if line.startswith("data: ") else line[5:])
        elif not line and data:
            yield "\n".join(data)
            data = []
    if data:
        yield "\n".join(data)


def accumulate(lines, on_text):
    """The final message, joined as the SDK joined it. Blocks and deltas of unknown types pass through as sent."""
    msg, tool_json = None, {}
    for data in events(lines):
        e = json.loads(data)
        kind = e.get("type")
        if kind == "error":
            err = e.get("error") or {}
            raise failure(STATUS.get(err.get("type"), 500), err.get("message") or data)
        if kind == "message_start":
            msg = e["message"]
        elif kind == "content_block_start":
            msg["content"].append(e["content_block"])
        elif kind == "content_block_delta":
            i, d = e["index"], e["delta"]
            b, pair = msg["content"][i], (d.get("type"), msg["content"][i].get("type"))
            if pair == ("text_delta", "text"):
                b["text"] += d["text"]
                on_text(d["text"])
            elif pair == ("thinking_delta", "thinking"):
                b["thinking"] += d["thinking"]
            elif pair == ("signature_delta", "thinking"):
                b["signature"] = d["signature"]
            elif pair[0] == "input_json_delta":
                tool_json[i] = tool_json.get(i, "") + d["partial_json"]
            elif pair == ("citations_delta", "text"):
                b["citations"] = (b.get("citations") or []) + [d["citation"]]
            elif pair == ("compaction_delta", "compaction"):
                b.update(content=d.get("content"), encrypted_content=d.get("encrypted_content"))
        elif kind == "message_delta":
            msg.update({k: e["delta"].get(k) for k in ("stop_reason", "stop_sequence", "stop_details")})
            msg["usage"].update({k: v for k, v in (e.get("usage") or {}).items() if v is not None})
    if msg is None or msg.get("stop_reason") is None:  # the SDK took a cut-off reply for a finished one
        raise Unreachable("the stream broke off before the reply was complete")
    for i, raw in tool_json.items():
        try:
            msg["content"][i]["input"] = json.loads(raw)
        except ValueError:
            pass  # cut off mid-call; the loop never runs it
    msg["content"] = [{k: v for k, v in b.items() if v is not None} for b in msg["content"]]
    return msg


def unseam(messages):
    """The history without `fallback` marker blocks, which the API rejects; a turn left empty goes."""
    out = [{**m, "content": [b for b in m["content"] if b.get("type") != "fallback"]}
           if isinstance(m["content"], list) else m for m in messages]
    return [m for m in out if m["content"] or m["role"] != "assistant"]


def plain(u):
    return {"in": u.get("input_tokens") or 0, "out": u.get("output_tokens") or 0,
            "read": u.get("cache_read_input_tokens") or 0, "write": u.get("cache_creation_input_tokens") or 0}


def jwt(claims, pem):
    """An RS256 JWT, signed in pure Python, as the standard library has no RSA: n and d from the PKCS#8 key,
    PKCS#1 v1.5 padding around the SHA-256 DigestInfo, then m^d mod n."""
    b64 = lambda raw: base64.urlsafe_b64encode(raw).rstrip(b"=")
    signed = b64(b'{"alg":"RS256","typ":"JWT"}') + b"." + b64(json.dumps(claims).encode())
    der = base64.b64decode("".join(line for line in pem.splitlines() if not line.startswith("-----")))
    key = der_items(der_items(der_items(der_items(der)[0])[2])[0])  # PrivateKeyInfo > OCTET STRING > RSAPrivateKey
    n, d = int.from_bytes(key[1], "big"), int.from_bytes(key[3], "big")
    digest = bytes.fromhex("3031300d060960864801650304020105000420") + hashlib.sha256(signed).digest()
    size = (n.bit_length() + 7) // 8
    padded = int.from_bytes(b"\0\1" + b"\xff" * (size - len(digest) - 3) + b"\0" + digest, "big")
    return (signed + b"." + b64(pow(padded, d, n).to_bytes(size, "big"))).decode()


def der_items(data):
    """The contents of each DER element in a row of them."""
    out, i = [], 0
    while i < len(data):
        size, i = data[i + 1], i + 2
        if size & 0x80:  # long form: the low bits count the length bytes
            size, i = int.from_bytes(data[i:i + (size & 0x7f)], "big"), i + (size & 0x7f)
        out.append(data[i:i + size])
        i += size
    return out
