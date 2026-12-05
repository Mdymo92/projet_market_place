"""GraphQL depth limit: refuse a query nested deeper than MAX_DEPTH before any resolver runs.

A client chooses how deep its query goes. Without a limit, one request can ask for nested fields whose
resolvers each call MongoDB or another service (N+1, cost that grows with depth). Our schema is flat today
(products > items > fields: depth 3), so 5 leaves room for the screens and refuses abuse.
Introspection fields (__schema, __type) are not counted. Fragments are followed.
"""

from graphql import (
    FieldNode,
    FragmentDefinitionNode,
    FragmentSpreadNode,
    GraphQLError,
    InlineFragmentNode,
    OperationDefinitionNode,
    SelectionSetNode,
    ValidationRule,
)

MAX_DEPTH = 5


def query_depth(
    selection_set: SelectionSetNode | None, fragments: dict, level: int = 0, seen: frozenset = frozenset()
) -> int:
    if selection_set is None:
        return level
    deepest = level
    for node in selection_set.selections:
        if isinstance(node, FieldNode):
            if node.name.value.startswith("__"):
                continue
            depth = query_depth(node.selection_set, fragments, level + 1, seen)
        elif isinstance(node, InlineFragmentNode):
            depth = query_depth(node.selection_set, fragments, level, seen)
        elif isinstance(node, FragmentSpreadNode):
            name = node.name.value
            if name in seen or name not in fragments:  # a fragment cycle is reported by the standard rules
                continue
            depth = query_depth(fragments[name].selection_set, fragments, level, seen | {name})
        else:
            continue
        deepest = max(deepest, depth)
    return deepest


def depth_limit(max_depth: int = MAX_DEPTH) -> type[ValidationRule]:
    class DepthLimit(ValidationRule):
        def enter_operation_definition(self, node: OperationDefinitionNode, *_args):
            fragments = {
                d.name.value: d for d in self.context.document.definitions if isinstance(d, FragmentDefinitionNode)
            }
            depth = query_depth(node.selection_set, fragments)
            if depth > max_depth:
                self.report_error(
                    GraphQLError(
                        f"query depth {depth} is above the limit of {max_depth}",
                        node,
                        extensions={"code": "BAD_USER_INPUT"},
                    )
                )

    return DepthLimit
