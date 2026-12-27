from __future__ import annotations

import contextlib
import json
import sys
from collections.abc import Generator

from rich.console import Console
from rich.markdown import Markdown
from rich.markup import escape
from rich.panel import Panel
from rich.style import Style
from rich.table import Table
from rich.text import Text

from deepseek_search_cli.models import FetchResponse, ImageSearchResponse, SearchResponse

console = Console()
err_console = Console(stderr=True)


def write_stdout(text: str) -> None:
    """Write verbatim data payload to stdout without Rich markup parsing or line wrapping."""
    if not text:
        return
    sys.stdout.write(text if text.endswith("\n") else f"{text}\n")
    sys.stdout.flush()


@contextlib.contextmanager
def status_spinner(message: str) -> Generator[None, None, None]:
    """Display animated status spinner on stderr only when running in an interactive terminal."""
    if err_console.is_terminal:
        with err_console.status(message):
            yield
    else:
        yield


def format_search_results_rich(
    response: SearchResponse,
    show_summary: bool = True,
    show_content: bool = False,
    console_out: Console = console,
) -> None:
    """Render search results as rich terminal cards/panels."""
    if not response.results:
        console_out.print("[yellow]未找到匹配的搜索结果。[/yellow]")
        return

    console_out.print(f"[bold blue]🔍 共检索到 {len(response.results)} 条结果[/bold blue]\n")

    for idx, item in enumerate(response.results, 1):
        # Build badges
        badges = []

        # Rerank score badge (>= 1.5 is high quality)
        if item.is_high_quality:
            badges.append(f"[bold green]得分: {item.rerank_score:.2f} (优质)[/bold green]")
        else:
            badges.append(f"[dim]得分: {item.rerank_score:.2f}[/dim]")

        # Authority badge (>= 3 is extremely authoritative, -1 unknown)
        if item.authority >= 3:
            badges.append(f"[bold cyan]权威度: {item.authority}/4 (极权威)[/bold cyan]")
        elif item.authority >= 0:
            badges.append(f"[dim]权威度: {item.authority}/4[/dim]")

        if item.site_name:
            badges.append(f"[magenta]站点: {escape(item.site_name)}[/magenta]")

        if item.date:
            clean_date = item.date.split("T")[0]
            badges.append(f"[dim]发布日期: {escape(clean_date)}[/dim]")

        badge_line = " | ".join(badges)

        # Body text: summary or snippet
        text_content = []
        if badge_line:
            text_content.append(badge_line + "\n")

        if show_summary and item.summary:
            text_content.append(f"[bold]摘要：[/bold]\n{escape(item.summary)}")
        elif item.snippet:
            text_content.append(f"[bold]短摘要：[/bold]\n{escape(item.snippet)}")

        if show_content and item.content:
            excerpt = f"{item.content[:500]}..." if len(item.content) > 500 else item.content
            label = "正文摘录：" if len(item.content) > 500 else "正文："
            text_content.append(f"\n[bold green]{label}[/bold green]\n{escape(excerpt)}")

        title_text = Text.assemble(
            f"#{idx} ",
            Text(item.title or "无标题", style=Style(link=item.url) if item.url else ""),
        )

        panel = Panel(
            "\n".join(text_content),
            title=title_text,
            title_align="left",
            subtitle=Text(item.url, style="dim underline"),
            subtitle_align="left",
            border_style="cyan" if item.is_high_quality else "dim",
            padding=(1, 2),
        )
        console_out.print(panel)


def format_search_results_table(
    response: SearchResponse,
    console_out: Console = console,
) -> None:
    """Render search results in a concise table."""
    if not response.results:
        console_out.print("[yellow]未找到匹配的搜索结果。[/yellow]")
        return

    table = Table(title="搜索结果", show_lines=True)
    table.add_column("#", justify="right", style="cyan", no_wrap=True)
    table.add_column("评分", justify="center", style="green", no_wrap=True)
    table.add_column("标题", style="bold")
    table.add_column("站点", style="magenta")
    table.add_column("发布日期", style="dim", no_wrap=True)
    table.add_column("链接", style="blue underline")

    for idx, item in enumerate(response.results, 1):
        score_str = f"{item.rerank_score:.2f}"
        if item.is_high_quality:
            score_str += " ★"
        date_str = item.date.split("T")[0] if item.date else "-"
        site_str = item.site_name or "-"
        table.add_row(
            str(idx),
            score_str,
            Text(item.title or "无标题"),
            Text(site_str),
            Text(date_str),
            Text(item.url),
        )

    console_out.print(table)


def format_search_results_markdown(
    response: SearchResponse,
    show_summary: bool = True,
    show_content: bool = False,
) -> str:
    """Format search results as Markdown string."""
    lines = [f"# 搜索结果 (共 {len(response.results)} 条)\n"]
    for idx, item in enumerate(response.results, 1):
        lines.append(f"## {idx}. [{item.title or '无标题'}]({item.url})")
        meta = []
        meta.append(f"**得分**: {item.rerank_score:.2f}")
        if item.authority >= 0:
            meta.append(f"**权威度**: {item.authority}/4")
        if item.site_name:
            meta.append(f"**站点**: {item.site_name}")
        if item.date:
            meta.append(f"**日期**: {item.date}")
        lines.append(" - " + " | ".join(meta))
        lines.append("")

        quote_source = item.summary if (show_summary and item.summary) else item.snippet
        if quote_source:
            quoted = "\n".join(f"> {line}" for line in quote_source.splitlines())
            lines.append(f"{quoted}\n")

        if show_content and item.content:
            lines.append(f"### 正文内容\n\n{item.content}\n")

        lines.append("---")

    return "\n".join(lines)


def format_search_results_json(response: SearchResponse) -> str:
    """Format search results as pretty JSON."""
    return json.dumps(response.to_dict(), indent=2, ensure_ascii=False)


def format_search_results_urls(response: SearchResponse) -> str:
    """Format search results as plain newline-delimited URLs for easy Unix pipeline chaining."""
    return "\n".join(item.url for item in response.results if item.url)


def format_fetch_result_rich(
    fetch: FetchResponse,
    url: str,
    console_out: Console = console,
) -> None:
    """Render fetched webpage markdown in rich terminal."""
    header = Panel(
        f"[bold green]网页抓取成功[/bold green]\n"
        f"[bold]标题：[/bold]{escape(fetch.title or '无标题')}\n"
        f"[bold]来源：[/bold][underline]{escape(url)}[/underline]",
        border_style="green",
    )
    console_out.print(header)
    console_out.print("\n")
    if fetch.content.strip():
        console_out.print(Markdown(fetch.content))
    else:
        console_out.print("[dim]（网页正文为空）[/dim]")


def format_fetch_result_json(fetch: FetchResponse, url: str) -> str:
    """Format fetched webpage as JSON."""
    data = fetch.to_dict()
    data["url"] = url
    return json.dumps(data, indent=2, ensure_ascii=False)


def format_fetch_results_json(results: list[tuple[str, FetchResponse]]) -> str:
    """Format one or multiple fetched webpages as valid JSON."""
    if len(results) == 1:
        url, fetch = results[0]
        return format_fetch_result_json(fetch, url=url)
    items = [{**fetch.to_dict(), "url": url} for url, fetch in results]
    return json.dumps(items, indent=2, ensure_ascii=False)


def format_image_results_rich(
    response: ImageSearchResponse,
    show_summary: bool = True,
    show_content: bool = False,
    console_out: Console = console,
) -> None:
    """Render image search results as rich terminal cards/panels."""
    if not response.results:
        console_out.print("[yellow]未找到匹配的图片搜索结果。[/yellow]")
        return

    console_out.print(
        f"[bold blue]🖼️ 共检索到 {len(response.results)} 条图片结果 ({escape(response.type)})[/bold blue]\n"
    )

    for idx, item in enumerate(response.results, 1):
        badges = []
        if item.is_high_quality:
            badges.append(f"[bold green]得分: {item.rerank_score:.2f} (优质)[/bold green]")
        else:
            badges.append(f"[dim]得分: {item.rerank_score:.2f}[/dim]")
        if item.authority >= 3:
            badges.append(f"[bold cyan]权威度: {item.authority}/4 (极权威)[/bold cyan]")
        elif item.authority >= 0:
            badges.append(f"[dim]权威度: {item.authority}/4[/dim]")
        if item.site_name:
            badges.append(f"[magenta]站点: {escape(item.site_name)}[/magenta]")
        if item.date:
            badges.append(f"[dim]发布日期: {escape(item.date.split('T')[0])}[/dim]")

        body_lines = [" | ".join(badges)]
        best_img = item.image.url or item.image.originurl
        if best_img:
            body_lines.append(f"[bold]图片链接：[/bold][underline]{escape(best_img)}[/underline]")
        if item.image.thumbnail_url:
            body_lines.append(
                f"[dim]缩略图：[/dim][dim underline]{escape(item.image.thumbnail_url)}[/dim underline]"
            )
        if item.image.image_alt:
            body_lines.append(f"[dim]图片描述：{escape(item.image.image_alt)}[/dim]")

        if show_summary and item.summary:
            body_lines.append(f"\n[bold]摘要：[/bold]\n{escape(item.summary)}")
        elif item.snippet:
            body_lines.append(f"\n[bold]短摘要：[/bold]\n{escape(item.snippet)}")

        if show_content and item.content:
            seg_lines = [
                seg.text if seg.type == "text" else f"[图片: {seg.img_alt or seg.img_url}]"
                for seg in item.content
            ]
            excerpt = "\n".join(s for s in seg_lines if s)
            if len(excerpt) > 500:
                excerpt = excerpt[:500] + "..."
            if excerpt:
                body_lines.append(f"\n[bold green]图文正文：[/bold green]\n{escape(excerpt)}")

        title_text = Text.assemble(
            f"#{idx} ",
            Text(item.title or "无标题", style=Style(link=item.url) if item.url else ""),
        )
        panel = Panel(
            "\n".join(body_lines),
            title=title_text,
            title_align="left",
            subtitle=Text(item.url, style="dim underline"),
            subtitle_align="left",
            border_style="cyan" if item.is_high_quality else "dim",
            padding=(1, 2),
        )
        console_out.print(panel)


def format_image_results_table(
    response: ImageSearchResponse,
    console_out: Console = console,
) -> None:
    """Render image search results in a concise table."""
    if not response.results:
        console_out.print("[yellow]未找到匹配的图片搜索结果。[/yellow]")
        return

    table = Table(title=f"图片搜索结果 ({response.type})", show_lines=True)
    table.add_column("#", justify="right", style="cyan", no_wrap=True)
    table.add_column("评分", justify="center", style="green", no_wrap=True)
    table.add_column("标题", style="bold")
    table.add_column("图片链接", style="blue underline")
    table.add_column("来源页", style="dim underline")

    for idx, item in enumerate(response.results, 1):
        score_str = f"{item.rerank_score:.2f}" + (" ★" if item.is_high_quality else "")
        img_link = item.image.url or item.image.originurl or "-"
        table.add_row(
            str(idx),
            score_str,
            Text(item.title or "无标题"),
            Text(img_link),
            Text(item.url or "-"),
        )

    console_out.print(table)


def format_image_results_markdown(
    response: ImageSearchResponse,
    show_summary: bool = True,
    show_content: bool = False,
) -> str:
    """Format image search results as Markdown string."""
    lines = [f"# 图片搜索结果 (共 {len(response.results)} 条, 类型: {response.type})\n"]
    for idx, item in enumerate(response.results, 1):
        lines.append(f"## {idx}. [{item.title or '无标题'}]({item.url})")
        meta = [f"**得分**: {item.rerank_score:.2f}"]
        if item.authority >= 0:
            meta.append(f"**权威度**: {item.authority}/4")
        if item.site_name:
            meta.append(f"**站点**: {item.site_name}")
        if item.date:
            meta.append(f"**日期**: {item.date}")
        lines.append(" - " + " | ".join(meta))
        lines.append("")

        img_link = item.image.url or item.image.originurl
        if img_link:
            lines.append(f"![{item.image.image_alt or item.title or 'image'}]({img_link})\n")
        if item.image.thumbnail_url:
            lines.append(f"- 缩略图: {item.image.thumbnail_url}")
        if item.image.originurl and item.image.originurl != img_link:
            lines.append(f"- 原图地址: {item.image.originurl}")
        if item.image.thumbnail_url or (item.image.originurl and item.image.originurl != img_link):
            lines.append("")

        quote_source = item.summary if (show_summary and item.summary) else item.snippet
        if quote_source:
            quoted = "\n".join(f"> {line}" for line in quote_source.splitlines())
            lines.append(f"{quoted}\n")

        if show_content and item.content:
            lines.append("### 图文正文\n")
            for seg in item.content:
                if seg.type == "image" and seg.img_url:
                    lines.append(f"![{seg.img_alt}]({seg.img_url})\n")
                elif seg.text:
                    lines.append(f"{seg.text}\n")

        lines.append("---")

    return "\n".join(lines)


def format_image_results_json(response: ImageSearchResponse) -> str:
    """Format image search results as pretty JSON."""
    return json.dumps(response.to_dict(), indent=2, ensure_ascii=False)


def format_image_results_urls(response: ImageSearchResponse) -> str:
    """Format image search results as newline-delimited image URLs for Unix piping."""
    urls = [
        best
        for item in response.results
        if (best := item.image.url or item.image.originurl or item.url)
    ]
    return "\n".join(urls)
