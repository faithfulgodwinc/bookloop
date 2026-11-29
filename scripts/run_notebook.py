"""Execute the notebook top to bottom in a fresh kernel and save outputs in place.

    python scripts/run_notebook.py
"""
from pathlib import Path

import nbformat
from nbconvert.preprocessors import ExecutePreprocessor

ROOT = Path(__file__).resolve().parent.parent
path = ROOT / "notebooks" / "bookloop_analysis_and_models.ipynb"
nb = nbformat.read(path, as_version=4)
ExecutePreprocessor(timeout=900, kernel_name="python3").preprocess(
    nb, {"metadata": {"path": str(path.parent)}})
nbformat.write(nb, path)
print("executed", path)
