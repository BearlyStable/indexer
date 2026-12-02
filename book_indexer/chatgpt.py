"""Official Sign in with ChatGPT plan-usage flow for a locally installed client."""

import argparse
import base64
from hashlib import sha256
from http.client import HTTPException, HTTPSConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import secrets
from time import monotonic, time
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import uuid4
import webbrowser

from .suggest import request_json


ISSUER = "https://auth.openai.com"
RESOURCE = "https://api.openai.com/v1"
GRANT = "chatgpt.tokens.use.direct"


def auth_request(route, fields):
    connection = HTTPSConnection("auth.openai.com", timeout=25)
    try:
        connection.request("POST", route, body=urlencode(fields),
                           headers={"Content-Type": "application/x-www-form-urlencoded"})
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError(f"ChatGPT authorization returned HTTP {response.status}. Run pdf2index-chatgpt login.")
        data = response.read(131073)
        if len(data) > 131072:
            raise ValueError("Oversized authorization response")
        return json.loads(data) if data else {}
    finally:
        connection.close()


class Account:
    def __init__(self, name):
        try:
            import keyring
            from cryptography.fernet import Fernet
            from filelock import FileLock
        except ImportError as error:
            raise ValueError('Install ChatGPT support with python -m pip install ".[chatgpt]"') from error
        self.name = name or "default"
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,50}", self.name):
            raise ValueError("Choose an account label with 1–50 letters, digits, underscores or hyphens")
        directory = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".config") / "pdf2index" / "chatgpt"
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = directory / (sha256(self.name.encode()).hexdigest() + ".session")
        self.lock = FileLock(directory / "accounts.lock", timeout=15)
        # Only a small encryption key and host ID go in the OS keychain. Windows
        # Credential Manager limits the size of a single credential blob.
        with self.lock:
            try:
                entry = keyring.get_password("pdf2index-chatgpt", "host")
                if not entry:
                    if any(directory.glob("*.session")):
                        raise ValueError("The saved accounts need their original OS keychain")
                    entry = json.dumps([uuid4().urn, Fernet.generate_key().decode("ascii")])
                    keyring.set_password("pdf2index-chatgpt", "host", entry)
            except keyring.errors.KeyringError as error:
                raise ValueError("Unlock the operating-system keychain for ChatGPT setup") from error
        self.host, key = json.loads(entry)
        self.cipher = Fernet(key)

    def read(self):
        from cryptography.fernet import InvalidToken
        if not self.path.exists():
            return {}
        try:
            return json.loads(self.cipher.decrypt(self.path.read_bytes()))
        except InvalidToken as error:
            raise ValueError("Could not decrypt the saved ChatGPT account") from error

    def write(self, record):
        from .cli import atomic_write
        sealed = self.cipher.encrypt(json.dumps(record).encode()).decode("ascii")
        atomic_write(self.path, lambda stream: stream.write(sealed), "ascii")

    def access_token(self):
        with self.lock:
            record = self.read()
            if not record.get("refresh_token"):
                raise ValueError(f"Run pdf2index-chatgpt login --account {self.name} before building")
            if time() + 60 >= record["expires_at"]:
                result = auth_request("/api/accounts/oauth/token", {
                    "grant_type": "refresh_token", "client_id": record["client_id"],
                    "refresh_token": record["refresh_token"], "resource": RESOURCE})
                record.update(token_fields(result, record["scopes"]))
                self.write(record)
            return record["access_token"]


def token_fields(result, previous_scopes=""):
    scopes = result.get("scope", previous_scopes)
    if GRANT not in scopes.split() or result.get("token_type", "").lower() != "bearer":
        raise ValueError("ChatGPT plan usage was not authorized")
    if not result.get("access_token") or not result.get("refresh_token") or int(result.get("expires_in", 0)) <= 0:
        raise ValueError("Incomplete ChatGPT authorization")
    return dict(access_token=result["access_token"], refresh_token=result["refresh_token"],
                expires_at=time() + int(result["expires_in"]), scopes=scopes)


def browser_grant(account, previous):
    state, nonce, verifier = (secrets.token_urlsafe(32) for _ in range(3))
    callback = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # Callback URLs contain one-time credentials.

        def do_GET(self):
            url = urlsplit(self.path)
            params = parse_qs(url.query)
            if url.path != "/auth/callback" or params.get("state") != [state]:
                self.send_error(400)
                return
            callback.update(params)
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"Return to the terminal to check sign-in.")

    with HTTPServer(("127.0.0.1", 0), Handler) as listener:
        listener.timeout = 1
        redirect = f"http://127.0.0.1:{listener.server_port}/auth/callback"
        fields = dict(client_id=previous.get("client_id", "dynamic_agent_client"),
                      ext_agent_host_id=account.host, response_type="code", redirect_uri=redirect,
                      scope=f"openid profile email offline_access resource.invoke {GRANT}", resource=RESOURCE,
                      state=state, nonce=nonce, code_challenge_method="S256",
                      code_challenge=base64.urlsafe_b64encode(sha256(verifier.encode()).digest()).decode().rstrip("="))
        if not previous:
            fields["agent_name_hint"] = "Book Indexer"
        if not webbrowser.open(ISSUER + "/api/accounts/authorize?" + urlencode(fields)):
            raise ValueError("Could not open the system browser for sign-in")
        deadline = monotonic() + 300
        while not callback and monotonic() < deadline:
            listener.handle_request()
    if "error" in callback or len(callback.get("code", [])) != 1:
        raise ValueError("ChatGPT sign-in declined or timed out")
    clients = callback.get("client_id", [previous.get("client_id")])
    if (len(clients) != 1 or not clients[0] or clients[0] == "dynamic_agent_client"
            or previous and clients[0] != previous["client_id"]):
        raise ValueError("Unexpected ChatGPT client registration")
    client = clients[0]
    result = auth_request("/api/accounts/oauth/token", dict(grant_type="authorization_code", client_id=client,
                          code=callback["code"][0], code_verifier=verifier, redirect_uri=redirect, resource=RESOURCE))
    import jwt
    try:
        signing_key = jwt.PyJWKClient(ISSUER + "/.well-known/jwks.json").get_signing_key_from_jwt(result["id_token"])
        identity = jwt.decode(result["id_token"], signing_key.key, algorithms=["RS256"], audience=client,
                              issuer=ISSUER, options={"require": ["sub", "nonce", "exp", "iss", "aud"]})
    except jwt.PyJWTError as error:
        raise ValueError("Could not verify the ChatGPT identity") from error
    if identity["nonce"] != nonce or previous and identity["sub"] != previous["subject"]:
        raise ValueError("ChatGPT identity does not match this sign-in attempt")
    return dict(client_id=client, subject=identity["sub"], **token_fields(result))


class ChatGPTPlan:
    provider = "ChatGPT"

    def __init__(self, model, account, timeout):
        self.model, self.timeout = model, timeout
        self.account = Account(account)

    def complete(self, messages, schema):
        from openai import OpenAI, OpenAIError
        try:
            with OpenAI(api_key=self.account.access_token(), base_url=RESOURCE, max_retries=0,
                        timeout=self.timeout) as client:
                with client.responses.create(model=self.model, instructions=messages[0]["content"],
                                             input=[messages[1]], store=False, stream=True,
                                             tools=[]) as events:
                    text = ""
                    for event in events:
                        if event.type == "response.output_text.delta":
                            text += event.delta
                            if len(text) > 8192:
                                raise ValueError("Oversized headings response")
                        elif event.type == "response.completed":
                            return text
                        elif event.type in {"error", "response.failed", "response.incomplete"}:
                            break
        except OpenAIError as error:
            raise ValueError("ChatGPT inference failed") from error
        raise ValueError("Incomplete ChatGPT response")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="pdf2index-chatgpt", description="Manage ChatGPT plan access for pdf2index")
    parser.add_argument("action", choices=("login", "models", "logout"))
    parser.add_argument("--account", default="default", help="local registration label")
    args = parser.parse_args(argv)
    try:
        account = Account(args.account)
        if args.action == "models":
            catalog = request_json(HTTPSConnection("api.openai.com", timeout=25), "/v1/models",
                                   headers={"Authorization": "Bearer " + account.access_token()})
            for model in catalog["models"]:
                if model.get("visibility") == "list":
                    print(model["slug"])
            return 0
        with account.lock:
            previous = account.read()
            if args.action == "login":
                print(f"Continue with ChatGPT in your browser for account {account.name}.", flush=True)
                account.write(browser_grant(account, previous))
                print(f"ChatGPT plan access is ready for {account.name}.")
            elif previous.get("refresh_token"):
                try:
                    auth_request("/api/accounts/oauth/revoke", dict(token=previous["refresh_token"],
                                 token_type_hint="refresh_token", client_id=previous["client_id"]))
                except (OSError, ValueError, HTTPException) as error:
                    raise ValueError("Signed out locally. Remote revocation could not be confirmed. "
                                     "Disconnect this app in ChatGPT settings.") from error
                finally:
                    account.write({key: previous[key] for key in ("client_id", "subject")})
                print(f"Signed out {account.name}.")
        return 0
    except (OSError, ValueError, KeyError, HTTPException, ImportError) as error:
        parser.exit(1, f"ChatGPT setup failed: {error}\n")
