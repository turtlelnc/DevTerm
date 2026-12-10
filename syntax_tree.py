"""C/C++ symbol extraction from a recoverable syntax tree."""
from threading import local

try:
    from tree_sitter import Language, Parser
    import tree_sitter_c
    import tree_sitter_cpp
except ImportError:
    Parser = None

DECLARATIONS = {
    "declaration", "field_declaration", "parameter_declaration",
    "optional_parameter_declaration", "function_definition", "type_definition",
}
NAMED_NODES = {
    "class_specifier": "type", "struct_specifier": "type", "union_specifier": "type",
    "enum_specifier": "type", "alias_declaration": "type",
    "namespace_definition": "namespace", "namespace_alias_definition": "namespace",
    "preproc_def": "macro", "preproc_function_def": "macro", "enumerator": "var",
}
IDENTIFIERS = {"identifier", "field_identifier", "type_identifier", "namespace_identifier"}
UNWRAP_WITHOUT_FIELD = {"parenthesized_declarator", "reference_declarator", "attributed_declarator"}


_parsers = local()


def parser_for(cpp):
    if Parser is None:
        return None
    parsers = getattr(_parsers, "by_language", None)
    if parsers is None:
        parsers = _parsers.by_language = {}
    if cpp not in parsers:
        grammar = tree_sitter_cpp if cpp else tree_sitter_c
        parsers[cpp] = Parser(Language(grammar.language()))
    return parsers[cpp]


def declarator_names(node, kind):
    while node is not None:
        if node.type in IDENTIFIERS:
            if not node.is_missing:
                yield node, kind
            return
        if node.type == "structured_binding_declarator":
            yield from ((child, "var") for child in node.named_children if child.type == "identifier")
            return
        nested = node.child_by_field_name("declarator")
        if node.type == "function_declarator" and kind == "var":
            # A parenthesized pointer inside a function declarator declares a variable.
            if nested is None or nested.type != "parenthesized_declarator":
                kind = "fn"
        if nested is None and node.type in UNWRAP_WITHOUT_FIELD and node.named_child_count:
            nested = node.named_child(0)
        if nested is None and node.type in {"qualified_identifier", "template_function"}:
            nested = node.child_by_field_name("name")
        node = nested


def tree_declarations(lines, cpp):
    parser = parser_for(cpp)
    if parser is None:
        return {}, True
    text = "\n".join(lines).encode("utf-8")
    root = parser.parse(text).root_node
    result = {}
    pending = [root]
    while pending:
        node = pending.pop()
        if node.type in DECLARATIONS:
            kind = "type" if node.type == "type_definition" else "var"
            names = (item for child in node.children_by_field_name("declarator")
                     for item in declarator_names(child, kind))
        elif node.type in NAMED_NODES:
            name = node.child_by_field_name("name")
            names = declarator_names(name, NAMED_NODES[node.type])
        else:
            names = ()
        for name, kind in names:
            value = text[name.start_byte:name.end_byte].decode("utf-8")
            if result.get(value, ("", 0))[0] != "type" or kind == "type":
                result[value] = (kind, name.start_point.row)
        pending.extend(reversed(node.named_children))
    return result, root.has_error
