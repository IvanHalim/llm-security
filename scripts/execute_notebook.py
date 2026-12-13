"""Execute this project's plain-Python notebook in process, preserving rich outputs.

This avoids kernel sockets in restricted CI environments. Use JupyterLab normally for study.
Magics and shell escapes are intentionally unsupported; the shipped notebook uses plain Python.
"""

import ast
from pathlib import Path

import matplotlib
import nbformat
from IPython.core.interactiveshell import InteractiveShell
from IPython.display import display
from IPython.utils.capture import capture_output
from matplotlib_inline.backend_inline import configure_inline_support


def main():
    root = Path(__file__).resolve().parents[1]
    path = root / "notebooks/01_build_and_evaluate_the_lab.ipynb"
    notebook = nbformat.read(path, as_version=4)
    shell = InteractiveShell.instance()
    matplotlib.use("module://matplotlib_inline.backend_inline")
    configure_inline_support(shell, "module://matplotlib_inline.backend_inline")
    namespace = shell.user_ns
    namespace["__name__"] = "__main__"
    counter = 0
    for cell in notebook.cells:
        if cell.cell_type != "code":
            continue
        counter += 1
        tree = ast.parse(cell.source)
        final_expression = (
            tree.body.pop() if tree.body and isinstance(tree.body[-1], ast.Expr) else None
        )
        with capture_output() as captured:
            exec(compile(tree, f"notebook-cell-{counter}", "exec"), namespace)
            if final_expression is not None:
                value = eval(
                    compile(
                        ast.Expression(final_expression.value), f"notebook-cell-{counter}", "eval"
                    ),
                    namespace,
                )
                if value is not None:
                    display(value)
        outputs = []
        if captured.stdout:
            outputs.append(nbformat.v4.new_output("stream", name="stdout", text=captured.stdout))
        if captured.stderr:
            outputs.append(nbformat.v4.new_output("stream", name="stderr", text=captured.stderr))
        for item in captured.outputs:
            outputs.append(
                nbformat.v4.new_output("display_data", data=item.data, metadata=item.metadata)
            )
        cell.outputs = outputs
        cell.execution_count = counter
    nbformat.validate(notebook)
    nbformat.write(notebook, path)
    print(f"Executed {counter} code cells; saved notebook outputs.")


if __name__ == "__main__":
    main()
