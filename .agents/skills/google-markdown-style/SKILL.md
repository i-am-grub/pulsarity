---
name: google-markdown-style
description: >-
  Author, format, and review Markdown documentation according to the Google
  Markdown Style Guide and Pulsarity's Sphinx/MyST docs conventions (`docs/`).
  Use when creating, editing, or reviewing READMEs, guides, architecture docs,
  or any `.md` files in the repository.
---

# Markdown and Sphinx/MyST Style Guide

Write Markdown that is readable in raw source, consistent across renderers, and
compatible with Pulsarity's Sphinx + MyST documentation pipeline. Follow the
[Google Markdown Style Guide][gstyle] alongside the repository's Sphinx/MyST
conventions below.

## Document Layout and Wrapping

-   **Structure:** Start with a single `#` H1 heading matching the document's
    topic, followed by a concise 1–3 sentence introduction, `##`+ sections, and
    an optional `## See also` section at the bottom. Never use a second H1 or
    `[TOC]` (unsupported by both GitHub and Sphinx/MyST).
-   **80-character prose limit:** Wrap prose lines at 80 characters when
    possible. Exceptions include long URLs, tables, headings, and code blocks
    that cannot wrap cleanly.
-   **Whitespace:** Never leave trailing spaces, never use two trailing spaces
    for hard line breaks, and end every file with a single newline.

## Headings, Lists, Code, and Tables

-   **Headings:** Use ATX headings (`#`, `##`, `###`), never Setext underlines
    (`===`, `---`). Keep heading text unique and descriptive.
-   **Lists:** Use sequential numbering (`1.`, `2.`, `3.`), not repeated `1.`.
    Indent nested lists, multi-paragraph continuations, and fenced code blocks
    inside lists by **4 spaces** per level:

    ```markdown
    1.  First item.

        Continuation paragraph indented 4 spaces.

        -   Nested bullet indented 4 spaces.
    2.  Second item.
    ```

-   **Code & escaping:** Use backticks (`` `code` ``) for identifiers, paths,
    and flags. Always use fenced code blocks (```` ``` ````) with an explicit
    language tag (`python`, `ts`, `bash`, `text`, `protobuf`, `mermaid`). Omit
    leading `$` prompts in copyable shell snippets and escape line continuations
    with `\`.
-   **Links:** Anchor descriptive words naturally—never use "here", "link", or
    bare URLs as link text, and strip tracking query params. Use reference links
    sparingly (for long URLs or tables).
-   **Tables & HTML:** Use tables only for genuinely tabular data, keep cells
    concise, and avoid raw HTML unless Markdown cannot express the layout.

## Sphinx and MyST Conventions (`docs/`)

Documentation under `docs/` builds via Sphinx (`docs/conf.py`) into
`backend/pulsarity/docs` (served at `/docs`):

-   **Relative links are required in `docs/`:** Unlike standalone web docs,
    Sphinx/MyST resolves relative paths across directories (e.g.,
    `../README.md`, `../../plugin_dev/index.html`) and breaks on root-relative
    `/docs/...` links.
-   **Enabled MyST extensions:** `docs/conf.py` enables:
    -   `alert`: GitHub-style admonitions (`> [!NOTE]`, `> [!IMPORTANT]`,
        `> [!WARNING]`, `> [!CAUTION]`) rather than `> **Note:**`.
    -   `substitution`: `|version|` and `|release|` placeholders.
    -   `myst_fence_as_directive = ["mermaid"]`: plain ```` ```mermaid ````
        fences render as Mermaid diagrams.
-   **Directives & cross-references:** Use MyST colon/fence directives
    (```` ```{toctree} ````, ```` ```{include} ````, ```` ```{eval-rst} ````)
    and Python domain roles (`{py:mod}`, `{py:func}`, `{py:class}`) when
    linking to `pulsarity.api` references.
-   **Mermaid diagrams:** Quote node labels containing parentheses or brackets
    (`REST["REST API (webserver/http.py)"]`), avoid HTML tags in labels, and
    use relative `.html` targets in `click` directives.
-   **Verify doc builds:** When changing `docs/` structure, directives,
    diagrams, or `pulsarity.api` docstrings, build the HTML docs to confirm
    there are no broken refs or warnings:

    ```bash
    uv run sphinx-build -b html -d docs/_build/doctrees docs backend/pulsarity/docs
    ```

## Verification

-   Single `#` H1, ATX headings only, no `[TOC]`, trailing newline present, and
    no trailing whitespace.
-   Prose wrapped at 80 characters, sequential ordered lists, 4-space nested
    indents, and fenced code blocks with language tags.
-   Links use descriptive anchor text (and relative paths inside `docs/`).
-   MyST directives, alerts, and Mermaid blocks build cleanly under Sphinx.

[gstyle]: https://google.github.io/styleguide/docguide/style.html
