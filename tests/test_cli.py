import json
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from typer.testing import CliRunner

from deepseek_search_cli import __version__
from deepseek_search_cli.cli import app
from deepseek_search_cli.client import MAX_QUERY_LENGTH, DeepSeekAPIError
from deepseek_search_cli.config import get_config_file, load_file_config, save_file_config
from deepseek_search_cli.models import (
    FetchResponse,
    ImageContentSegment,
    ImageInfo,
    ImageSearchResponse,
    ImageSearchResult,
    SearchResponse,
    SearchResult,
)

runner = CliRunner()


class TestCLI(unittest.TestCase):
    def setUp(self):
        super().setUp()
        self._temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp_dir.cleanup)
        self._env_patcher = patch.dict(
            "os.environ",
            {
                "XDG_CONFIG_HOME": self._temp_dir.name,
                "DEEPSEEK_EXCLUDE_SITES": "",
            },
        )
        self._env_patcher.start()
        self.addCleanup(self._env_patcher.stop)

    def test_version_flag(self):
        result = runner.invoke(app, ["--version"])
        self.assertEqual(result.exit_code, 0)
        self.assertIn(__version__, result.stdout)

    @patch("deepseek_search_cli.client.resolve_api_key", return_value="")
    def test_missing_api_key_error(self, mock_resolve):
        result = runner.invoke(app, ["search", "hello"], env={"DEEPSEEK_API_KEY": ""})
        self.assertEqual(result.exit_code, 1)
        self.assertIn("API Key 未提供", result.output)

    @patch("deepseek_search_cli.cli.DeepSeekClient")
    def test_search_command_json_format(self, mock_client_cls):
        mock_instance = mock_client_cls.return_value
        mock_instance.__enter__.return_value = mock_instance
        mock_instance.search.return_value = SearchResponse(
            results=[
                SearchResult(
                    rerank_score=2.5,
                    title="DeepSeek API 官方指南",
                    url="https://api-docs.deepseek.com",
                    snippet="DeepSeek 网页搜索接口文档",
                    summary="DeepSeek 搜索与抓取详细指南",
                    authority=3,
                )
            ]
        )

        result = runner.invoke(
            app,
            [
                "search",
                "DeepSeek API",
                "--count",
                "5",
                "--format",
                "json",
                "--api-key",
                "sk-dummy",
            ],
        )

        self.assertEqual(result.exit_code, 0)
        data = json.loads(result.stdout)
        self.assertEqual(len(data["results"]), 1)
        self.assertEqual(data["results"][0]["title"], "DeepSeek API 官方指南")
        mock_instance.search.assert_called_once_with(
            query="DeepSeek API",
            count=5,
            need_content=False,
            ori_question=None,
            localization=None,
        )

    @patch("deepseek_search_cli.cli.DeepSeekClient")
    def test_search_command_default_format_is_markdown(self, mock_client_cls):
        mock_instance = mock_client_cls.return_value
        mock_instance.__enter__.return_value = mock_instance
        mock_instance.search.return_value = SearchResponse(
            results=[
                SearchResult(
                    rerank_score=2.5,
                    title="DeepSeek API 官方指南",
                    url="https://api-docs.deepseek.com",
                    snippet="DeepSeek 网页搜索接口文档",
                    summary="DeepSeek 搜索与抓取详细指南",
                    authority=3,
                )
            ]
        )

        result = runner.invoke(app, ["search", "DeepSeek API", "--api-key", "sk-dummy"])
        self.assertEqual(result.exit_code, 0)
        self.assertIn("# 搜索结果 (共 1 条)", result.stdout)
        self.assertIn(
            "## 1. [DeepSeek API 官方指南](https://api-docs.deepseek.com)",
            result.stdout,
        )

    @patch("deepseek_search_cli.cli.DeepSeekClient")
    def test_search_syntax_helpers(self, mock_client_cls):
        mock_instance = mock_client_cls.return_value
        mock_instance.__enter__.return_value = mock_instance
        mock_instance.search.return_value = SearchResponse(results=[])

        result = runner.invoke(
            app,
            [
                "search",
                "开源模型",
                "--site",
                "github.com",
                "--exclude-site",
                "spam.com",
                "--lang",
                "zh",
                "--after",
                "2025",
                "--api-key",
                "sk-dummy",
            ],
        )

        self.assertEqual(result.exit_code, 0)
        mock_instance.search.assert_called_once_with(
            query="开源模型 site:github.com -site:spam.com lang:zh after:2025",
            count=10,
            need_content=False,
            ori_question=None,
            localization=None,
        )

    @patch("deepseek_search_cli.cli.DeepSeekClient")
    def test_search_output_file(self, mock_client_cls):
        mock_instance = mock_client_cls.return_value
        mock_instance.__enter__.return_value = mock_instance
        mock_instance.search.return_value = SearchResponse(
            results=[
                SearchResult(
                    rerank_score=1.8,
                    title="测试结果",
                    url="https://example.com",
                    snippet="测试摘要",
                    summary="长测试摘要",
                )
            ]
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            out_file = Path(tmpdir) / "search_result.json"
            result = runner.invoke(
                app,
                [
                    "search",
                    "测试",
                    "--format",
                    "json",
                    "--output",
                    str(out_file),
                    "--api-key",
                    "sk-dummy",
                ],
            )

            self.assertEqual(result.exit_code, 0)
            self.assertTrue(out_file.exists())
            saved_data = json.loads(out_file.read_text(encoding="utf-8"))
            self.assertEqual(len(saved_data["results"]), 1)

    @patch("deepseek_search_cli.cli.DeepSeekClient")
    def test_fetch_command(self, mock_client_cls):
        mock_instance = mock_client_cls.return_value
        mock_instance.__enter__.return_value = mock_instance
        mock_instance.fetch.return_value = FetchResponse(
            title="测试抓取页面",
            content="# 标题\n\n正文抓取成功",
        )

        with tempfile.TemporaryDirectory() as tmpdir:
            out_file = Path(tmpdir) / "page.md"
            result = runner.invoke(
                app,
                [
                    "fetch",
                    "https://example.com/test",
                    "--format",
                    "raw",
                    "--output",
                    str(out_file),
                    "--api-key",
                    "sk-dummy",
                ],
            )

            self.assertEqual(result.exit_code, 0)
            self.assertIn("# 标题", result.stdout)
            self.assertTrue(out_file.exists())
            self.assertIn("正文抓取成功", out_file.read_text(encoding="utf-8"))
            mock_instance.fetch.assert_called_once_with(url="https://example.com/test")

    @patch("deepseek_search_cli.cli.DeepSeekClient")
    def test_search_with_fetch_top(self, mock_client_cls):
        mock_instance = mock_client_cls.return_value
        mock_instance.__enter__.return_value = mock_instance
        mock_instance.search.return_value = SearchResponse(
            results=[
                SearchResult(
                    rerank_score=2.8,
                    title="结果1",
                    url="https://example.com/1",
                    snippet="短摘",
                    summary="长摘",
                )
            ]
        )
        mock_instance.fetch.return_value = FetchResponse(
            title="结果1详情",
            content="# 深度全文内容",
        )

        result = runner.invoke(
            app,
            [
                "search",
                "AI",
                "--fetch-top",
                "1",
                "--format",
                "markdown",
                "--api-key",
                "sk-dummy",
            ],
        )
        self.assertEqual(result.exit_code, 0)
        self.assertIn("# 深度全文内容", result.stdout)
        mock_instance.fetch.assert_called_once_with("https://example.com/1")

    @patch("deepseek_search_cli.cli.DeepSeekClient")
    def test_fetch_stdin_pipe(self, mock_client_cls):
        mock_instance = mock_client_cls.return_value
        mock_instance.__enter__.return_value = mock_instance
        mock_instance.fetch.return_value = FetchResponse(
            title="管道抓取",
            content="# 管道正文",
        )
        mock_instance.fetch_many.side_effect = lambda urls, max_workers=5: [
            (u, mock_instance.fetch(u)) for u in urls
        ]
        mock_instance.fetch_many.side_effect = lambda urls, max_workers=5: [
            (u, mock_instance.fetch(u)) for u in urls
        ]

        result = runner.invoke(
            app,
            ["fetch", "-", "--format", "raw", "--api-key", "sk-dummy"],
            input="https://example.com/pipe1\nhttps://example.com/pipe2\n",
        )
        self.assertEqual(result.exit_code, 0)
        self.assertIn("# 管道正文", result.stdout)
        self.assertEqual(mock_instance.fetch.call_count, 2)

    def test_config_show(self):
        result = runner.invoke(app, ["config", "show"])
        self.assertEqual(result.exit_code, 0)
        self.assertIn("全局配置文件路径", result.output)

    def test_config_path(self):
        result = runner.invoke(app, ["config", "path"])
        self.assertEqual(result.exit_code, 0)
        self.assertIn("config.json", result.output)

    @patch(
        "deepseek_search_cli.cli.DeepSeekClient.verify",
        return_value=(True, "Key 验证通过"),
    )
    @patch("deepseek_search_cli.cli.save_file_config")
    def test_config_login_command(self, mock_save, mock_verify):
        result = runner.invoke(app, ["config", "login", "sk-custom123"])
        self.assertEqual(result.exit_code, 0)
        self.assertIn("已保存至全局配置", result.output)
        mock_save.assert_called_once_with({"api_key": "sk-custom123"})

    @patch(
        "deepseek_search_cli.cli.get_api_key_source",
        return_value=("sk-mock12345678", "全局配置"),
    )
    @patch("deepseek_search_cli.cli.DeepSeekClient.verify", return_value=(True, "凭证有效"))
    def test_config_status_command(self, mock_verify, mock_source):
        result = runner.invoke(app, ["config", "status"])
        self.assertEqual(result.exit_code, 0)
        self.assertIn("DeepSeek 认证与配置状态", result.output)
        self.assertIn("sk-mock...5678", result.output)
        self.assertIn("有效", result.output)

    @patch("deepseek_search_cli.cli.save_local_env")
    def test_config_login_local(self, mock_save_local):
        result = runner.invoke(app, ["config", "login", "sk-local789", "--local", "--no-check"])
        self.assertEqual(result.exit_code, 0)
        mock_save_local.assert_called_once_with(api_key="sk-local789", base_url=None)

    def test_config_logout(self):
        save_file_config({"api_key": "sk-del", "base_url": "https://api.deepseek.com"})
        result = runner.invoke(app, ["config", "logout"])
        self.assertEqual(result.exit_code, 0)
        self.assertIn("已清除", result.output)
        self.assertNotIn("api_key", load_file_config())
        self.assertEqual(stat.S_IMODE(get_config_file().stat().st_mode), 0o600)

    @patch("deepseek_search_cli.cli.DeepSeekClient")
    def test_search_command_urls_format(self, mock_client_cls):
        mock_instance = mock_client_cls.return_value
        mock_instance.__enter__.return_value = mock_instance
        mock_instance.search.return_value = SearchResponse(
            results=[
                SearchResult(
                    rerank_score=2.0,
                    title="结果1",
                    url="https://example.com/item1",
                    snippet="",
                    summary="",
                ),
                SearchResult(
                    rerank_score=1.8,
                    title="结果2",
                    url="https://example.com/item2",
                    snippet="",
                    summary="",
                ),
            ]
        )

        result = runner.invoke(
            app,
            ["search", "测试", "--format", "urls", "--api-key", "sk-dummy"],
        )
        self.assertEqual(result.exit_code, 0)
        expected_output = "https://example.com/item1\nhttps://example.com/item2\n"
        self.assertEqual(result.stdout, expected_output)

    def test_search_query_too_long(self):
        result = runner.invoke(
            app,
            [
                "search",
                "a" * (MAX_QUERY_LENGTH - 5),
                "--site",
                "very-long-domain-name-that-definitely-exceeds-the-limit.com",
            ],
        )
        self.assertEqual(result.exit_code, 1)
        self.assertIn(f"超过 DeepSeek {MAX_QUERY_LENGTH} 字符上限", result.output)

    @patch("deepseek_search_cli.cli.DeepSeekClient")
    def test_search_with_fetch_top_multi(self, mock_client_cls):
        mock_instance = mock_client_cls.return_value
        mock_instance.__enter__.return_value = mock_instance
        mock_instance.search.return_value = SearchResponse(
            results=[
                SearchResult(
                    rerank_score=2.8,
                    title="结果1",
                    url="https://example.com/1",
                    snippet="",
                    summary="",
                ),
                SearchResult(
                    rerank_score=2.5,
                    title="结果2",
                    url="https://example.com/2",
                    snippet="",
                    summary="",
                ),
            ]
        )
        mock_instance.fetch_many.return_value = [
            ("https://example.com/1", FetchResponse(title="详情1", content="正文1")),
            ("https://example.com/2", FetchResponse(title="详情2", content="正文2")),
        ]

        result = runner.invoke(
            app,
            ["search", "test", "--fetch-top", "2", "--format", "json", "--api-key", "sk-dummy"],
        )
        self.assertEqual(result.exit_code, 0)
        data = json.loads(result.stdout)
        self.assertEqual(data["results"][0]["content"], "正文1")
        self.assertEqual(data["results"][1]["content"], "正文2")
        mock_instance.fetch_many.assert_called_once_with(
            ["https://example.com/1", "https://example.com/2"],
            max_workers=5,
        )

    @patch("deepseek_search_cli.cli.resolve_blacklist", return_value=["csdn.net"])
    @patch("deepseek_search_cli.cli.DeepSeekClient")
    def test_search_with_persistent_blacklist(self, mock_client_cls, mock_resolve_bl):
        mock_instance = mock_client_cls.return_value
        mock_instance.__enter__.return_value = mock_instance
        mock_instance.search.return_value = SearchResponse(results=[])

        result = runner.invoke(app, ["search", "Python 教程", "--api-key", "sk-dummy"])
        self.assertEqual(result.exit_code, 0)
        mock_instance.search.assert_called_once_with(
            query="Python 教程 -site:csdn.net",
            count=10,
            need_content=False,
            ori_question=None,
            localization=None,
        )

    @patch("deepseek_search_cli.cli.resolve_blacklist", return_value=["csdn.net"])
    @patch("deepseek_search_cli.cli.DeepSeekClient")
    def test_search_with_no_blacklist_flag(self, mock_client_cls, mock_resolve_bl):
        mock_instance = mock_client_cls.return_value
        mock_instance.__enter__.return_value = mock_instance
        mock_instance.search.return_value = SearchResponse(results=[])

        result = runner.invoke(
            app, ["search", "Python 教程", "--no-blacklist", "--api-key", "sk-dummy"]
        )
        self.assertEqual(result.exit_code, 0)
        mock_instance.search.assert_called_once_with(
            query="Python 教程",
            count=10,
            need_content=False,
            ori_question=None,
            localization=None,
        )

    @patch("deepseek_search_cli.cli.add_to_blacklist")
    @patch("deepseek_search_cli.cli.resolve_blacklist", return_value=["csdn.net"])
    @patch("deepseek_search_cli.cli.remove_from_blacklist")
    @patch("deepseek_search_cli.cli.clear_blacklist")
    def test_config_blacklist_commands(self, mock_clear, mock_remove, mock_resolve_bl, mock_add):
        # 1. list
        res_list = runner.invoke(app, ["config", "blacklist", "list"])
        self.assertEqual(res_list.exit_code, 0)
        self.assertIn("-site:csdn.net", res_list.output)

        # 2. add
        res_add = runner.invoke(app, ["config", "blacklist", "add", "baidu.com"])
        self.assertEqual(res_add.exit_code, 0)
        mock_add.assert_called_once_with("baidu.com")

        # 3. remove
        res_remove = runner.invoke(app, ["config", "blacklist", "remove", "csdn.net"])
        self.assertEqual(res_remove.exit_code, 0)
        mock_remove.assert_called_once_with("csdn.net")

        # 4. clear
        res_clear = runner.invoke(app, ["config", "blacklist", "clear"])
        self.assertEqual(res_clear.exit_code, 0)
        mock_clear.assert_called_once()

        # 5. default
        with patch("deepseek_search_cli.cli.set_default_blacklist", return_value=["csdn.net"]):
            res_default = runner.invoke(app, ["config", "blacklist", "default"])
            self.assertEqual(res_default.exit_code, 0)
            self.assertIn("成功应用推荐默认黑名单", res_default.output)

    @patch("deepseek_search_cli.cli.DeepSeekClient")
    def test_search_markup_like_content_and_long_lines_all_formats(self, mock_client_cls):
        mock_instance = mock_client_cls.return_value
        mock_instance.__enter__.return_value = mock_instance
        long_url = (
            "https://chromium.googlesource.com/external/gitlab.com/wg1/jpeg-xl/+/"
            "e4aac15c5edeb866483b53bfb5b1b534f1814dbe/lib/jxl/decode.cc#12345"
        )
        tricky_title = "// Copyright (c) [// the JPEG XL Project Authors] [/closing]"
        tricky_body = (
            "Code sample: [// Copyright (c) the JPEG XL Project Authors] and "
            "a_very_long_unbroken_token_" + "x" * 110 + " [/unmatched]"
        )
        mock_instance.search.return_value = SearchResponse(
            results=[
                SearchResult(
                    rerank_score=1.72,
                    title=tricky_title,
                    url=long_url,
                    snippet=tricky_body,
                    summary=tricky_body,
                    content=tricky_body,
                    site_name="GitHub [//src]",
                    authority=3,
                )
            ]
        )

        # 1. Markdown: must not raise Rich MarkupError or wrap long URLs
        res_md = runner.invoke(
            app, ["search", "libjxl", "-C", "-f", "markdown", "--api-key", "sk-dummy"]
        )
        self.assertEqual(res_md.exit_code, 0, msg=res_md.output)
        self.assertIn(f"[{tricky_title}]({long_url})", res_md.stdout)
        self.assertIn(tricky_body, res_md.stdout)

        # 2. JSON: must remain strictly valid JSON without 80-col line-wrap breaks
        res_json = runner.invoke(
            app, ["search", "libjxl", "-C", "-f", "json", "--api-key", "sk-dummy"]
        )
        self.assertEqual(res_json.exit_code, 0, msg=res_json.output)
        parsed = json.loads(res_json.stdout)
        self.assertEqual(parsed["results"][0]["url"], long_url)
        self.assertEqual(parsed["results"][0]["content"], tricky_body)

        # 3. URLs: long URL (>80 chars) must stay on a single line for Unix piping
        res_urls = runner.invoke(app, ["search", "libjxl", "-f", "urls", "--api-key", "sk-dummy"])
        self.assertEqual(res_urls.exit_code, 0, msg=res_urls.output)
        self.assertEqual(res_urls.stdout, f"{long_url}\n")

        # 4. Rich & Table: must escape untrusted text and never raise MarkupError
        res_rich = runner.invoke(
            app, ["search", "libjxl", "-C", "-f", "rich", "--api-key", "sk-dummy"]
        )
        self.assertEqual(res_rich.exit_code, 0, msg=res_rich.output)

        res_table = runner.invoke(app, ["search", "libjxl", "-f", "table", "--api-key", "sk-dummy"])
        self.assertEqual(res_table.exit_code, 0, msg=res_table.output)

    @patch("deepseek_search_cli.cli.DeepSeekClient")
    def test_fetch_markup_like_content_raw_json_markdown(self, mock_client_cls):
        mock_instance = mock_client_cls.return_value
        mock_instance.__enter__.return_value = mock_instance
        tricky_content = "[// Copyright (c) Authors]\n" + "long_line_" + "y" * 120
        mock_instance.fetch.return_value = FetchResponse(
            title="[// Title With Brackets]",
            content=tricky_content,
        )
        mock_instance.fetch_many.return_value = [
            ("https://example.com/a", FetchResponse(title="[// A]", content=tricky_content)),
            ("https://example.com/b", FetchResponse(title="[// B]", content="ok")),
        ]

        res_raw = runner.invoke(
            app, ["fetch", "https://example.com/a", "-f", "raw", "--api-key", "sk-dummy"]
        )
        self.assertEqual(res_raw.exit_code, 0, msg=res_raw.output)
        self.assertEqual(res_raw.stdout, f"{tricky_content}\n")

        res_json_single = runner.invoke(
            app, ["fetch", "https://example.com/a", "-f", "json", "--api-key", "sk-dummy"]
        )
        self.assertEqual(res_json_single.exit_code, 0, msg=res_json_single.output)
        single_data = json.loads(res_json_single.stdout)
        self.assertEqual(single_data["content"], tricky_content)

        res_json_multi = runner.invoke(
            app,
            ["fetch", "-", "-f", "json", "--api-key", "sk-dummy"],
            input="https://example.com/a\nhttps://example.com/b\n",
        )
        self.assertEqual(res_json_multi.exit_code, 0, msg=res_json_multi.output)
        multi_data = json.loads(res_json_multi.stdout)
        self.assertEqual(len(multi_data), 2)
        self.assertEqual(multi_data[0]["content"], tricky_content)

        res_md = runner.invoke(
            app, ["fetch", "https://example.com/a", "-f", "markdown", "--api-key", "sk-dummy"]
        )
        self.assertEqual(res_md.exit_code, 0, msg=res_md.output)

    def test_search_query_too_long_with_brackets(self):
        result = runner.invoke(
            app,
            ["search", "[// " + "a" * (MAX_QUERY_LENGTH + 5) + "]"],
        )
        self.assertEqual(result.exit_code, 1)
        self.assertIn(f"超过 DeepSeek {MAX_QUERY_LENGTH} 字符上限", result.output)

    @patch("deepseek_search_cli.cli.resolve_blacklist", return_value=["csdn.net", "spam.com"])
    @patch("deepseek_search_cli.cli.DeepSeekClient")
    def test_search_explicit_site_overrides_blacklist_and_deduplicates(
        self, mock_client_cls, mock_resolve_bl
    ):
        mock_instance = mock_client_cls.return_value
        mock_instance.__enter__.return_value = mock_instance
        mock_instance.search.return_value = SearchResponse(results=[])

        result = runner.invoke(
            app,
            [
                "search",
                "Python",
                "--site",
                "https://CSDN.net/article",
                "--site",
                "csdn.net",
                "--exclude-site",
                "SPAM.COM",
                "--api-key",
                "sk-dummy",
            ],
        )
        self.assertEqual(result.exit_code, 0)
        mock_instance.search.assert_called_once_with(
            query="Python site:csdn.net -site:spam.com",
            count=10,
            need_content=False,
            ori_question=None,
            localization=None,
        )

    @patch("deepseek_search_cli.cli.DeepSeekClient")
    def test_fetch_single_normalizes_url_and_batch_partial_failure_exits_nonzero(
        self, mock_client_cls
    ):
        mock_instance = mock_client_cls.return_value
        mock_instance.__enter__.return_value = mock_instance
        mock_instance.fetch.return_value = FetchResponse(title="OK", content="hello")

        res_single = runner.invoke(
            app, ["fetch", "example.com/page", "-f", "json", "--api-key", "sk-dummy"]
        )
        self.assertEqual(res_single.exit_code, 0)
        self.assertEqual(json.loads(res_single.stdout)["url"], "https://example.com/page")

        mock_instance.fetch_many.return_value = [
            ("https://example.com/ok", FetchResponse(title="OK", content="ok-body")),
            ("https://example.com/bad", DeepSeekAPIError(404, "Not found")),
        ]
        res_partial = runner.invoke(
            app,
            ["fetch", "-", "-f", "raw", "--api-key", "sk-dummy"],
            input="https://example.com/ok\nhttps://example.com/bad\n",
        )
        self.assertEqual(res_partial.exit_code, 1)
        self.assertIn("ok-body", res_partial.stdout)

    def test_config_set_local_base_url_does_not_leak_global_key(self):
        save_file_config({"api_key": "sk-global-secret"})
        with tempfile.TemporaryDirectory() as tmpdir:
            cwd = Path(tmpdir)
            with patch("pathlib.Path.cwd", return_value=cwd):
                result = runner.invoke(
                    app, ["config", "set", "--local", "--base-url", "https://proxy.example.com"]
                )
                self.assertEqual(result.exit_code, 0)
                env_content = (cwd / ".env").read_text(encoding="utf-8")
                self.assertIn("DEEPSEEK_BASE_URL=https://proxy.example.com", env_content)
                self.assertNotIn("sk-global-secret", env_content)

    @patch("deepseek_search_cli.cli.DeepSeekClient")
    def test_search_min_score_and_authority_filter_before_fetch_top(self, mock_client_cls):
        mock_instance = mock_client_cls.return_value
        mock_instance.__enter__.return_value = mock_instance
        mock_instance.search.return_value = SearchResponse(
            results=[
                SearchResult(
                    rerank_score=1.1,
                    title="低分结果",
                    url="https://low.example.com",
                    snippet="",
                    summary="",
                    authority=4,
                ),
                SearchResult(
                    rerank_score=2.2,
                    title="低权威结果",
                    url="https://mid.example.com",
                    snippet="",
                    summary="",
                    authority=1,
                ),
                SearchResult(
                    rerank_score=2.5,
                    title="优质权威结果",
                    url="https://good.example.com",
                    snippet="",
                    summary="",
                    authority=3,
                ),
            ]
        )
        mock_instance.fetch.return_value = FetchResponse(title="优质", content="# 仅抓取高分页面")

        result = runner.invoke(
            app,
            [
                "search",
                "DeepSeek",
                "--min-score",
                "1.5",
                "--min-authority",
                "3",
                "--fetch-top",
                "2",
                "--retries",
                "0",
                "-f",
                "json",
                "--api-key",
                "sk-dummy",
            ],
        )
        self.assertEqual(result.exit_code, 0, msg=result.output)
        mock_client_cls.assert_called_once_with(
            api_key="sk-dummy", base_url=None, timeout=30.0, max_retries=0
        )
        mock_instance.fetch.assert_called_once_with("https://good.example.com")
        data = json.loads(result.stdout)
        self.assertEqual(len(data["results"]), 1)
        self.assertEqual(data["results"][0]["url"], "https://good.example.com")
        self.assertEqual(data["results"][0]["content"], "# 仅抓取高分页面")

    @patch("deepseek_search_cli.cli.DeepSeekClient")
    def test_fetch_multiple_positional_urls_workers_and_retries(self, mock_client_cls):
        mock_instance = mock_client_cls.return_value
        mock_instance.__enter__.return_value = mock_instance
        mock_instance.fetch_many.return_value = [
            ("https://example.com/1", FetchResponse(title="P1", content="body1")),
            ("https://example.com/2", FetchResponse(title="P2", content="body2")),
        ]

        result = runner.invoke(
            app,
            [
                "fetch",
                "example.com/1",
                "example.com/2",
                "--workers",
                "8",
                "--retries",
                "1",
                "-f",
                "json",
                "--api-key",
                "sk-dummy",
            ],
        )
        self.assertEqual(result.exit_code, 0, msg=result.output)
        mock_client_cls.assert_called_once_with(
            api_key="sk-dummy", base_url=None, timeout=30.0, max_retries=1
        )
        mock_instance.fetch_many.assert_called_once_with(
            ["example.com/1", "example.com/2"], max_workers=8
        )
        parsed = json.loads(result.stdout)
        self.assertEqual(len(parsed), 2)

    @patch("deepseek_search_cli.cli.DeepSeekClient")
    def test_image_search_text_to_image_all_formats(self, mock_client_cls):
        mock_instance = mock_client_cls.return_value
        mock_instance.__enter__.return_value = mock_instance
        mock_instance.search_images.return_value = ImageSearchResponse(
            type="text_to_image",
            results=[
                ImageSearchResult(
                    rerank_score=2.3,
                    title="DeepSeek [// Poster]",
                    url="https://example.com/poster-page",
                    snippet="短摘",
                    summary="第一行\n第二行",
                    image=ImageInfo(
                        originurl="https://img.example.com/orig.png",
                        image_alt="海报 [//alt]",
                        url="https://temp.example.com/img/token",
                        thumbnail_url="https://temp.example.com/thumb/token",
                    ),
                    content=[
                        ImageContentSegment(type="text", text="正文 [//desc]"),
                        ImageContentSegment(
                            type="image",
                            img_url="https://img.example.com/orig.png",
                            img_alt="配图",
                        ),
                    ],
                    site_name="Example [//site]",
                    authority=3,
                )
            ],
        )

        for fmt in ("markdown", "json", "urls", "rich", "table"):
            res = runner.invoke(
                app,
                ["image-search", "DeepSeek poster", "-C", "-f", fmt, "--api-key", "sk-dummy"],
            )
            self.assertEqual(res.exit_code, 0, msg=f"format={fmt}: {res.output}")
            if fmt == "json":
                data = json.loads(res.stdout)
                self.assertEqual(data["type"], "text_to_image")
                self.assertEqual(
                    data["results"][0]["image"]["url"], "https://temp.example.com/img/token"
                )
            elif fmt == "urls":
                self.assertEqual(res.stdout, "https://temp.example.com/img/token\n")
            elif fmt == "markdown":
                self.assertIn("https://temp.example.com/img/token", res.stdout)
                self.assertIn("> 第一行\n> 第二行\n", res.stdout)

    @patch("deepseek_search_cli.cli.DeepSeekClient")
    def test_image_search_image_to_image_url_local_and_errors(self, mock_client_cls):
        mock_instance = mock_client_cls.return_value
        mock_instance.__enter__.return_value = mock_instance
        mock_instance.search_images.return_value = ImageSearchResponse(
            type="image_to_image", results=[]
        )

        res_url = runner.invoke(
            app,
            [
                "image-search",
                "同风格",
                "--image",
                "https://example.com/a.webp",
                "--region",
                "0.1,0.2,0.8,0.9",
                "--api-key",
                "sk-dummy",
            ],
        )
        self.assertEqual(res_url.exit_code, 0, msg=res_url.output)
        mock_instance.search_images.assert_called_with(
            query="同风格",
            image_url="https://example.com/a.webp",
            image_path=None,
            region={"x_min": 0.1, "y_min": 0.2, "x_max": 0.8, "y_max": 0.9},
            count=10,
            need_content=False,
            ori_question=None,
            localization=None,
        )

        res_local = runner.invoke(
            app,
            ["image-search", "--image", "./sample.png", "--api-key", "sk-dummy"],
        )
        self.assertEqual(res_local.exit_code, 0, msg=res_local.output)
        mock_instance.search_images.assert_called_with(
            query=None,
            image_url=None,
            image_path=Path("./sample.png"),
            region=None,
            count=10,
            need_content=False,
            ori_question=None,
            localization=None,
        )

        res_missing = runner.invoke(app, ["image-search"])
        self.assertEqual(res_missing.exit_code, 1)

        res_bad_region = runner.invoke(
            app, ["image-search", "--image", "https://example.com/a.png", "--region", "0.1,0.2"]
        )
        self.assertEqual(res_bad_region.exit_code, 1)


if __name__ == "__main__":
    unittest.main()
