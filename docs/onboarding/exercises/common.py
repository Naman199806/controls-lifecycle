"""Shared by the five exercises: load the learner's file, or the known answer when FIRST_WEEK_SOLUTION=1."""
import importlib.util
import os
from pathlib import Path


def load(here: str):
    folder = Path(here).resolve().parent
    name = "solution" if os.environ.get("FIRST_WEEK_SOLUTION") == "1" else "workbook"
    spec = importlib.util.spec_from_file_location(f"{folder.name}_{name}", folder / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod
