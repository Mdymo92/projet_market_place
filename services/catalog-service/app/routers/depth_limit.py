"""Limite de profondeur GraphQL : refuser une requête imbriquée plus profond que MAX_DEPTH avant qu'aucun resolver ne
tourne.

Un client choisit la profondeur de sa requête. Sans limite, une requête peut demander des champs imbriqués dont
les resolvers appellent chacun MongoDB ou un autre service (N+1, coût qui grandit avec la profondeur). Notre schéma
est plat aujourd'hui
(products > items > champs : profondeur 3), donc 5 laisse de la place aux écrans et refuse les abus.
Les champs d'introspection (__schema, __type) ne sont pas comptés. Les fragments sont suivis.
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
            if name in seen or name not in fragments:  # un cycle de fragments est signalé par les règles standard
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
