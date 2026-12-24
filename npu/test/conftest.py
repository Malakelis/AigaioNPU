# SPDX-License-Identifier: Apache-2.0
"""Lets pytest find the model without setting PYTHONPATH."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "model"))
