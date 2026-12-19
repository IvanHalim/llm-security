"""Execute this project's plain-Python notebooks in process, preserving rich outputs.

This avoids kernel sockets in restricted CI environments. Use JupyterLab normally for study.
Magics and shell escapes are intentionally unsupported; the shipped notebooks use plain Python.
"""

import argparse
import ast
from pathlib import Path

import matplotlib
import nbformat
from IPython.core.interactiveshell import InteractiveShell
from IPython.display import display
from IPython.utils.capture import capture_output
from matplotlib_inline.backend_inline import configure_inline_support, set_matplotlib_formats


def in_process(notebook):
    InteractiveShell.clear_instance()
    shell = InteractiveShell.instance()
    matplotlib.use("module://matplotlib_inline.backend_inline")
    configure_inline_support(shell, "module://matplotlib_inline.backend_inline")
    # The inline backend caches its configuration, but each new shell needs a PNG formatter.
    set_matplotlib_formats("png")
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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--kernel", action="store_true", help="Run each notebook in a fresh Python kernel"
    )
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    for path in sorted((root / "notebooks").glob("*.ipynb")):
        notebook = nbformat.read(path, as_version=4)
        if args.kernel:
            from nbclient import NotebookClient

            NotebookClient(
                notebook, kernel_name="python3", timeout=120, record_timing=False
            ).execute(cwd=str(root))
        else:
            in_process(notebook)
        nbformat.validate(notebook)
        code = [cell for cell in notebook.cells if cell.cell_type == "code"]
        if not code or any(
            c.execution_count is None or any(o.output_type == "error" for o in c.outputs)
            for c in code
        ):
            raise RuntimeError(f"Incomplete execution of {path.name}")
        nbformat.write(notebook, path)
        print(f"{path.name} passed {len(code)} code cells", flush=True)


if __name__ == "__main__":
    main()
