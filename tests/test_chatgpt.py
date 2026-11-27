import base64
from contextlib import nullcontext
from hashlib import sha256
from importlib.util import find_spec
import os
from tempfile import TemporaryDirectory
import threading
from time import time
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen

from book_indexer import chatgpt


class ChatGPTTests(unittest.TestCase):
    @unittest.skipUnless(find_spec("keyring") and find_spec("cryptography") and find_spec("filelock"),
                         "ChatGPT optional account dependencies")
    def test_account_storage_is_encrypted_and_separate_for_each_registration(self):
        credentials = {}
        with TemporaryDirectory() as root, patch.dict(os.environ, LOCALAPPDATA=root), \
                patch("keyring.get_password", side_effect=lambda service, key: credentials.get((service, key))), \
                patch("keyring.set_password", side_effect=lambda service, key, value:
                      credentials.update({(service, key): value})):
            first = chatgpt.Account("first")
            first.write({"refresh_token": "synthetic-only"})
            other = chatgpt.Account("second")
            self.assertEqual(first.host, other.host)
            self.assertEqual(other.read(), {})
            self.assertNotIn(b"synthetic-only", first.path.read_bytes())
            self.assertEqual(chatgpt.Account("first").read(), {"refresh_token": "synthetic-only"})

    def test_refresh_rotation_and_expired_or_missing_grant(self):
        account = chatgpt.Account.__new__(chatgpt.Account)
        account.lock = nullcontext()
        account.name = "test"
        account.read = Mock(return_value=dict(client_id="issued", refresh_token="old",
                                              expires_at=5, scopes=chatgpt.GRANT))
        account.write = Mock()
        result = dict(token_type="Bearer", access_token="renewed", refresh_token="rotated", expires_in=3600)
        with patch.object(chatgpt, "auth_request", return_value=result) as request:
            self.assertEqual(account.access_token(), "renewed")
            self.assertEqual(account.access_token(), "renewed")
        request.assert_called_once()
        self.assertEqual(request.call_args.args[1]["client_id"], "issued")
        self.assertEqual(account.write.call_args.args[0]["refresh_token"], "rotated")
        with self.assertRaises(ValueError):
            chatgpt.token_fields(dict(result, scope="openid"))

    @unittest.skipUnless(find_spec("jwt") and find_spec("cryptography"), "ChatGPT optional JWT dependencies")
    def test_browser_login_validates_callback_pkce_id_token_and_grant(self):
        import jwt
        from cryptography.hazmat.primitives.asymmetric.rsa import generate_private_key
        private = generate_private_key(public_exponent=65537, key_size=2048)
        authorization = {}
        account = Mock(host="urn:uuid:synthetic")
        account.name = "test"

        def open_browser(url):
            query = parse_qs(urlsplit(url).query)
            authorization.update({key: value[0] for key, value in query.items()})
            callback = authorization["redirect_uri"] + "?" + urlencode({
                "code": "test", "state": authorization["state"], "client_id": "issued"})
            def visit():
                with urlopen(callback, timeout=5) as response:
                    response.read()
            threading.Thread(target=visit, daemon=True).start()
            return True

        def exchange(route, grant):
            self.assertEqual(grant["client_id"], "issued")
            self.assertEqual(grant["redirect_uri"], authorization["redirect_uri"])
            self.assertEqual(authorization["code_challenge"], base64.urlsafe_b64encode(
                sha256(grant["code_verifier"].encode()).digest()).decode().rstrip("="))
            token = jwt.encode(dict(iss=chatgpt.ISSUER, aud="issued", sub="fixture", exp=int(time()) + 300,
                                    nonce=authorization["nonce"]), private, algorithm="RS256")
            return dict(id_token=token, token_type="Bearer", access_token="test", refresh_token="rotating",
                        expires_in=3600, scope=chatgpt.GRANT)

        with patch("webbrowser.open", side_effect=open_browser), patch.object(chatgpt, "auth_request", exchange), \
                patch.object(jwt, "PyJWKClient") as keys:
            keys.return_value.get_signing_key_from_jwt.return_value.key = private.public_key()
            self.assertEqual(chatgpt.browser_grant(account, {})["subject"], "fixture")
            with self.assertRaisesRegex(ValueError, "identity"):
                chatgpt.browser_grant(account, {"client_id": "issued", "subject": "other"})

    @unittest.skipUnless(find_spec("openai"), "ChatGPT optional inference dependency")
    def test_plan_inference_requires_completed_stream(self):
        from types import SimpleNamespace
        with patch.object(chatgpt, "Account"), patch("openai.OpenAI") as sdk:
            provider = chatgpt.ChatGPTPlan("test-model", "test", 30)
            create = sdk.return_value.__enter__.return_value.responses.create
            piece = SimpleNamespace(type="response.output_text.delta", delta='{"headings":[]}')
            messages = [dict(role="system", content="rubric"), dict(role="user", content="excerpt")]
            create.return_value = nullcontext([piece])
            with self.assertRaisesRegex(ValueError, "Incomplete"):
                provider.complete(messages, {})
            create.return_value = nullcontext([piece, SimpleNamespace(type="response.completed")])
            self.assertEqual(provider.complete(messages, {}), '{"headings":[]}')
            self.assertEqual(create.call_args.kwargs, dict(model="test-model", instructions="rubric",
                             input=[messages[1]], store=False, stream=True, tools=[]))
