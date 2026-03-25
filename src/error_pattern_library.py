import json
import re
from dataclasses import dataclass
import difflib
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class ErrorMatch:
    error_type: str
    description: str
    fix_strategy: str
    fix_hint: str
    matched_pattern: str
    matched_groups: Tuple[str, ...]
    confidence: float = 0.7


class ErrorPatternLibrary:
    """
    错误模式库：将常见错误聚类成可匹配的 pattern，并给出模板化修复提示。
    - 目标：在 optimize_code 前先“命中错误→给出定向修复提示”，减少 LLM 盲改。
    - 存储：JSON（默认带内置 patterns；若给定 json_path 则优先加载外部配置）。
    """

    def __init__(self, json_path: Optional[str] = None):
        self.json_path = Path(json_path) if json_path else None
        self._db = self._load_db()

    def _default_db(self) -> Dict[str, Any]:
        # 注意：这里的 fix_hint 尽量给“可执行的代码级动作”，而不是泛泛而谈。
        return {
            "version": "1.0",
            "error_patterns": [
                {
                    "id": "missing_module_skmisc",
                    "error_type": "ModuleNotFoundError",
                    "pattern": r"ModuleNotFoundError:\s+No module named ['\"](skmisc|scikit[-_]?misc)['\"]",
                    "description": "seurat_v3 变体依赖 scikit-misc / skmisc 未安装",
                    "fix_strategy": "替代实现（避免额外依赖）",
                    "fix_hint": (
                        "不要尝试安装包。将 `sc.pp.highly_variable_genes(..., flavor='seurat_v3')` "
                        "改为不依赖 scikit-misc 的方案，例如 `flavor='seurat'` 或 `flavor='cell_ranger'`。"
                    ),
                    "confidence": 0.95,
                },
                {
                    "id": "missing_scanpy_alias",
                    "error_type": "NameError",
                    "pattern": r"NameError:\s+name ['\"]sc['\"] is not defined",
                    "description": "未导入 scanpy 别名 sc",
                    "fix_strategy": "补充导入",
                    "fix_hint": "在代码顶部添加：`import scanpy as sc`。",
                    "confidence": 0.9,
                },
                {
                    "id": "missing_pandas_alias",
                    "error_type": "NameError",
                    "pattern": r"NameError:\s+name ['\"]pd['\"] is not defined",
                    "description": "未导入 pandas 别名 pd",
                    "fix_strategy": "补充导入",
                    "fix_hint": "在代码顶部添加：`import pandas as pd`。",
                    "confidence": 0.9,
                },
                {
                    "id": "keyerror_x_pca",
                    "error_type": "KeyError",
                    "pattern": r"KeyError:\s*['\"]X_pca['\"]",
                    "description": "缺少 PCA 表征（adata.obsm['X_pca']）",
                    "fix_strategy": "补齐前置步骤",
                    "fix_hint": (
                        "在使用 `X_pca`（如 neighbors / dpt / paga）之前，确保已运行：\n"
                        "1) `sc.pp.highly_variable_genes`（可选）\n"
                        "2) `sc.pp.scale`（可选）\n"
                        "3) `sc.tl.pca(adata, n_comps=50)`\n"
                        "并确认 `adata.obsm['X_pca']` 存在。"
                    ),
                    "confidence": 0.85,
                },
                {
                    "id": "attrerror_raw",
                    "error_type": "AttributeError",
                    "pattern": r"AttributeError:\s*'AnnData'\s+object\s+has\s+no\s+attribute\s+['\"]raw['\"]",
                    "description": "AnnData 未设置 raw",
                    "fix_strategy": "设置 raw 或避免依赖 raw",
                    "fix_hint": (
                        "如果后续分析/作图需要 `adata.raw`，在归一化/对数化后设置：`adata.raw = adata`。\n"
                        "否则改用 `adata.X`/`adata.layers['logcounts']` 等，不要访问 `adata.raw`。"
                    ),
                    "confidence": 0.8,
                },
                {
                    "id": "missing_leiden_key",
                    "error_type": "KeyError",
                    "pattern": r"KeyError:\s*['\"]leiden['\"]",
                    "description": "缺少 leiden 聚类标签（adata.obs['leiden']）",
                    "fix_strategy": "补齐聚类前置步骤",
                    "fix_hint": (
                        "在使用 `groupby='leiden'` 或构建 PAGA 之前，确保已运行：\n"
                        "1) `sc.pp.neighbors(adata, use_rep='X_pca')`\n"
                        "2) `sc.tl.leiden(adata, resolution=...)`\n"
                        "并确认 `adata.obs['leiden']` 存在。"
                    ),
                    "confidence": 0.85,
                },
            ],
        }

    def _load_db(self) -> Dict[str, Any]:
        if self.json_path and self.json_path.exists():
            with open(self.json_path, "r", encoding="utf-8") as f:
                return json.load(f)
        return self._default_db()

    def save(self, path: Optional[str] = None) -> None:
        """将当前库写回到 JSON，便于人工增量维护。"""
        out_path = Path(path) if path else self.json_path
        if not out_path:
            raise ValueError("未提供保存路径（json_path/path 均为空）")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(self._db, f, ensure_ascii=False, indent=2)

    def match(self, execution_result_or_error: str) -> Optional[ErrorMatch]:
        """对 execution_result（包含 Traceback）做正则匹配，返回命中的错误修复建议。"""
        if not execution_result_or_error:
            return None

        text = execution_result_or_error.strip()
        patterns: List[Dict[str, Any]] = self._db.get("error_patterns", [])

        for p in patterns:
            pat = p.get("pattern")
            if not pat:
                continue
            m = re.search(pat, text, flags=re.IGNORECASE | re.MULTILINE)
            if not m:
                continue

            groups = tuple(g for g in m.groups() if g is not None)
            fix_hint = p.get("fix_hint", "")

            # 支持简单的 {0}/{1} 占位符替换
            if groups and isinstance(fix_hint, str):
                try:
                    fix_hint = fix_hint.format(*groups)
                except Exception:
                    pass

            return ErrorMatch(
                error_type=p.get("error_type", "UnknownError"),
                description=p.get("description", ""),
                fix_strategy=p.get("fix_strategy", ""),
                fix_hint=fix_hint,
                matched_pattern=pat,
                matched_groups=groups,
                confidence=float(p.get("confidence", 0.7)),
            )

        return None

    def record_fix_event(
        self,
        *,
        output_jsonl_path: str,
        match: ErrorMatch,
        step_description: str,
        tools: Optional[List[Dict[str, Any]]] = None,
        execution_result_excerpt: Optional[str] = None,
        failed_code: str,
        fixed_code: str,
        attempt_failed: Optional[int] = None,
        attempt_fixed: Optional[int] = None,
    ) -> None:
        """
        记录一次“错误 → 修复成功”的事件到 JSONL，供后续离线归纳/更新 error_patterns.json。
        设计原则：
        - 不自动改写错误库（避免误学习）
        - 只记录关键上下文 + code diff（截断），便于人工/离线脚本总结
        """
        try:
            out_path = Path(output_jsonl_path)
            out_path.parent.mkdir(parents=True, exist_ok=True)

            failed_lines = (failed_code or "").splitlines(keepends=False)
            fixed_lines = (fixed_code or "").splitlines(keepends=False)
            diff = list(
                difflib.unified_diff(
                    failed_lines,
                    fixed_lines,
                    fromfile="failed.py",
                    tofile="fixed.py",
                    lineterm="",
                    n=3,
                )
            )

            event = {
                "timestamp": datetime.now().isoformat(),
                "step_description": step_description,
                "tools": tools or [],
                "attempt_failed": attempt_failed,
                "attempt_fixed": attempt_fixed,
                "error_match": {
                    "error_type": match.error_type,
                    "description": match.description,
                    "fix_strategy": match.fix_strategy,
                    "fix_hint": match.fix_hint,
                    "matched_pattern": match.matched_pattern,
                    "matched_groups": list(match.matched_groups),
                    "confidence": match.confidence,
                },
                "execution_result_excerpt": (execution_result_excerpt or "")[:2000],
                "failed_code_excerpt": (failed_code or "")[:4000],
                "fixed_code_excerpt": (fixed_code or "")[:4000],
                "diff_excerpt": "\n".join(diff[:400]),  # 防止过大
            }

            with open(out_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(event, ensure_ascii=False) + "\n")
        except Exception:
            # 记录失败不应影响主流程
            return


