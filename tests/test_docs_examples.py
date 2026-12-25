from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _readme_python_blocks() -> list[str]:
    text = (ROOT / "README.md").read_text()
    return re.findall(r"```python\n(.*?)```", text, flags=re.DOTALL)


def test_readme_python_blocks_execute() -> None:
    blocks = _readme_python_blocks()
    assert len(blocks) == 2
    outputs = []
    for index, block in enumerate(blocks, start=1):
        result = subprocess.run(
            [sys.executable, "-c", block],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        assert result.returncode == 0, f"README block {index} failed:\n{result.stderr}"
        outputs.append(result.stdout)
    assert "Status: PASS" in outputs[0]
    assert "Tier: S" in outputs[0]
    assert "mean-return: 0.00097" in outputs[1]
    assert "Status: PASS" in outputs[1]


def test_examples_execute() -> None:
    for name in ("certify_strategy.py", "certify_metric.py"):
        result = subprocess.run(
            [sys.executable, str(ROOT / "examples" / name)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        assert result.returncode == 0, f"{name} failed:\n{result.stderr}"
        assert "PASS" in result.stdout
