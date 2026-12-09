#!/usr/bin/env python
"""Renders the hypothesis tree (rich terminal output or HTML/graphviz export)."""
import argparse

from rich.console import Console
from rich.tree import Tree

from orchestrator import hypotheses


STATUS_COLORS = {"prouve": "green", "refute": "red", "non_resolu": "yellow"}
GRAPHVIZ_FILL = {"prouve": "#a6e3a1", "refute": "#f38ba8", "non_resolu": "#f9e2af"}


### Tree Rendering ###

def render_terminal_tree(index):
    """
    Renders the hypothesis tree to the terminal with color-coded status.

    Args:
        index (dict): The parsed state/index.json content.

    Returns:
        None: Prints the tree to standard output.
    """

    def add_branch(node, hypothesis_id):
        hypothesis = index["hypotheses"][hypothesis_id]
        label = f"[{STATUS_COLORS[hypothesis['statut']]}]{hypothesis_id}[/] " \
                f"({hypothesis['statut']}, {hypothesis['tokens'] // 1000}k tok)"
        branch = node.add(label)
        for child_id in hypothesis["enfants"]:
            add_branch(branch, child_id)

    root = Tree(f"Erdős {index['probleme_id']}")
    add_branch(root, index["racine"])
    Console().print(root)


def render_graphviz_tree(index, output_path="state/tree"):
    """
    Renders the hypothesis tree to an SVG file via graphviz.

    Args:
        index (dict): The parsed state/index.json content.
        output_path (str): The output path stem for the generated SVG.

    Returns:
        None: Writes <output_path>.svg to disk.
    """

    # Deferred import: graphviz is only needed for the optional HTML export
    import graphviz

    graph = graphviz.Digraph()
    for hypothesis_id, hypothesis in index["hypotheses"].items():
        graph.node(hypothesis_id,
                   f"{hypothesis_id}\\n{hypothesis['statut']}\\n{hypothesis['tokens'] // 1000}k tok",
                   style="filled", fillcolor=GRAPHVIZ_FILL[hypothesis["statut"]])
        if hypothesis["parent"]:
            graph.edge(hypothesis["parent"], hypothesis_id)
    graph.render(output_path, format="svg", cleanup=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--html", action="store_true")
    args = parser.parse_args()
    index = hypotheses.load_index()
    render_graphviz_tree(index) if args.html else render_terminal_tree(index)
