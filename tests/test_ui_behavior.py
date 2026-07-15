import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]


def test_ui_behavior_with_node():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required for the executable UI behavior tests")
    subprocess.run(
        [node, "--test", "tests/ui_behavior.test.mjs"],
        cwd=ROOT,
        check=True,
    )
