import email.utils
import json
import os
import stat
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import httpx

from deepseek_search_cli.client import (
    MAX_IMAGE_BYTES,
    MAX_ORI_QUESTION_LENGTH,
    MAX_QUERY_LENGTH,
    DeepSeekAPIError,
    DeepSeekClient,
    _encode_local_image,
    _parse_retry_after,
    normalize_url,
)
from deepseek_search_cli.config import (
    add_to_blacklist,
    clean_domain_name,
    clear_blacklist,
    get_config_file,
    load_dotenv_if_exists,
    load_file_config,
    remove_from_blacklist,
    resolve_blacklist,
    save_file_config,
    save_local_env,
)
from deepseek_search_cli.formatters import format_search_results_markdown
from deepseek_search_cli.models import FetchResponse, SearchResponse, SearchResult


class TestDeepSeekClient(unittest.TestCase):
    @patch("deepseek_search_cli.client.resolve_api_key", return_value="")
    def test_missing_api_key_raises_error(self, mock_resolve):
        with self.assertRaises(ValueError) as ctx:
            DeepSeekClient(api_key="")
        self.assertIn("API Key 未提供", str(ctx.exception))

    def test_search_validation_empty_query(self):
        client = DeepSeekClient(api_key="sk-test")
        with self.assertRaises(ValueError) as ctx:
            client.search("   ")
        self.assertIn("不能为空或全为空白", str(ctx.exception))

    def test_search_validation_long_query(self):
        client = DeepSeekClient(api_key="sk-test")
        with self.assertRaises(ValueError) as ctx:
            client.search("a" * (MAX_QUERY_LENGTH + 1))
        self.assertIn(f"长度超过 {MAX_QUERY_LENGTH}", str(ctx.exception))

    def test_search_validation_count_range(self):
        client = DeepSeekClient(api_key="sk-test")
        with self.assertRaises(ValueError):
            client.search("test", count=0)
        with self.assertRaises(ValueError):
            client.search("test", count=51)

    def test_search_validation_ori_question(self):
        client = DeepSeekClient(api_key="sk-test")
        with self.assertRaises(ValueError):
            client.search("test", ori_question="q" * (MAX_ORI_QUESTION_LENGTH + 1))

    def test_fetch_validation(self):
        client = DeepSeekClient(api_key="sk-test")
        with self.assertRaises(ValueError):
            client.fetch("")
        with self.assertRaises(ValueError):
            client.fetch("ftp://example.com")
        with self.assertRaises(ValueError):
            client.fetch("https://user:pass@example.com")

    def test_search_success_mock(self):
        mock_response_data = {
            "results": [
                {
                    "rerank_score": 2.4,
                    "title": "DeepSeek V4 模型发布",
                    "url": "https://example.com/deepseek-v4",
                    "snippet": "DeepSeek V4 已上线",
                    "summary": "DeepSeek 发布了 V4 模型",
                    "content": "正文内容",
                    "site_name": "Example News",
                    "site_icon": "https://example.com/icon.ico",
                    "date": "2026-06-01T00:00:00+00:00",
                    "authority": 3,
                }
            ]
        }

        def mock_transport(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.url.path, "/v1/tools/search")
            self.assertEqual(request.headers.get("authorization"), "Bearer sk-test")
            body = json.loads(request.content)
            self.assertEqual(body["query"], "DeepSeek V4")
            self.assertEqual(body["count"], 5)
            self.assertTrue(body["need_content"])
            return httpx.Response(200, json=mock_response_data)

        transport = httpx.MockTransport(mock_transport)
        with httpx.Client(transport=transport, base_url="https://api.deepseek.com") as http_client:
            client = DeepSeekClient(api_key="sk-test", client=http_client)
            res = client.search("DeepSeek V4", count=5, need_content=True)

            self.assertEqual(len(res.results), 1)
            item = res.results[0]
            self.assertEqual(item.title, "DeepSeek V4 模型发布")
            self.assertEqual(item.rerank_score, 2.4)
            self.assertTrue(item.is_high_quality)
            self.assertTrue(item.is_highly_authoritative)

    def test_fetch_success_mock(self):
        mock_response_data = {
            "title": "DeepSeek 官方文档",
            "content": "# DeepSeek 官方文档\n\n欢迎使用！",
        }

        def mock_transport(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.url.path, "/v1/tools/fetch")
            self.assertEqual(request.headers.get("authorization"), "Bearer sk-test")
            body = json.loads(request.content)
            self.assertEqual(body["url"], "https://example.com/doc")
            return httpx.Response(200, json=mock_response_data)

        transport = httpx.MockTransport(mock_transport)
        with httpx.Client(transport=transport, base_url="https://api.deepseek.com") as http_client:
            client = DeepSeekClient(api_key="sk-test", client=http_client)
            res = client.fetch("https://example.com/doc")

            self.assertEqual(res.title, "DeepSeek 官方文档")
            self.assertIn("# DeepSeek 官方文档", res.content)

    def test_error_handling_mock(self):
        def mock_transport(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                401,
                json={
                    "error": {
                        "message": "Authentication Fails (no such user)",
                        "type": "authentication_error",
                        "param": None,
                        "code": "invalid_api_key",
                    }
                },
            )

        transport = httpx.MockTransport(mock_transport)
        with httpx.Client(transport=transport, base_url="https://api.deepseek.com") as http_client:
            client = DeepSeekClient(api_key="sk-bad", client=http_client)
            with self.assertRaises(DeepSeekAPIError) as ctx:
                client.search("test")

            err = ctx.exception
            self.assertEqual(err.status_code, 401)
            self.assertIn("Authentication Fails", err.message)
            self.assertEqual(err.error_code, "invalid_api_key")

    def test_retry_mechanism_on_transient_error(self):
        calls = 0

        def mock_transport(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            if calls == 1:
                return httpx.Response(429, json={"error": {"message": "Rate limit exceeded"}})
            return httpx.Response(200, json={"results": []})

        transport = httpx.MockTransport(mock_transport)
        with httpx.Client(transport=transport, base_url="https://api.deepseek.com") as http_client:
            client = DeepSeekClient(api_key="sk-test", client=http_client, max_retries=1)
            res = client.search("test")
            self.assertEqual(len(res.results), 0)
            self.assertEqual(calls, 2)

    def test_normalize_url(self):
        self.assertEqual(normalize_url("example.com"), "https://example.com")
        self.assertEqual(normalize_url("example.com/doc"), "https://example.com/doc")
        self.assertEqual(normalize_url("http://example.com"), "http://example.com")
        self.assertEqual(normalize_url("https://example.com"), "https://example.com")
        self.assertEqual(normalize_url("https://example.com?q=1"), "https://example.com?q=1")
        self.assertEqual(normalize_url("https://example.com#top"), "https://example.com#top")
        self.assertEqual(normalize_url("http://[::1]:8080/path"), "http://[::1]:8080/path")
        with self.assertRaises(ValueError):
            normalize_url("")
        with self.assertRaises(ValueError):
            normalize_url("   ")
        with self.assertRaises(ValueError):
            normalize_url("ftp://example.com")
        with self.assertRaises(ValueError):
            normalize_url("https://user:pass@example.com")
        with self.assertRaises(ValueError):
            normalize_url("https://exam ple.com")
        with self.assertRaises(ValueError):
            normalize_url("https://[not-an-ipv6]/path")
        with self.assertRaises(ValueError):
            normalize_url("example.com/" + "a" * 8180)

    def test_fetch_many_success_and_order(self):
        def mock_transport(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            url = body["url"]
            return httpx.Response(
                200,
                json={"title": f"Title for {url}", "content": f"Content for {url}"},
            )

        transport = httpx.MockTransport(mock_transport)
        with httpx.Client(transport=transport, base_url="https://api.deepseek.com") as http_client:
            client = DeepSeekClient(api_key="sk-test", client=http_client)
            urls = [
                "https://example.com/1",
                "example.com/2",
                "https://example.com/3",
            ]
            results = client.fetch_many(urls, max_workers=3)
            self.assertEqual(len(results), 3)
            self.assertEqual(results[0][0], "https://example.com/1")
            self.assertEqual(results[1][0], "https://example.com/2")
            self.assertEqual(results[2][0], "https://example.com/3")
            r0 = results[0][1]
            r1 = results[1][1]
            r2 = results[2][1]
            assert isinstance(r0, FetchResponse)
            assert isinstance(r1, FetchResponse)
            assert isinstance(r2, FetchResponse)
            self.assertEqual(r0.title, "Title for https://example.com/1")
            self.assertEqual(r1.title, "Title for https://example.com/2")
            self.assertEqual(r2.title, "Title for https://example.com/3")

    def test_fetch_many_isolated_errors(self):
        def mock_transport(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            url = body["url"]
            if "fail" in url:
                return httpx.Response(404, json={"error": {"message": "Not found"}})
            return httpx.Response(200, json={"title": "Success", "content": "OK"})

        transport = httpx.MockTransport(mock_transport)
        with httpx.Client(transport=transport, base_url="https://api.deepseek.com") as http_client:
            client = DeepSeekClient(api_key="sk-test", client=http_client, max_retries=0)
            urls = ["https://example.com/ok", "https://example.com/fail"]
            results = client.fetch_many(urls, max_workers=2)
            self.assertEqual(len(results), 2)
            self.assertIsInstance(results[0][1], FetchResponse)
            self.assertIsInstance(results[1][1], DeepSeekAPIError)

    def test_retry_after_header_handling(self):
        calls = 0

        def mock_transport(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            if calls == 1:
                return httpx.Response(
                    429,
                    headers={"Retry-After": "0.01"},
                    json={"error": {"message": "Rate limit exceeded"}},
                )
            return httpx.Response(200, json={"results": []})

        transport = httpx.MockTransport(mock_transport)
        with httpx.Client(transport=transport, base_url="https://api.deepseek.com") as http_client:
            client = DeepSeekClient(api_key="sk-test", client=http_client, max_retries=1)
            res = client.search("test")
            self.assertEqual(len(res.results), 0)
            self.assertEqual(calls, 2)

    def test_clean_domain_name(self):
        self.assertEqual(clean_domain_name("csdn.net"), "csdn.net")
        self.assertEqual(clean_domain_name("https://blog.csdn.net/abc"), "blog.csdn.net")
        self.assertEqual(clean_domain_name("http://example.com:8080/foo"), "example.com")
        self.assertEqual(clean_domain_name("  ZHIIHU.COM/  "), "zhiihu.com")

    def test_resolve_blacklist_from_env(self):
        with patch.dict("os.environ", {"DEEPSEEK_EXCLUDE_SITES": "csdn.net, zhihu.com, "}):
            bl = resolve_blacklist()
            self.assertEqual(bl, ["csdn.net", "zhihu.com"])

    def test_default_blacklist(self):
        from deepseek_search_cli.config import DEFAULT_BLACKLIST, set_default_blacklist

        self.assertIn("csdn.net", DEFAULT_BLACKLIST)
        with patch("deepseek_search_cli.config.save_file_config") as mock_save:
            res = set_default_blacklist()
            self.assertEqual(res, DEFAULT_BLACKLIST)
            mock_save.assert_called_once_with({"exclude_sites": DEFAULT_BLACKLIST})

    def test_external_client_headers_not_mutated(self):
        transport = httpx.MockTransport(lambda req: httpx.Response(200, json={"results": []}))
        with httpx.Client(transport=transport, base_url="https://api.deepseek.com") as http_client:
            self.assertNotIn("Authorization", http_client.headers)
            client = DeepSeekClient(api_key="sk-test", client=http_client)
            client.search("hello")
            self.assertNotIn("Authorization", http_client.headers)

    def test_parse_retry_after_http_date_and_seconds(self):
        self.assertEqual(_parse_retry_after("1.5"), 1.5)
        self.assertEqual(_parse_retry_after("-3"), 0.0)
        future = datetime.now(UTC) + timedelta(seconds=5)
        http_date = email.utils.format_datetime(future, usegmt=True)
        parsed = _parse_retry_after(http_date)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertGreater(parsed, 0.0)
        self.assertLessEqual(parsed, 6.0)
        self.assertIsNone(_parse_retry_after("not-a-date"))

    def test_atomic_config_permissions_and_blacklist_env_isolation(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.dict(
                "os.environ",
                {"XDG_CONFIG_HOME": tmpdir, "DEEPSEEK_EXCLUDE_SITES": "env-only.com"},
            ):
                cfg_file = get_config_file()
                cfg_file.parent.mkdir(parents=True, exist_ok=True)
                cfg_file.write_text('{"api_key": "sk-old"}', encoding="utf-8")
                os.chmod(cfg_file, 0o644)

                # Atomic replacement must tighten permissions back to 0o600
                save_file_config({"base_url": "https://custom.example.com"})
                self.assertEqual(stat.S_IMODE(cfg_file.stat().st_mode), 0o600)

                # File blacklist mutations must NOT copy DEEPSEEK_EXCLUDE_SITES into config.json
                add_to_blacklist("csdn.net")
                self.assertEqual(load_file_config()["exclude_sites"], ["csdn.net"])
                remove_from_blacklist("csdn.net")
                self.assertEqual(load_file_config()["exclude_sites"], [])

                clear_blacklist()
                self.assertNotIn("exclude_sites", load_file_config())
                self.assertEqual(stat.S_IMODE(cfg_file.stat().st_mode), 0o600)

    def test_save_local_env_only_updates_provided_fields(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cwd = Path(tmpdir)
            with patch("pathlib.Path.cwd", return_value=cwd):
                env_path = save_local_env(base_url="https://proxy.example.com")
                content = env_path.read_text(encoding="utf-8")
                self.assertIn("DEEPSEEK_BASE_URL=https://proxy.example.com", content)
                self.assertNotIn("DEEPSEEK_API_KEY=", content)
                self.assertEqual(stat.S_IMODE(env_path.stat().st_mode), 0o600)

    def test_load_dotenv_export_and_matched_quotes(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            cwd = Path(tmpdir)
            (cwd / ".env").write_text(
                'export DEEPSEEK_TEST_KEY="val-123"\nDEEPSEEK_TEST_UNMATCHED=\'abc\n',
                encoding="utf-8",
            )
            with patch("pathlib.Path.cwd", return_value=cwd):
                with patch.dict("os.environ", {}, clear=False):
                    os.environ.pop("DEEPSEEK_TEST_KEY", None)
                    os.environ.pop("DEEPSEEK_TEST_UNMATCHED", None)
                    load_dotenv_if_exists()
                    self.assertEqual(os.environ.get("DEEPSEEK_TEST_KEY"), "val-123")
                    self.assertEqual(os.environ.get("DEEPSEEK_TEST_UNMATCHED"), "'abc")
                    os.environ.pop("DEEPSEEK_TEST_KEY", None)
                    os.environ.pop("DEEPSEEK_TEST_UNMATCHED", None)

    def test_markdown_formatter_quotes_multiline_summary(self):
        resp = SearchResponse(
            results=[
                SearchResult(
                    rerank_score=2.0,
                    title="Multi",
                    url="https://example.com",
                    snippet="",
                    summary="第一行摘要\n第二行摘要",
                )
            ]
        )
        md = format_search_results_markdown(resp)
        self.assertIn("> 第一行摘要\n> 第二行摘要\n", md)

    def test_search_images_text_to_image_mock(self):
        mock_response_data = {
            "type": "text_to_image",
            "results": [
                {
                    "image": {
                        "originurl": "https://img.example.com/poster.png",
                        "image_alt": "DeepSeek 海报",
                        "url": "https://temp.example.com/img/1",
                        "thumbnail_url": "https://temp.example.com/thumb/1",
                    },
                    "rerank_score": 2.1,
                    "title": "DeepSeek V4 海报",
                    "url": "https://example.com/poster",
                    "snippet": "短摘要",
                    "summary": "长摘要",
                    "content": [
                        {"type": "text", "text": "正文段落"},
                        {
                            "type": "image",
                            "img_url": "https://img.example.com/poster.png",
                            "img_alt": "海报图",
                        },
                    ],
                    "site_name": "Example",
                    "authority": 3,
                }
            ],
        }

        def mock_transport(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            self.assertEqual(body["type"], "text_to_image")
            self.assertEqual(body["query"], "DeepSeek 海报")
            self.assertEqual(body["count"], 5)
            self.assertTrue(body["need_content"])
            self.assertNotIn("image", body)
            return httpx.Response(200, json=mock_response_data)

        transport = httpx.MockTransport(mock_transport)
        with httpx.Client(transport=transport, base_url="https://api.deepseek.com") as http_client:
            client = DeepSeekClient(api_key="sk-test", client=http_client)
            res = client.search_images("DeepSeek 海报", count=5, need_content=True)
            self.assertEqual(res.type, "text_to_image")
            self.assertEqual(len(res.results), 1)
            item = res.results[0]
            self.assertEqual(item.image.url, "https://temp.example.com/img/1")
            self.assertEqual(len(item.content), 2)
            self.assertEqual(item.content[1].type, "image")
            self.assertEqual(item.to_dict()["content"][1]["img_alt"], "海报图")

    def test_search_images_image_to_image_url_and_region_mock(self):
        def mock_transport(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            self.assertEqual(body["type"], "image_to_image")
            self.assertEqual(body["query"], "同风格")
            self.assertEqual(body["image"]["url"], "https://example.com/sample.webp")
            self.assertEqual(
                body["image"]["region"],
                {"x_min": 0.1, "y_min": 0.2, "x_max": 0.8, "y_max": 0.9},
            )
            return httpx.Response(200, json={"type": "image_to_image", "results": []})

        transport = httpx.MockTransport(mock_transport)
        with httpx.Client(transport=transport, base_url="https://api.deepseek.com") as http_client:
            client = DeepSeekClient(api_key="sk-test", client=http_client)
            res = client.search_images(
                "同风格",
                image_url="example.com/sample.webp",
                region={"x_min": 0.1, "y_min": 0.2, "x_max": 0.8, "y_max": 0.9},
            )
            self.assertEqual(res.type, "image_to_image")
            self.assertEqual(res.results, [])

    def test_search_images_local_file_and_validation(self):
        client = DeepSeekClient(api_key="sk-test")
        png_header = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
        jpeg_header = b"\xff\xd8\xff\xe0\x00\x10JFIF"
        gif_header = b"GIF89a\x01\x00\x01\x00"
        webp_header = b"RIFF\x10\x00\x00\x00WEBP"

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            for name, payload in (
                ("a.png", png_header),
                ("b.jpg", jpeg_header),
                ("c.gif", gif_header),
                ("d.webp", webp_header),
            ):
                p = root / name
                p.write_bytes(payload)
                self.assertTrue(_encode_local_image(p))

            fake_png = root / "fake.png"
            fake_png.write_bytes(b"not really a png file")
            with self.assertRaises(ValueError):
                _encode_local_image(fake_png)

            with self.assertRaises(ValueError):
                _encode_local_image(root / "missing.png")

            # Reject oversized image (> 32 MiB) via stat size
            big_png = root / "big.png"
            big_png.write_bytes(png_header)
            with patch("pathlib.Path.stat") as mock_stat:
                mock_stat.return_value.st_mode = stat.S_IFREG | 0o644
                mock_stat.return_value.st_size = MAX_IMAGE_BYTES + 1
                with self.assertRaises(ValueError):
                    _encode_local_image(big_png)

        with self.assertRaises(ValueError):
            client.search_images("")
        with self.assertRaises(ValueError):
            client.search_images(
                "cat", region={"x_min": 0.0, "y_min": 0.0, "x_max": 1.0, "y_max": 1.0}
            )
        with self.assertRaises(ValueError):
            client.search_images(image_url="https://example.com/a.png", image_base64="abc")
        with self.assertRaises(ValueError):
            client.search_images(image_base64="data:image/png;base64,iVBORw0KGgo=")
        with self.assertRaises(ValueError):
            client.search_images(
                image_url="https://example.com/a.png",
                region={"x_min": 0.8, "y_min": 0.0, "x_max": 0.2, "y_max": 1.0},
            )


if __name__ == "__main__":
    unittest.main()
