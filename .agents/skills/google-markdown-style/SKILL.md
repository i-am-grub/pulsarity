---
name: google-markdown-style
description: >-
  Author, format, and review Markdown documentation according to the Google
  Markdown Style Guide (https://google.github.io/styleguide/docguide/style.html).
  Use when creating, editing, or reviewing READMEs, guides, or any `.md` files
  in the repository.
---

# Google Markdown Style Guide

Write Markdown that is readable in raw source, portable across renderers,
simple to remember, and maintainable over time. Follow the conventions from the
[Google Markdown Style Guide][gstyle] when authoring or reviewing `.md` files.

## Document Layout

Structure standalone documentation pages in this order:

1.  **Title (`# H1`):** One H1 heading at the top matching or closely matching
    the filename.
2.  **Introduction:** 1–3 sentences giving a high-level overview of the topic.
3.  **Table of contents:** Place `[TOC]` immediately after the introduction if
    the target renderer supports it.
4.  **Sections (`## H2`+):** Organize body content under H2 and deeper
    headings. Never use a second H1.
5.  **See also:** Optional `## See also` section at the bottom for follow-up or
    related links.

## Line Length and Whitespace

-   **80-character limit:** Wrap prose lines at 80 characters when possible.
    Exceptions include long URLs, tables, headings, and code blocks that cannot
    be wrapped cleanly.
-   **No trailing whitespace:** Do not leave trailing spaces at the end of
    lines. Never use two trailing spaces for a line break (editors and linters
    strip them); use a paragraph break or, sparingly, a trailing `\`.

## Headings

-   Use ATX-style headings (`#`, `##`, `###`) rather than Setext underlines
    (`===`, `---`).
-   Use a single `#` H1 per document; use `##` and deeper for all subsections.
-   Keep heading text unique and descriptive.

## Lists

-   **Ordered lists:** Use real sequential numbering (`1.`, `2.`, `3.`), not
    repeated `1.`.
-   **Indentation:** Indent nested lists (both bulleted and numbered) and
    multi-paragraph list continuations by **4 spaces** so text aligns cleanly:

    ```markdown
    1.  First item.

        Continuation paragraph indented 4 spaces.

        -   Nested bullet indented 4 spaces.
    2.  Second item.
    ```

## Code and Escaping

-   **Inline code:** Use backticks (`` `code` ``) for identifiers, filenames,
    flags, and escaping special characters instead of backslash-escaping.
-   **Fenced code blocks:** Always prefer fenced code blocks (```` ``` ````)
    over 4-space indented code blocks.
-   **Language tags:** Always declare the language on fenced code blocks (for
    example, ```` ```python ````, ```` ```bash ````, ```` ```text ````).
-   **Shell snippets:** Escape newlines with `\` in multi-line commands meant
    for copy-pasting, and omit leading `$` prompts when users will copy the
    block.
-   **Code blocks in lists:** Indent fenced blocks by 4 spaces per nesting level
    so they do not break list numbering.

## Links

-   **Descriptive anchor text:** Anchor meaningful words naturally in the
    sentence. Never use "here", "link", or bare URLs as link text.
-   **Clean URLs:** Remove unnecessary query or tracking parameters.
-   **Relative paths:** Avoid `../../` relative paths across directories;
    prefer same-directory or root-relative paths where supported.
-   **Reference links:** Use reference-style links (`[text][ref]`) sparingly,
    primarily for very long URLs or inside tables.

## Tables and HTML

-   **Use tables sparingly:** Only use tables for genuinely tabular data that
    benefits from quick scanning. Prefer lists when a list is clearer.
-   **Keep cells concise:** Markdown tables do not wrap cell text cleanly
    across lines; keep cell values short and use reference links if needed.
-   **Prefer Markdown to HTML:** Avoid raw HTML tags unless strictly necessary
    (such as complex tables that Markdown cannot express).

## Review Checklist

Before finalizing any Markdown file, verify:

1.  There is exactly one `#` H1 heading and all headings use ATX syntax.
2.  Prose wraps at 80 characters (aside from URLs, tables, and code blocks).
3.  Lines have no trailing whitespace.
4.  Ordered lists use `1.`, `2.`, `3.` and nested items use 4-space indents.
5.  All code blocks are fenced with an explicit language tag.
6.  Links use descriptive anchor text and clean URLs.
7.  No unnecessary raw HTML is used.

[gstyle]: https://google.github.io/styleguide/docguide/style.html