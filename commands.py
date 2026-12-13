"""Command palette registry and fuzzy ranking, free of any terminal dependency."""


class Command:
    """One palette entry: what people type, the label, its keys and the action."""

    __slots__ = ("name", "title", "keys", "action", "order")

    def __init__(self, name, title, keys="", action=None, order=0):
        self.name = name
        self.title = title
        self.keys = keys
        self.action = action
        self.order = order

    def __repr__(self):
        return f"Command({self.name!r}, {self.title!r})"


def subsequence(needle, haystack):
    """Report whether needle appears in haystack in order, not necessarily together."""
    position = 0
    for character in haystack:
        if position < len(needle) and character == needle[position]:
            position += 1
    return position == len(needle)


def score(query, command):
    """Rank one command against a query, or return None when it does not match."""
    query = query.casefold().strip()
    if not query:
        return 0
    name = command.name.casefold()
    title = command.title.casefold()
    if name == query:
        return 100
    if name.startswith(query):
        return 85
    if query in name:
        return 70
    if any(word.startswith(query) for word in title.split()):
        return 55
    if query in title:
        return 40
    if subsequence(query, name):
        return 25
    if subsequence(query, title.replace(" ", "")):
        return 12
    return None


def rank(query, entries):
    """Return the matching commands, best first, preserving registration order on ties."""
    scored = []
    for position, command in enumerate(entries):
        value = score(query, command)
        if value is not None:
            scored.append((-value, command.order, position, command))
    scored.sort(key=lambda item: item[:3])
    return [command for *_, command in scored]


def visible_rows(matches, selected, height):
    """Return (first, rows) so the selection stays inside a window of height rows."""
    height = max(1, int(height))
    if not matches:
        return 0, []
    selected = min(max(0, int(selected)), len(matches) - 1)
    first = min(max(0, selected - height + 1), max(0, len(matches) - height))
    return first, matches[first:first + height]
