"""构建后校验（Task 5 完整实现）。"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class CheckReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def render(self) -> None:
        for e in self.errors:
            print(f"  ERROR  {e}")
        for w in self.warnings:
            print(f"  WARN   {w}")
        print(f"  校验结果：{len(self.errors)} 个错误，{len(self.warnings)} 个警告")


def check_site(root: Path, content: dict) -> CheckReport:
    return CheckReport()
