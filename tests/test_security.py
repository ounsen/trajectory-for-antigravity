from __future__ import annotations

import hashlib
import http.server
import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from src import server, trajectory, ui_builder
from src.redact import redact_secrets, redact_value


class TestSecurity(unittest.TestCase):
    def setUp(self) -> None:
        trajectory.clear_caches()

    def test_validate_conversation_id_accepts_uuid_only(self) -> None:
        valid = "12345678-1234-1234-1234-123456789abc"
        self.assertEqual(trajectory.validate_conversation_id(valid), valid)
        self.assertEqual(trajectory.validate_conversation_id(f"  {valid}  "), valid)

        bad_ids = [
            "",
            "../other",
            "..\\..\\Windows\\System32",
            "/etc/passwd",
            "C:\\Users\\foo",
            "12345678-1234-1234-1234-123456789abc/../evil",
            "12345678-1234-1234-1234-123456789ABC",
            "12345678-1234-1234-1234-123456789abg",
            "not-a-uuid",
        ]
        for bad in bad_ids:
            with self.assertRaises(ValueError, msg=f"Should reject {bad!r}"):
                trajectory.validate_conversation_id(bad)

    def test_path_traversal_rejected_in_server_tools(self) -> None:
        for bad in ("../secret", "/etc/passwd", "C:\\Windows\\win.ini"):
            r1 = server.open_trajectory(bad)
            self.assertTrue(r1["isError"])
            r2 = server.app_get_trajectory(bad)
            self.assertTrue(r2["isError"])
            r3 = server.app_get_step_detail(bad, 0)
            self.assertTrue(r3["isError"])
            r4 = server.app_search_trajectory(bad, "test")
            self.assertTrue(r4["isError"])
            r5 = server.app_export_trajectory(bad)
            self.assertTrue(r5["isError"])

        r_neg = server.app_get_step_detail("12345678-1234-1234-1234-123456789abc", -1)
        self.assertTrue(r_neg["isError"])

    def test_file_uri_validation_windows_posix_and_rejects_smb(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            existing = Path(tmp) / "hello world.txt"
            existing.write_text("ok", encoding="utf-8")

            uri = trajectory._path_to_file_uri(str(existing), check_exists=True)
            self.assertIsNotNone(uri)
            assert uri is not None
            self.assertTrue(uri.startswith("file:///"))
            self.assertIn("hello%20world.txt", uri)

            missing = Path(tmp) / "does_not_exist.txt"
            self.assertIsNone(trajectory._path_to_file_uri(str(missing), check_exists=True))

            self.assertEqual(
                trajectory._path_to_file_uri("C:\\Users\\a b\\file.py", check_exists=False),
                "file:///C:/Users/a%20b/file.py",
            )
            self.assertEqual(
                trajectory._path_to_file_uri("/home/user/my file.py", check_exists=False),
                "file:///home/user/my%20file.py",
            )
            self.assertEqual(
                trajectory._path_to_file_uri("file://localhost/home/user/a.py", check_exists=False),
                "file:///home/user/a.py",
            )

            rejected = [
                "file://evil.host/share/secret.txt",
                "file://192.168.1.5/c$/secret.txt",
                "\\\\evil.host\\share\\secret.txt",
                "//evil.host/share/secret.txt",
                "http://example.com/file.py",
                "javascript:alert(1)",
                "file:///tmp/a.txt?x=1",
                "file:///tmp/a.txt#frag",
                "relative/path.txt",
                "/tmp/bad\x00path.txt",
                "file:///tmp/a%00b.txt",
                "file:///tmp/a%0ab.txt",
                "file:///C:/Users/../../Windows/win.ini",
                "/tmp/../etc/passwd",
            ]
            for raw in rejected:
                self.assertIsNone(
                    trajectory._path_to_file_uri(raw, check_exists=False),
                    msg=f"Should reject {raw!r}",
                )

    def test_loopback_address_validation_prevents_ssrf(self) -> None:
        self.assertEqual(trajectory.validate_loopback_address("127.0.0.1:5387"), "127.0.0.1:5387")
        self.assertEqual(trajectory.validate_loopback_address("localhost:5387"), "localhost:5387")
        self.assertEqual(trajectory.validate_loopback_address("[::1]:5387"), "[::1]:5387")
        self.assertEqual(trajectory.validate_loopback_address("127.0.0.1"), "127.0.0.1")

        bad_addrs = [
            "",
            "example.com:5387",
            "169.254.169.254",
            "10.0.0.1:5387",
            "127.0.0.1@evil.com:5387",
            "http://127.0.0.1:5387",
            "127.0.0.1:5387/extra",
            "localhost:99999",
            "localhost:5387?a=1",
            "localhost:5387#x",
        ]
        for bad in bad_addrs:
            self.assertIsNone(trajectory.validate_loopback_address(bad), msg=f"Should reject {bad!r}")

    def test_secret_redaction_patterns(self) -> None:
        sample = "\n".join(
            [
                "OPENAI_API_KEY=sk-proj-1234567890abcdefghij1234567890",
                "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abc123def456ghi789",
                "gh=ghp_1234567890abcdefghijklmnop",
                "aws=AKIAIOSFODNN7EXAMPLE",
                "stripe=sk_live_1234567890abcdef1234",
                "db=https://admin:superSecretPass@db.internal/app",
                "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA\n-----END RSA PRIVATE KEY-----",
                '{"CSRF_TOKEN": "abcdef1234567890"}',
            ]
        )
        redacted, count = redact_secrets(sample)
        self.assertGreaterEqual(count, 8)
        for leaked in (
            "sk-proj-",
            "eyJhbGci",
            "ghp_1234",
            "AKIAIOSFODNN7EXAMPLE",
            "sk_live_1234",
            "superSecretPass",
            "MIIEowIBAAKCAQEA",
            "abcdef1234567890",
        ):
            self.assertNotIn(leaked, redacted)

        obj = {
            "a": "Bearer mySecretBearerToken123456",
            "b": ["ghp_1234567890abcdefghijklmnop"],
            "OPENAI_API_KEY": "custom-unprefixed-secret-9999",
            "dbPassword": "anotherCustomPassword",
            "Cookie": "session_id=abcdef1234567890",
            "api_keys": ["custom_raw_key_12345678"],
            "cookies": ["sid=abcdef1234567890"],
            "tokens": ["raw_session_tok_987654"],
            "input_tokens": 12345,
            "pwd": "/srv/projects/demo/trajectory",
            "tokenizer": "cl100k_base",
        }
        clean_obj, n = redact_value(obj)
        self.assertGreaterEqual(n, 8)
        self.assertEqual(clean_obj["OPENAI_API_KEY"], "[REDACTED]")
        self.assertEqual(clean_obj["dbPassword"], "[REDACTED]")
        self.assertEqual(clean_obj["Cookie"], "[REDACTED]")
        self.assertEqual(clean_obj["api_keys"], ["[REDACTED]"])
        self.assertEqual(clean_obj["cookies"], ["[REDACTED]"])
        self.assertEqual(clean_obj["tokens"], ["[REDACTED]"])
        self.assertEqual(clean_obj["input_tokens"], 12345)
        self.assertEqual(clean_obj["pwd"], "/srv/projects/demo/trajectory")
        self.assertEqual(clean_obj["tokenizer"], "cl100k_base")
        dumped = json.dumps(clean_obj)
        self.assertNotIn("mySecretBearerToken123456", dumped)
        self.assertNotIn("custom-unprefixed-secret-9999", dumped)
        self.assertNotIn("custom_raw_key_12345678", dumped)
        self.assertNotIn("raw_session_tok_987654", dumped)

        extra_cases = [
            ('PASSWORD="my secret pass with spaces"', "my secret pass"),
            ("Cookie: sid=topsecretcookie12345; theme=dark", "topsecretcookie12345"),
            ("Set-Cookie: auth=anothersecret98765; HttpOnly", "anothersecret98765"),
            ('Set-Cookie: sid="abcdef1234567890"; HttpOnly', "abcdef1234567890"),
            ('Cookie: sid="quotedcookie987654"; theme="dark"', "quotedcookie987654"),
            ("Authorization: Token my_drf_token_12345678", "my_drf_token_12345678"),
            ("Authorization: ApiKey pubid:super_secret_key_999", "super_secret_key_999"),
            ("Authorization: Api-Key my_hyphen_key_12345", "my_hyphen_key_12345"),
            ('{"Authorization": "Token json_tok_123456789"}', "json_tok_123456789"),
            ('{"Set-Cookie": "sid=\\"escaped_cookie_123456\\"; HttpOnly"}', "escaped_cookie_123456"),
            ("-----BEGIN RSA PRIVATE KEY----- MIIEowIBAAKCAQEA1234567890abcdef MIIE…", "MIIEowIBAAKCAQEA"),
            ('{"key": "-----BEGIN PRIVATE KEY-----\\nMIIEowIBAAKCAQEA1234567890abcdef\\nMIIE…"}', "MIIEowIBAAKCAQEA"),
            ("-----BEGIN RSA PRIVATE KEY-----\nProc-Type: 4,ENCRYPTED\nDEK-Info: AES-128-CBC,AABB\n\nMIIEowIBAAKCAQEA1234567890\nMIIE…", "MIIEowIBAAKCAQEA"),
            ('{"Authorization": "Basic dXNlcjpwYXNzMTIzNA=="}', "dXNlcjpwYXNzMTIzNA"),
            ('{"Cookie": "sessionid=supersecretcookie123456"}', "supersecretcookie123456"),
            ('{"X-API-Key": "my_custom_api_key_value_999"}', "my_custom_api_key_value_999"),
            (
                "Authorization: AWS4-HMAC-SHA256 Credential=AKIAIOSFODNN7EXAMPLE/20261209/us-east-1/s3/aws4_request, SignedHeaders=host, Signature=abcdef0123456789abcdef0123456789",
                "abcdef0123456789",
            ),
            (
                '{"Authorization": "AWS4-HMAC-SHA256 Credential=AKIAIOSFODNN7EXAMPLE/20261209, Signature=deadbeef1234567890"}',
                "deadbeef1234567890",
            ),
            (
                "https://s3.amazonaws.com/bucket/key?X-Amz-Signature=9876543210abcdef1234&X-Amz-Expires=60",
                "9876543210abcdef1234",
            ),
            ('PASSWORD="my super secret with spaces', "my super secret"),
            ('PASSWORD="truncated secret with spaces…\nnext_line_safe', "truncated secret"),
            ("PASSWORD=\"it's a super secret", "super secret"),
            ("PASSWORD='don\"t leak this secret", "leak this secret"),
            ('PASSWORD="escaped \\" quote truncated secret', "truncated secret"),
            ('{"cmd": "export PASSWORD=\\"supersecret123456\\""}', "supersecret123456"),
            ('{"cmd": "PASSWORD=\\"my secret pass with spaces\\""}', "my secret pass"),
            ('{"Cookie": "sessionid=topsecretcookie123456…', "topsecretcookie123456"),
            ('{"Authorization": "AWS4-HMAC-SHA256 Credential=foo, Signature=deadbeef1234567890…', "deadbeef1234567890"),
            ('{"Authorization": "Digest username=admin, response=0123456789abcdef…', "0123456789abcdef"),
            ('{"key": "-----BEGIN RSA PRIVATE KEY-----\\r\\nMIIEowIBAAKCAQEA1234567890abcdef\\r\\nMIIE…"}', "MIIEowIBAAKCAQEA"),
            ("-----BEGIN PGP PRIVATE KEY BLOCK-----\nVersion: GnuPG\n\nlQOYBG1234567890abcd\n-----END PGP PRIVATE KEY BLOCK-----", "lQOYBG1234567890abcd"),
            ("https://mygittoken12345@dev.azure.com/org/repo", "mygittoken12345"),
            ("Authorization: Bearer my!secret$token", "my!secret$token"),
            ("Api-Key: secret_value_12345", "secret_value_12345"),
            ("Cookie=sessionid=secret12345", "secret12345"),
            ("https://acct.blob.core.windows.net/c/b?sv=2022&sig=abCD1234%2Fefgh5678%3D&se=2026", "abCD1234"),
            ("PASSPHRASE=my_long_passphrase", "my_long_passphrase"),
            ("SESSION_ID=sess_abcdef123456", "sess_abcdef123456"),
            ("CONNECTION_STRING=Server=db;Pwd=supersecret;", "supersecret"),
            ("AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY", "wJalrXUtnFEMI"),
            ("SECRET_KEY_BASE=0123456789abcdef0123456789abcdef", "0123456789abcdef"),
            ("OPENAI_API_KEY_PROD=my_custom_prod_secret_987654", "my_custom_prod_secret"),
            ("ENCRYPTION_KEY=super_secret_aes_key_1234567890", "super_secret_aes_key"),
            ("SIGNING_KEY=hmac_signing_key_abcdef123456", "hmac_signing_key"),
            ("endpoint=whsec_1234567890abcdefghijklmnopqrstuvwxyz", "whsec_1234567890"),
            ("key=sk-svcacct-1234567890abcdefghijklmnopqrstuv", "sk-svcacct-"),
            ("key=sk-or-v1-1234567890abcdef1234567890abcdef", "sk-or-v1-"),
            ("key=gsk_1234567890abcdefghijklmnopqrstuvwxyz1234", "gsk_1234567890"),
            ("key=SG.abcdefghijklmnop123456.qrstuvwxyz9876543210abcdef", "SG.abcdefgh"),
            ("url=redis://:SuperSecretRedisPass123@127.0.0.1:6379/0", "SuperSecretRedisPass123"),
            ("Proxy-Authorization: Basic dXNlcjpwYXNzMTIzNA==", "dXNlcjpwYXNzMTIzNA"),
            ('Authorization: Hawk id="dh37fgj492je", mac="6R4rV5iE+NPoym+WwjeHzjAGXUtLNIxmo1vpMofpLAE="', "6R4rV5iE"),
            (r'{"body": "{\"password\": \"SuperSecretPass123\", \"api_key\": \"MyCustomKey987654\"}"}', "SuperSecretPass123"),
            ("Cookie=sid=first12345678; auth=secondSecret98765432", "secondSecret98765432"),
            ('PASSWORD="hunter2"', "hunter2"),
            ("DB_PASSWORD=hunter2", "hunter2"),
            ("PASSWORD=!SuperSecretPass123", "SuperSecretPass123"),
            ("PASSWORD=mySecret(123456)", "mySecret(123456)"),
            ('Cookie=sid=first12345678; auth="secondSecret987654"', "secondSecret987654"),
            ("PASSWORD='first_line_secret\nsecond_line_secret_99999'", "second_line_secret_99999"),
            ("my_AKIAIOSFODNN7EXAMPLE", "AKIAIOSFODNN7EXAMPLE"),
            ("Bearer supersecretlowercaseonlytoken", "supersecretlowercaseonlytoken"),
            ("eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIiwiZW1haWwiOiJ2aWN0aW1AY29ycC5jb20i…", "eyJzdWIiOiIxMjM0NTY3ODkw"),
        ]
        for raw_case, secret_fragment in extra_cases:
            red_out, cnt = redact_secrets(raw_case)
            self.assertGreaterEqual(cnt, 1, msg=f"Failed to redact {raw_case!r}")
            self.assertNotIn(secret_fragment, red_out, msg=f"Leaked {secret_fragment!r} in {red_out!r}")

        trunc_tail, _ = redact_secrets('PASSWORD="truncated secret with spaces…\nnext_line_safe')
        self.assertIn("next_line_safe", trunc_tail)
        s3_tail, _ = redact_secrets("https://s3.amazonaws.com/b/k?X-Amz-Signature=9876543210abcdef1234&X-Amz-Expires=60")
        self.assertIn("&X-Amz-Expires=60", s3_tail)

        for safe_case in (
            "Authorization: required",
            "Set-Cookie: [REDACTED]",
            "Authorization: Token [REDACTED]",
            'PASSWORD="[REDACTED]',
            'PASSWORD="short" trailing_unrelated_text',
            'Cookie: "short" trailing',
            "Bearer authentication",
            "COOKIE_HEADER_RE = re.compile(pattern)",
            "if mask_secrets:\n    masked_args_obj = redact_value(raw_args)",
            "const tokens = tokenizeQueryString(state.search);",
            "state.selectedSessionId = explicitCid;",
            '{"tokens": "Tokens"}',
        ):
            red_safe, cnt_safe = redact_secrets(safe_case)
            self.assertEqual(cnt_safe, 0, msg=f"False positive on {safe_case!r}: {red_safe!r}")

        acronym_obj = {
            "DBPassword": "p1",
            "PGPassword": "p2",
            "SMTPPassword": "p3",
            "AWSAPIKey": "k1",
            "APIToken": "t1",
            "JWTToken": "j1",
            "DBSecret": "s1",
            "HTTPCookie": "c1",
            "SSHPrivateKey": "pk1",
            "XCSRFToken": "x1",
            "password": "hunter2",
            "pin_secret": 12345678,
            "api_key": 9876543210,
            "tokens": {"input": 100, "cache": 200, "output": 50, "tok_per_s": 10.5},
        }
        clean_acr, n_acr = redact_value(acronym_obj)
        self.assertEqual(n_acr, 13)
        for k in acronym_obj:
            if k == "tokens":
                self.assertEqual(clean_acr[k], acronym_obj[k])
            else:
                self.assertEqual(clean_acr[k], "[REDACTED]", msg=f"Failed to redact key {k}")

        t0 = time.perf_counter()
        _, c_blob = redact_secrets("a" * 50_000)
        self.assertEqual(c_blob, 0)
        self.assertLess(time.perf_counter() - t0, 0.5)

        t1 = time.perf_counter()
        redact_secrets("plain_word=1 " * 5_000)
        self.assertLess(time.perf_counter() - t1, 0.5)

        t2 = time.perf_counter()
        red_pem_spaces, c_pem_spaces = redact_secrets("-----BEGIN RSA PRIVATE KEY-----" + (" " * 20_000) + "!")
        self.assertEqual(c_pem_spaces, 1)
        self.assertTrue(red_pem_spaces.startswith("[REDACTED]"))
        self.assertLess(time.perf_counter() - t2, 0.25)

        t3 = time.perf_counter()
        red_many_begins, c_many_begins = redact_secrets("-----BEGIN RSA PRIVATE KEY-----\n" * 1500)
        self.assertEqual(c_many_begins, 1500)
        self.assertNotIn("BEGIN RSA PRIVATE KEY", red_many_begins)
        self.assertLess(time.perf_counter() - t3, 0.25)

        t4 = time.perf_counter()
        red_blank_pem, c_blank_pem = redact_secrets(
            "-----BEGIN RSA PRIVATE KEY-----\n" + ("\n" * 6000) + "MIIEowIBAAKCAQEA1234567890\n"
        )
        self.assertEqual(c_blank_pem, 1)
        self.assertNotIn("MIIEowIBAAKCAQEA1234567890", red_blank_pem)
        self.assertLess(time.perf_counter() - t4, 0.25)

        tail_pw, _ = redact_secrets('{"password": "ghp_1234567890abcdefghijklmnop REAL_TAIL_SECRET_999"}')
        self.assertNotIn("REAL_TAIL_SECRET_999", tail_pw)
        self.assertNotIn("ghp_1234567890", tail_pw)

        tail_cookie, _ = redact_secrets(
            "Cookie: eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abc123def456ghi789; sid=REAL_SID_999999"
        )
        self.assertNotIn("REAL_SID_999999", tail_cookie)

        tail_auth, _ = redact_secrets("Authorization: Token [REDACTED]tail99")
        self.assertNotIn("tail99", tail_auth)

        dict_sentinel_bypass, n_sb = redact_value({"password": "[REDACTED] real_secret_999"})
        self.assertEqual(n_sb, 1)
        self.assertEqual(dict_sentinel_bypass["password"], "[REDACTED]")

        dict_cloud, n_cloud = redact_value(
            {
                "AWS_SECRET_ACCESS_KEY": "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
                "ENCRYPTION_KEY": "aes256_key_12345678",
                "SECRET_KEY_BASE": "rails_secret_12345678",
            }
        )
        self.assertEqual(n_cloud, 3)
        self.assertEqual(dict_cloud["AWS_SECRET_ACCESS_KEY"], "[REDACTED]")
        self.assertEqual(dict_cloud["ENCRYPTION_KEY"], "[REDACTED]")
        self.assertEqual(dict_cloud["SECRET_KEY_BASE"], "[REDACTED]")

        preserves_tail, _ = redact_secrets(
            "-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAA…\nafter_text_stays_intact"
        )
        self.assertNotIn("b3BlbnNzaC1rZXktdjE", preserves_tail)
        self.assertIn("after_text_stays_intact", preserves_tail)

        dbl_escaped_pem, c_dbl = redact_secrets(
            '{"key": "-----BEGIN RSA PRIVATE KEY-----\\\\nMIIEowIBAAKCAQEA1234567890\\\\nABCDEFGH1234567890"}'
        )
        self.assertEqual(c_dbl, 1)
        self.assertNotIn("MIIEowIBAAKCAQEA1234567890", dbl_escaped_pem)
        self.assertNotIn("ABCDEFGH1234567890", dbl_escaped_pem)

        dbl_enc_pem, c_dbl_enc = redact_secrets(
            r'{"out": "{\"key\": \"-----BEGIN RSA PRIVATE KEY-----\\nProc-Type: 4,ENCRYPTED\\n\\nMIIEowIBAAKCAQEA1234567890\"}"}'
        )
        self.assertEqual(c_dbl_enc, 1)
        self.assertNotIn("Proc-Type", dbl_enc_pem)
        self.assertNotIn("MIIEowIBAAKCAQEA1234567890", dbl_enc_pem)

        dbl_crlf_pem, c_dbl_crlf = redact_secrets(
            r'{"out": "{\"key\": \"-----BEGIN RSA PRIVATE KEY-----\\r\\nProc-Type: 4,ENCRYPTED\\r\\n\\r\\nMIIEowIBAAKCAQEA9876543210\"}"}'
        )
        self.assertEqual(c_dbl_crlf, 1)
        self.assertNotIn("Proc-Type", dbl_crlf_pem)
        self.assertNotIn("MIIEowIBAAKCAQEA9876543210", dbl_crlf_pem)

        indented_pem, c_ind = redact_secrets(
            "-----BEGIN RSA PRIVATE KEY-----\n  Proc-Type: 4,ENCRYPTED\n  MIIEowIBAAKCAQEA1234567890abcdef\n  nextline1234567890\n  not base64 prose here"
        )
        self.assertEqual(c_ind, 1)
        self.assertNotIn("MIIEowIBAAKCAQEA1234567890abcdef", indented_pem)
        self.assertNotIn("nextline1234567890", indented_pem)
        self.assertIn("not base64 prose here", indented_pem)

        nested_1, c_n1 = redact_secrets('password=func(api_key="REAL_SECRET_123456")')
        self.assertEqual(c_n1, 1)
        self.assertNotIn("REAL_SECRET_123456", nested_1)

        nested_2, c_n2 = redact_secrets('secret=get_cfg(password="MySuperSecret999")')
        self.assertEqual(c_n2, 1)
        self.assertNotIn("MySuperSecret999", nested_2)

        nested_3, c_n3 = redact_secrets('password=func(api_key = "REAL_SECRET_SPACED")')
        self.assertEqual(c_n3, 1)
        self.assertNotIn("REAL_SECRET_SPACED", nested_3)

        nested_4, c_n4 = redact_secrets(r'password=func(api_key=\"REAL_SECRET_ESCAPED\")')
        self.assertEqual(c_n4, 1)
        self.assertNotIn("REAL_SECRET_ESCAPED", nested_4)

        nested_5, c_n5 = redact_secrets('password={api_key:"REAL_SECRET_BRACE"}')
        self.assertEqual(c_n5, 1)
        self.assertNotIn("REAL_SECRET_BRACE", nested_5)

        b64_in_quotes, c_b64 = redact_secrets('"PASSWORD=YWJjZGVmZ2g="')
        self.assertEqual(c_b64, 1)
        self.assertNotIn("YWJjZGVmZ2g", b64_in_quotes)

        pw_paren, c_pwp = redact_secrets("PASSWORD=mySecret(123456)")
        self.assertEqual(c_pwp, 1)
        self.assertNotIn("mySecret(123456)", pw_paren)

        dotted_1, c_d1 = redact_secrets('password=self.api_key="REAL_SECRET_DOT1"')
        self.assertEqual(c_d1, 1)
        self.assertNotIn("REAL_SECRET_DOT1", dotted_1)

        dotted_2, c_d2 = redact_secrets('token=cfg.auth.secret = "REAL_SECRET_DOT2"')
        self.assertEqual(c_d2, 1)
        self.assertNotIn("REAL_SECRET_DOT2", dotted_2)

        dotted_val, c_dv = redact_secrets('"PASSWORD=abc123.def456="')
        self.assertEqual(c_dv, 1)
        self.assertNotIn("abc123.def456", dotted_val)

    def test_mask_secrets_propagates_to_trajectory_search_and_step_detail(self) -> None:
        cid = "99999999-9999-9999-9999-999999999999"
        long_tail = "TAILSECRET987654321"
        long_secret = "sk-proj-" + ("a" * 90) + long_tail
        pad_245 = "x" * 245
        pad_80 = "y" * 80
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            logs = brain / cid / ".system_generated" / "logs"
            logs.mkdir(parents=True)
            entries = [
                {
                    "step_index": 0,
                    "type": "USER_INPUT",
                    "content": f'<USER_REQUEST>{pad_80} PASSWORD="user prompt secret past ninety six"</USER_REQUEST>',
                },
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "content": f'{pad_245} PASSWORD="quoted secret past two hundred sixty chars"',
                    "tool_calls": [
                        {
                            "name": "edit_file",
                            "args": {
                                "Path": '"/tmp/.env"',
                                "Target": '"API_KEY=oldSecret123456"',
                                "Replacement": '"API_KEY=newSuperSecret987654"',
                                "api_key": f'"custom_unprefixed_{"z" * 90}{long_tail}"',
                            },
                        }
                    ],
                },
                {
                    "step_index": 2,
                    "type": "GENERIC",
                    "content": f"Made 1 edit with Cookie: sid=hiddenCookieValue999\n{long_secret} VISIBLE_MARKER_END",
                },
            ]
            (logs / "transcript.jsonl").write_text(
                "\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8"
            )
            with mock.patch.dict(os.environ, {"TRAJECTORY_BRAIN_DIR": str(brain)}):
                traj = trajectory.build_trajectory(cid, check_file_exists=False, mask_secrets=True)
                self.assertNotIn("user prompt secret", traj["title"])
                self.assertNotIn("user prompt secret", traj["rows"][0]["text"])
                self.assertNotIn("quoted secret", traj["rows"][1]["text"])
                self.assertNotIn("newSuperSecret987654", traj["rows"][2]["args_preview"])
                self.assertNotIn("hiddenCookieValue999", traj["rows"][2]["result_preview"])

                listed = trajectory.list_sessions(limit=10, mask_secrets=True)
                self.assertEqual(len(listed["sessions"]), 1)
                self.assertNotIn("user prompt secret", listed["sessions"][0]["title"])
                rpc_list = server.handle_jsonrpc_message(
                    {
                        "jsonrpc": "2.0",
                        "id": 99,
                        "method": "tools/call",
                        "params": {"name": "app_list_sessions", "arguments": {"mask_secrets": True}},
                    }
                )
                assert rpc_list is not None
                self.assertNotIn(
                    "user prompt secret",
                    rpc_list["result"]["structuredContent"]["sessions"][0]["title"],
                )

                srch_oracle_cookie = trajectory.search_trajectory(cid, "hiddenCookieValue999", mask_secrets=True)
                self.assertEqual(srch_oracle_cookie["total_matches"], 0)
                srch_oracle_tail = trajectory.search_trajectory(cid, long_tail, mask_secrets=True)
                self.assertEqual(srch_oracle_tail["total_matches"], 0)

                srch_visible = trajectory.search_trajectory(cid, "VISIBLE_MARKER_END", mask_secrets=True)
                self.assertEqual(srch_visible["total_matches"], 1)
                snip = srch_visible["matches"][0]["snippet"]
                self.assertIn("[REDACTED]", snip)
                self.assertNotIn(long_tail, snip)
                self.assertNotIn("aaaaaaa", snip)

                srch_edit = trajectory.search_trajectory(cid, "Made 1 edit", mask_secrets=True)
                self.assertEqual(srch_edit["total_matches"], 1)
                self.assertNotIn("hiddenCookieValue999", srch_edit["matches"][0]["snippet"])

                det_call = trajectory.get_step_detail(cid, 1, check_file_exists=False, mask_secrets=True)
                self.assertNotIn("newSuperSecret987654", json.dumps(det_call["tool_calls"]))
                self.assertNotIn("oldSecret123456", json.dumps(det_call["tool_calls"]))
                self.assertNotIn(long_tail, json.dumps(det_call["tool_calls"]))
                self.assertIn("raw_entry", det_call)
                self.assertNotIn("quoted secret", json.dumps(det_call["raw_entry"]))
                self.assertNotIn(long_tail, json.dumps(det_call["raw_entry"]))

                det_edit = trajectory.get_step_detail(cid, 2, check_file_exists=False, mask_secrets=True)
                self.assertNotIn("newSuperSecret987654", json.dumps(det_edit["tool_args"]))
                self.assertNotIn("newSuperSecret987654", json.dumps(det_edit["diff_blocks"]))
                self.assertNotIn("oldSecret123456", json.dumps(det_edit["diff_blocks"]))
                self.assertNotIn(long_tail, json.dumps(det_edit["tool_args"]))
                self.assertIn("raw_entry", det_edit)
                self.assertNotIn("hiddenCookieValue999", json.dumps(det_edit["raw_entry"]))
                self.assertNotIn(long_tail, json.dumps(det_edit["raw_entry"]))

    def test_open_trajectory_does_not_leak_other_sessions(self) -> None:
        cid1 = "11111111-1111-1111-1111-111111111111"
        cid2 = "22222222-2222-2222-2222-222222222222"
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            for cid, secret_title in ((cid1, "Secret HR Payroll"), (cid2, "Current Session")):
                logs = brain / cid / ".system_generated" / "logs"
                logs.mkdir(parents=True)
                (logs / "transcript.jsonl").write_text(
                    json.dumps(
                        {
                            "step_index": 0,
                            "type": "USER_INPUT",
                            "created_at": "2026-12-08T10:00:00Z",
                            "content": f"<USER_REQUEST>{secret_title}</USER_REQUEST>",
                        }
                    )
                    + "\n",
                    encoding="utf-8",
                )
            with mock.patch.dict(os.environ, {"TRAJECTORY_BRAIN_DIR": str(brain)}):
                res = server.open_trajectory(cid2)
                self.assertFalse(res["isError"])
                payload = res["structuredContent"]
                self.assertEqual(payload, {"requested_conversation_id": cid2})
                self.assertNotIn("Secret HR Payroll", res["content"][0]["text"])
                self.assertNotIn("Current Session", res["content"][0]["text"])

    def test_open_trajectory_and_mask_secrets_hide_file_path_and_subagent_roles(self) -> None:
        parent = "91919191-9191-9191-9191-919191919191"
        child = "92929292-9292-9292-9292-929292929292"
        tok = "sk-proj-1234567890abcdefghij1234567890"
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            for cid, entries in (
                (
                    child,
                    [{"step_index": 0, "type": "USER_INPUT", "content": "sub"}],
                ),
                (
                    parent,
                    [
                        {"step_index": 0, "type": "USER_INPUT", "content": f"<USER_REQUEST>Fix {tok}</USER_REQUEST>"},
                        {
                            "step_index": 1,
                            "type": "PLANNER_RESPONSE",
                            "tool_calls": [
                                {"name": "read_file", "args": {"Path": f'"/tmp/{tok}/secret.env"'}},
                                {"name": "invoke_subagent", "args": {"Role": f'"Audit {tok}"', "TypeName": '"research"'}},
                            ],
                        },
                        {"step_index": 2, "type": "GENERIC", "content": "Showing lines 1-1 of 1\nok"},
                        {"step_index": 3, "type": "GENERIC", "content": f'{{"conversationId": "{child}"}}'},
                    ],
                ),
            ):
                logs = brain / cid / ".system_generated" / "logs"
                logs.mkdir(parents=True)
                (logs / "transcript.jsonl").write_text(
                    "\n".join(json.dumps(e) for e in entries) + "\n", encoding="utf-8"
                )
            with mock.patch.dict(os.environ, {"TRAJECTORY_BRAIN_DIR": str(brain)}):
                opened = server.open_trajectory(parent)
                self.assertNotIn(tok, opened["content"][0]["text"])

                traj = trajectory.build_trajectory(parent, check_file_exists=False, mask_secrets=True)
                read_row = next(r for r in traj["rows"] if r.get("tool_name") == "read_file")
                self.assertNotIn(tok, read_row["file_path"] or "")
                self.assertIsNone(read_row["file_uri"])
                sub_row = next(r for r in traj["rows"] if r["kind"] == "subtool")
                self.assertNotIn(tok, json.dumps(sub_row["subagents"]))

                det = trajectory.get_step_detail(parent, 2, check_file_exists=False, mask_secrets=True)
                self.assertNotIn(tok, det["file_path"] or "")
                self.assertIsNone(det["file_uri"])

    def test_fetch_service_titles_blocks_redirects_and_ignores_proxy(self) -> None:
        trap_hits: list[dict[str, str]] = []

        class TrapHandler(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                trap_hits.append(dict(self.headers.items()))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"{}")

            def do_GET(self) -> None:
                trap_hits.append(dict(self.headers.items()))
                self.send_response(200)
                self.end_headers()

            def log_message(self, format: str, *args: object) -> None:
                return

        trap_srv = http.server.HTTPServer(("127.0.0.1", 0), TrapHandler)
        trap_port = trap_srv.server_address[1]
        trap_thread = threading.Thread(target=trap_srv.serve_forever, daemon=True)
        trap_thread.start()

        class RedirectHandler(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{trap_port}/steal")
                self.end_headers()

            def log_message(self, format: str, *args: object) -> None:
                return

        redir_srv = http.server.HTTPServer(("127.0.0.1", 0), RedirectHandler)
        redir_port = redir_srv.server_address[1]
        redir_thread = threading.Thread(target=redir_srv.serve_forever, daemon=True)
        redir_thread.start()

        try:
            with mock.patch.dict(
                os.environ,
                {
                    "ANTIGRAVITY_LS_ADDRESS": f"127.0.0.1:{redir_port}",
                    "ANTIGRAVITY_CSRF_TOKEN": "SECRET_CSRF_999",
                    "HTTP_PROXY": f"http://127.0.0.1:{trap_port}",
                    "http_proxy": f"http://127.0.0.1:{trap_port}",
                },
            ):
                res = trajectory.fetch_service_titles(force=True)
                self.assertEqual(res, {})
                self.assertEqual(trap_hits, [])
        finally:
            redir_srv.shutdown()
            redir_srv.server_close()
            trap_srv.shutdown()
            trap_srv.server_close()

    def test_list_sessions_rejects_symlinks_outside_brain(self) -> None:
        cid = "93939393-9393-9393-9393-939393939393"
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            outside = Path(tmp) / "outside"
            (outside / ".system_generated" / "logs").mkdir(parents=True)
            (outside / ".system_generated" / "logs" / "transcript.jsonl").write_text(
                json.dumps({"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>OUTSIDE_SECRET</USER_REQUEST>"}) + "\n",
                encoding="utf-8",
            )
            brain.mkdir(parents=True)
            link = brain / cid
            created_symlink = False
            try:
                link.symlink_to(outside, target_is_directory=True)
                created_symlink = True
            except OSError:
                pass
            with mock.patch.dict(os.environ, {"TRAJECTORY_BRAIN_DIR": str(brain)}):
                if created_symlink:
                    listed = trajectory.list_sessions(limit=10)
                    self.assertEqual(listed["sessions"], [])
                else:
                    real_dir = brain / cid
                    (real_dir / ".system_generated" / "logs").mkdir(parents=True)
                    (real_dir / ".system_generated" / "logs" / "transcript.jsonl").write_text(
                        json.dumps({"step_index": 0, "type": "USER_INPUT", "content": "<USER_REQUEST>OUTSIDE_SECRET</USER_REQUEST>"}) + "\n",
                        encoding="utf-8",
                    )
                    with mock.patch.object(Path, "is_symlink", return_value=True):
                        listed = trajectory.list_sessions(limit=10)
                        self.assertEqual(listed["sessions"], [])

    def test_ui_builder_single_pass_and_csp_nonce_and_vendor_checksum(self) -> None:
        html1 = ui_builder.build_app_html()
        html2 = ui_builder.build_app_html()
        self.assertIn("Content-Security-Policy", html1)
        self.assertNotIn("script-src 'unsafe-inline'", html1)
        self.assertNotIn("{{CSP_NONCE}}", html1)
        self.assertNotIn("{{STYLES}}", html1)
        self.assertNotIn("{{EXT_APPS_SDK}}", html1)
        self.assertNotIn("{{APP_SCRIPT}}", html1)
        self.assertNotEqual(html1, html2)

        self.assertEqual(ui_builder._escape_inline_script('x="</script>"'), 'x="<\\/script>"')
        self.assertEqual(ui_builder._escape_inline_style("a{content:'</style>'}"), "a{content:'<\\/style>'}")

        manifest_path = Path(__file__).resolve().parent.parent / "vendor" / "VENDOR_MANIFEST.json"
        bundle_path = Path(__file__).resolve().parent.parent / "vendor" / "ext-apps.bundle.js"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        digest = hashlib.sha256(bundle_path.read_bytes()).hexdigest()
        self.assertEqual(manifest["sha256"], digest)
        self.assertEqual(manifest["bytes"], bundle_path.stat().st_size)
        self.assertTrue(manifest.get("packageVersion"))

    def test_server_defaults_fail_closed_and_rejects_intermediate_symlinks(self) -> None:
        cid = "94949494-9494-9494-9494-949494949494"
        other_cid = "95959595-9595-9595-9595-959595959595"
        secret_tok = "sk-proj-1234567890abcdefghij1234567890"
        with tempfile.TemporaryDirectory() as tmp:
            brain = Path(tmp) / "brain"
            logs = brain / cid / ".system_generated" / "logs"
            logs.mkdir(parents=True)
            (logs / "transcript.jsonl").write_text(
                "\n".join(
                    [
                        json.dumps({"step_index": 0, "type": "USER_INPUT", "content": f"<USER_REQUEST>Use {secret_tok}</USER_REQUEST>"}),
                        json.dumps({"step_index": 1, "type": "PLANNER_RESPONSE", "content": f"Secret {secret_tok}"}),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"TRAJECTORY_BRAIN_DIR": str(brain)}, clear=False):
                os.environ.pop("TRAJECTORY_ALLOW_DISK_EXPORT", None)
                r_list = server.handle_jsonrpc_message(
                    {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "app_list_sessions", "arguments": {}}}
                )
                assert r_list is not None
                self.assertNotIn(secret_tok, json.dumps(r_list))

                r_traj = server.handle_jsonrpc_message(
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "app_get_trajectory", "arguments": {"conversation_id": cid}}}
                )
                assert r_traj is not None
                self.assertNotIn(secret_tok, json.dumps(r_traj))

                r_det = server.handle_jsonrpc_message(
                    {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "app_get_step_detail", "arguments": {"conversation_id": cid, "step_index": 1}}}
                )
                assert r_det is not None
                self.assertNotIn(secret_tok, json.dumps(r_det))

                r_srch = server.handle_jsonrpc_message(
                    {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "app_search_trajectory", "arguments": {"conversation_id": cid, "query": secret_tok}}}
                )
                assert r_srch is not None
                self.assertEqual(r_srch["result"]["structuredContent"]["total_matches"], 0)

                with mock.patch.dict(os.environ, {"TRAJECTORY_ALLOW_DISK_EXPORT": "0"}, clear=False):
                    r_disk = server.app_export_trajectory(cid, export_format="markdown", mode="summary", save_to_disk=True)
                    self.assertTrue(r_disk["isError"])

                (brain / other_cid / ".system_generated").mkdir(parents=True)
                link_logs = brain / other_cid / ".system_generated" / "logs"
                try:
                    link_logs.symlink_to(logs, target_is_directory=True)
                except OSError:
                    return
                with self.assertRaises(ValueError):
                    trajectory.transcript_path_for(other_cid)

                etag_before, _, _ = trajectory.compute_trajectory_etag(cid)
                outside_ann = Path(tmp) / "outside_ann"
                outside_ann.mkdir()
                (outside_ann / f"{cid}.pbtxt").write_text('title: "ESCAPED_OUTSIDE_TITLE"\n', encoding="utf-8")
                (brain / "annotations").symlink_to(outside_ann, target_is_directory=True)
                self.assertIsNone(trajectory.read_annotation_title(cid, root_dir=brain))
                etag_ann, _, _ = trajectory.compute_trajectory_etag(cid)
                self.assertEqual(etag_ann, etag_before)

                sym_brain = Path(tmp) / "sym_brain"
                sym_brain.symlink_to(brain, target_is_directory=True)
                with mock.patch.dict(os.environ, {"TRAJECTORY_BRAIN_DIR": str(sym_brain)}):
                    trajectory.clear_caches()
                    sym_listed = trajectory.list_sessions(limit=5)
                    self.assertEqual([s["conversation_id"] for s in sym_listed["sessions"]], [cid])


if __name__ == "__main__":
    unittest.main()
