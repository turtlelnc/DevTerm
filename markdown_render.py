"""Render Markdown into styled rows for a terminal, with no curses dependency."""
import re

STYLES = (
    "h1", "h2", "h3", "bold", "italic", "code", "link", "quote", "bullet", "rule",
    "fence", "fence-lang", "table",
)

HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*)$")
HEADING_CLOSE = re.compile(r"[ \t]+#+[ \t]*$")
FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*([^\s`]*)[^`]*$")
FENCE_CLOSE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*$")
RULE_LINE = re.compile(r"^ {0,3}(?:-{3,}|\*{3,}|_{3,})[ \t]*$")
BULLET_ITEM = re.compile(r"^([ \t]*)[-*+][ \t]+(.*)$")
ORDERED_ITEM = re.compile(r"^([ \t]*)(\d{1,9}[.)])[ \t]+(.*)$")
QUOTE_LINE = re.compile(r"^ {0,3}>[ ]?(.*)$")
INDENTED_CODE = re.compile(r"^(?: {4}|\t)(.*)$")
TABLE_DELIMITER = re.compile(r"^\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|?[ \t]*$")
REFERENCE_DEFINITION = re.compile(
    r"^ {0,3}\[([^\]]+)\]:[ \t]*(\S+)(?:[ \t]+(?:\"[^\"]*\"|'[^']*'|\([^()]*\)))?[ \t]*$"
)
INLINE = re.compile(
    r"`(?P<code>[^`]+)`"
    r"|\*\*(?P<bold1>.+?)\*\*"
    r"|(?<![A-Za-z0-9_])__(?P<bold2>.+?)__(?![A-Za-z0-9_])"
    r"|\*(?P<italic1>[^*]+?)\*"
    r"|(?<![A-Za-z0-9_])_(?P<italic2>[^_]+?)_(?![A-Za-z0-9_])"
    r"|<(?P<auto>[A-Za-z][A-Za-z0-9+.-]*://[^ <>]+)>"
    r"|\[(?P<text>[^\]\n]*)\]\((?P<target>[^)\s]*)(?:[ \t]+\"[^\"]*\")?\)"
    r"|\[(?P<ref>[^\]\n]+)\]\[(?P<label>[^\]\n]*)\]"
)

TAB = 4
MIN_WIDTH = 20
INDENT = "  "


def _blank():
    return [("", None)]


def visible_len(row):
    """Return the number of cells a rendered row occupies."""
    return sum(len(text) for text, _ in row)


def plain_markdown(source, width):
    """Render Markdown to plain strings, one per output row."""
    return ["".join(text for text, _ in row) for row in render_markdown(source, width)]


def _width(width):
    try:
        value = int(width)
    except (TypeError, ValueError):
        return MIN_WIDTH
    return max(MIN_WIDTH, value)


def _trim(text):
    return text.strip()


def _mean(span_style, style):
    return style if span_style is None else span_style


def _spanned(spans, style):
    return [(text, _mean(current, style)) for text, current in spans] or _blank()


def _merge(spans):
    merged = []
    for text, style in spans:
        if not text:
            continue
        if merged and merged[-1][1] == style:
            merged[-1] = (merged[-1][0] + text, style)
        else:
            merged.append((text, style))
    return merged or _blank()


def _definitions(lines):
    found = {}
    for line in lines:
        match = REFERENCE_DEFINITION.match(line)
        if match:
            found.setdefault(_trim(match[1]).casefold(), _trim(match[2]))
    return found


def _resolve(match, definitions):
    """Turn one inline match into spans plus the number of characters consumed."""
    consumed = len(match[0])
    if match["code"] is not None:
        return [(_trim(match["code"]), "code")], consumed
    if match["bold1"] is not None or match["bold2"] is not None:
        body = match["bold1"] if match["bold1"] is not None else match["bold2"]
        return _spanned(_inline(body, definitions), "bold"), consumed
    if match["italic1"] is not None or match["italic2"] is not None:
        body = match["italic1"] if match["italic1"] is not None else match["italic2"]
        return _spanned(_inline(body, definitions), "italic"), consumed
    if match["auto"] is not None:
        return [(match[0], "link")], consumed
    if match["target"] is not None:
        label = _trim(match["text"])
        target = _trim(match["target"])
        spans = [(label, "link")]
        if target and target != label:
            spans.append((" (" + target + ")", None))
        return spans, consumed
    label = _trim(match["ref"])
    target = definitions.get((_trim(match["label"]) or label).casefold())
    if target is None:
        return [(match[0], None)], consumed
    spans = [(label, "link")]
    if target != label:
        spans.append((" (" + target + ")", None))
    return spans, consumed


def _inline(text, definitions):
    """Split one line of Markdown into styled spans, keeping every character."""
    spans = []
    plain = []
    offset = 0
    while offset < len(text):
        character = text[offset]
        if character == "\\" and offset + 1 < len(text):
            plain.append(text[offset + 1])
            offset += 2
            continue
        if character in "`*_<[":
            match = INLINE.match(text, offset)
            if match:
                found, consumed = _resolve(match, definitions)
                if consumed:
                    if plain:
                        spans.append(("".join(plain), None))
                        plain = []
                    spans.extend(found)
                    offset += consumed
                    continue
        plain.append(character)
        offset += 1
    if plain:
        spans.append(("".join(plain), None))
    return _merge(spans)


def _tokens(spans):
    """Split spans into (word, style) pairs and the exact separator before each one."""
    words, separators = [], []
    pending, style, space = "", None, ""
    for text, span_style in spans:
        for character in text:
            if character.isspace():
                if pending:
                    words.append((pending, style if style is not None else span_style))
                    separators.append(space)
                    pending, style, space = "", None, " "
                elif words:
                    space = " "
            else:
                if not pending:
                    style = span_style
                pending += character
    if pending:
        words.append((pending, style))
        separators.append(space)
    return words, separators


def _split(word, limit):
    if limit <= 0:
        return [word]
    return [word[index:index + limit] for index in range(0, len(word), limit)] or [""]


def _fill(tokens, head, continuation, width):
    """Greedy fill: head opens the first row, continuation opens wrapped rows."""
    words, separators = tokens
    rows = []
    row = []
    row_head = list(head)
    limit = max(1, width - visible_len(row_head))
    for index, (word, style) in enumerate(words):
        separator = separators[index]
        while True:
            opening = separator if row else ""
            remaining = limit - visible_len(row)
            if not row and len(word) > remaining:
                piece, word = word[:remaining], word[remaining:]
                row.append((piece, style))
                rows.append(_merge(row_head + row))
                row, row_head = [], list(continuation)
                limit = max(1, width - visible_len(row_head))
                continue
            if row and len(opening) + len(word) > remaining:
                rows.append(_merge(row_head + row))
                row, row_head = [], list(continuation)
                limit = max(1, width - visible_len(row_head))
                continue
            if opening:
                row.append((opening, style))
            row.append((word, style))
            break
    rows.append(_merge(row_head + row))
    return rows


def _rule(width):
    return [("─" * width, "rule")]


def _fenced(lines, index, width):
    marker = FENCE_OPEN.match(lines[index])
    fence, language = marker[1], marker[2]
    rows = []
    if language:
        rows.append([(INDENT + language, "fence-lang")])
    body = []
    index += 1
    while index < len(lines):
        closing = FENCE_CLOSE.match(lines[index])
        if closing and closing[1][0] == fence[0] and len(closing[1]) >= len(fence):
            index += 1
            break
        body.append(lines[index])
        index += 1
    while body and not body[-1].strip():
        body.pop()
    for line in body:
        rows.append([((INDENT + line)[:width], "fence")])
    return rows or [_blank()], index


def _indented(lines, index, width):
    body = []
    while index < len(lines):
        match = INDENTED_CODE.match(lines[index])
        if not match:
            break
        body.append(match[1])
        index += 1
    while body and not body[-1].strip():
        body.pop()
    return [[((INDENT + line)[:width], "fence")] for line in body] or [_blank()], index


def _cells(line):
    body = line[1:-1] if line.endswith("|") else line[1:]
    return [_trim(cell) for cell in body.split("|")]


def _is_table(line, following):
    return bool(line.startswith("|") and line.endswith("|") and following
                and TABLE_DELIMITER.match(following))


def _table(lines, index, width):
    header = _cells(lines[index])
    index += 2
    body = []
    while index < len(lines) and lines[index].startswith("|") and lines[index].endswith("|"):
        body.append(_cells(lines[index]))
        index += 1
    columns = max([len(header)] + [len(row) for row in body])
    rows_of_cells = [header + [""] * (columns - len(header))]
    widths = [len(cell) for cell in rows_of_cells[0]]
    for row in body:
        row = row + [""] * (columns - len(row))
        rows_of_cells.append(row)
        for position, cell in enumerate(row):
            widths[position] = max(widths[position], len(cell))
    rows = []
    for number, row in enumerate(rows_of_cells):
        style = "bold" if number == 0 else "table"
        spans = []
        for position in range(columns):
            spans.append((row[position].ljust(widths[position]), style))
            if position != columns - 1:
                spans.append((" │ ", "table"))
        rows.append(_merge(spans))
    return rows, index


def _list_head(line, width):
    bullet = BULLET_ITEM.match(line)
    ordered = ORDERED_ITEM.match(line)
    if bullet is not None:
        level = min(3, len(bullet[1].expandtabs(TAB)) // 2)
        marker = INDENT * level + "• "
        body = bullet[2]
    elif ordered is not None:
        level = min(3, len(ordered[1].expandtabs(TAB)) // 2)
        marker = INDENT * level + ordered[2] + " "
        body = ordered[3]
    else:
        return None
    head = [(marker, "bullet" if bullet is not None else None)]
    continuation = [(" " * len(marker), None)]
    if len(marker) >= width - 4:
        head, continuation = [], []
    return head, continuation, body


def _starts_block(line, following):
    if not line.strip():
        return True
    if HEADING.match(line) or RULE_LINE.match(line) or FENCE_OPEN.match(line):
        return True
    if BULLET_ITEM.match(line) or ORDERED_ITEM.match(line) or QUOTE_LINE.match(line):
        return True
    if _is_table(line, following) or REFERENCE_DEFINITION.match(line):
        return True
    return False


def _paragraph(lines, index, definitions, width):
    parts = []
    total = len(lines)
    while index < total:
        following = lines[index + 1] if index + 1 < total else None
        if _starts_block(lines[index], following):
            break
        parts.append(_trim(lines[index]))
        index += 1
    joined = " ".join(part for part in parts if part)
    return _fill(_tokens(_inline(joined, definitions)), [], [], width), index


def _render(lines, width):
    definitions = _definitions(lines)
    rows = []
    index, total = 0, len(lines)
    while index < total:
        line = lines[index]
        following = lines[index + 1] if index + 1 < total else None
        if not line.strip():
            index += 1
            continue
        heading = HEADING.match(line)
        if heading:
            level = min(len(heading[1]), 3)
            title = _trim(HEADING_CLOSE.sub("", heading[2]))
            styled = _spanned(_inline(title, definitions), f"h{level}")
            rows.extend(_fill(_tokens(styled), [], [], width))
            if level == 1:
                rows.append(_rule(width))
            index += 1
            continue
        if FENCE_OPEN.match(line):
            block, index = _fenced(lines, index, width)
            rows.extend(block)
            continue
        if RULE_LINE.match(line):
            rows.append(_rule(width))
            index += 1
            continue
        if REFERENCE_DEFINITION.match(line):
            index += 1
            continue
        if _is_table(line, following):
            block, index = _table(lines, index, width)
            rows.extend(block)
            continue
        if QUOTE_LINE.match(line):
            while index < total and QUOTE_LINE.match(lines[index]):
                text = QUOTE_LINE.match(lines[index])[1]
                head = [("│ ", "quote")]
                rows.extend(_fill(_tokens(_inline(text, definitions)), head, head, width))
                index += 1
            continue
        if BULLET_ITEM.match(line) or ORDERED_ITEM.match(line):
            head, continuation, body = _list_head(line, width)
            rows.extend(_fill(_tokens(_inline(body, definitions)), head, continuation, width))
            index += 1
            continue
        if INDENTED_CODE.match(line):
            block, index = _indented(lines, index, width)
            rows.extend(block)
            continue
        block, index = _paragraph(lines, index, definitions, width)
        rows.extend(block)
    return rows or [_blank()]


def render_markdown(source, width):
    """Render Markdown into styled rows that never exceed width cells."""
    try:
        limit = _width(width)
        text = "" if source is None else str(source)
        normalised = text.replace("\r\n", "\n").replace("\r", "\n")
        return _render([line.expandtabs(TAB) for line in normalised.split("\n")], limit)
    except (TypeError, ValueError, RecursionError):
        return [_blank()]
