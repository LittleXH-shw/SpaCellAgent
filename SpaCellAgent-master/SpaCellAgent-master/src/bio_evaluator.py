# src/bio_evaluator.py
"""
BioEvaluator — 轨迹推断生物学验证器

功能：
- 在 agent 完成轨迹推断（TI）步骤后，使用 PubMed 文献对结果进行生物学合理性验证
- 若验证不通过，将验证反馈传回，驱动 agent 重新优化代码
- 使用 NCBI E-utilities API（urllib 标准库，无额外依赖）

用法：
    bio_evaluator = BioEvaluator(llm, pubmed_api_key="your_ncbi_key")  # api_key 可选
    if bio_evaluator.is_ti_step(step_description):
        result = bio_evaluator.validate(step_description, execution_result, user_requirements, code)
        if not result.passed:
            # 将 result.feedback 注入 optimize_code 的 evaluation_feedback
"""

import json
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from langchain_core.prompts import PromptTemplate
from src.utils.response_utils import extract_response_content


# TI 关键词（与 code_programmer.py 中保持一致）
_TI_KEYWORDS = [
    "trajectory",
    "pseudotime",
    "ti 分析",
    "轨迹",
    "发育轨迹",
    "paga",
    "dpt",
    "trajectory inference",
    "trajectory analysis",
    "slingshot",
    "monocle",
    "lineage",
]


@dataclass
class BioValidationResult:
    """生物学验证结果"""
    passed: bool
    feedback: str                       # LLM 输出的验证说明 + 修复建议
    references: List[Dict] = field(default_factory=list)  # [{pmid, title, year, journal, url}, ...]
    search_query: str = ""              # 实际使用的 PubMed 搜索词（用于展示/调试）
    confidence: float = 0.0            # 置信度：有文献命中 0.8，否则 0.5，异常跳过 0.0


class BioEvaluator:
    """
    生物学验证器：在 TI 步骤完成后，通过 PubMed 文献验证推断结果的生物学合理性。

    验证四条标准：
    1. 推断的细胞谱系方向是否与已知生物学一致
    2. 根细胞/起始状态的选择是否合理
    3. 主要细胞类型/状态的转变是否有文献依据
    4. 伪时序梯度是否与已知分化过程吻合

    网络/LLM 异常时默认通过（不阻断主分析流程）。
    """

    PUBMED_ESEARCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
    PUBMED_ESUMMARY = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"

    def __init__(self, llm, pubmed_api_key: Optional[str] = None):
        self.llm = llm
        self.pubmed_api_key = pubmed_api_key  # 可选：NCBI API Key，可将速率限制从 3/s 提升到 10/s

    # ── TI 步骤检测 ──────────────────────────────────────────────────────────

    @staticmethod
    def is_ti_step(step_description: str) -> bool:
        """判断当前步骤是否为轨迹推断步骤"""
        text = step_description.lower()
        return any(kw in text for kw in _TI_KEYWORDS)

    # ── PubMed 检索 ──────────────────────────────────────────────────────────

    def search_pubmed(self, query: str, max_results: int = 3) -> List[Dict]:
        """
        通过 NCBI E-utilities API 搜索 PubMed 文献（默认取相关度最高的前 3 篇）。

        返回：[{pmid, title, year, journal, url}, ...]
        网络/解析异常时静默返回 []，不抛出异常。
        """
        try:
            # ── ESearch：获取 PMIDs ────────────────────────────────────────
            params: Dict = {
                "db": "pubmed",
                "term": query,
                "retmax": str(max_results),
                "retmode": "json",
                "sort": "relevance",   # 按相关度降序，确保取最相关的前 N 篇
            }
            if self.pubmed_api_key:
                params["api_key"] = self.pubmed_api_key

            url = self.PUBMED_ESEARCH + "?" + urllib.parse.urlencode(params)
            req = urllib.request.Request(url, headers={"User-Agent": "SpaCellAgent/1.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                esearch_data = json.loads(resp.read().decode("utf-8"))

            pmids: List[str] = esearch_data.get("esearchresult", {}).get("idlist", [])
            if not pmids:
                return []

            # NCBI 速率限制：无 API Key 3 req/s，有 Key 10 req/s
            time.sleep(0.34 if not self.pubmed_api_key else 0.11)

            # ── ESummary：获取标题/期刊/年份 ──────────────────────────────
            params2: Dict = {
                "db": "pubmed",
                "id": ",".join(pmids),
                "retmode": "json",
            }
            if self.pubmed_api_key:
                params2["api_key"] = self.pubmed_api_key

            url2 = self.PUBMED_ESUMMARY + "?" + urllib.parse.urlencode(params2)
            req2 = urllib.request.Request(url2, headers={"User-Agent": "SpaCellAgent/1.0"})
            with urllib.request.urlopen(req2, timeout=15) as resp2:
                esummary_data = json.loads(resp2.read().decode("utf-8"))

            result_docs = esummary_data.get("result", {})
            results: List[Dict] = []
            for pmid in pmids:
                doc = result_docs.get(pmid, {})
                results.append({
                    "pmid": pmid,
                    "title": doc.get("title", ""),
                    "year": (doc.get("pubdate", "") or "")[:4],
                    "journal": doc.get("source", ""),
                    "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                })

            return results

        except Exception:
            # PubMed 不可用时静默返回空列表，不影响主分析流程
            return []

    # ── 查询词构建 ────────────────────────────────────────────────────────────

    def _build_search_query(
        self,
        step_description: str,
        execution_result: str,
        user_requirements: str,
    ) -> str:
        """
        使用 LLM 从执行输出中提取生物学关键词，构建 PubMed 查询词（英文）。
        异常时返回通用 fallback 查询。
        """
        prompt_template = """你是一名生物信息学专家。请从以下轨迹推断分析的输出中，提取核心生物学信息并构建一个 PubMed 搜索查询词（英文）。

**分析任务**：{user_requirements}
**步骤描述**：{step_description}
**执行输出（摘要）**：{execution_result}

**要求**：
1. 识别细胞类型/谱系、组织类型、物种信息（如 T cell, hematopoiesis, mouse）
2. 识别所用的 TI 方法（PAGA / DPT / slingshot / monocle3）
3. 构建简洁的 PubMed 查询，示例格式：(trajectory inference OR pseudotime) AND (T cell differentiation) AND single-cell

**只输出查询词本身，不要有任何解释或前缀。**"""

        try:
            prompt = PromptTemplate(
                input_variables=["user_requirements", "step_description", "execution_result"],
                template=prompt_template,
            )
            resp = self.llm.invoke(prompt.format(
                user_requirements=user_requirements,
                step_description=step_description,
                execution_result=execution_result[:1000],
            ))
            query = extract_response_content(resp).strip()

            # 确保查询词包含 TI 相关词汇
            if not any(kw in query.lower() for kw in ["trajectory", "pseudotime", "lineage"]):
                query = f"(trajectory inference OR pseudotime) AND ({query})"

            return query[:300]  # PubMed 查询词长度限制

        except Exception:
            return "trajectory inference single cell RNA sequencing"

    # ── 生物学验证主方法 ──────────────────────────────────────────────────────

    def validate(
        self,
        step_description: str,
        execution_result: str,
        user_requirements: str,
        code: str,
    ) -> BioValidationResult:
        """
        对 TI 步骤的执行结果进行生物学合理性验证。

        流程：
        1. LLM 提取关键词 → 构建 PubMed 查询
        2. 搜索 PubMed 文献（相关度最高的前 3 篇）
        3. LLM 综合文献 + 执行输出判断生物学合理性
        4. 解析 LLM 输出 → BioValidationResult

        LLM 调用失败时默认 passed=True（不阻断流程）。
        """
        # ── Step 1: 构建查询词 & 搜索 PubMed ──────────────────────────────
        search_query = self._build_search_query(step_description, execution_result, user_requirements)
        references = self.search_pubmed(search_query)

        # ── Step 2: 格式化文献列表 ─────────────────────────────────────────
        if references:
            ref_text = "\n".join(
                f"- [{r['year']}] {r['title']} ({r['journal']}) PMID:{r['pmid']}"
                for r in references
            )
        else:
            ref_text = "（未找到相关文献，请依据专业知识判断）"

        confidence = 0.8 if references else 0.5

        # ── Step 3: LLM 生物学合理性评估 ──────────────────────────────────
        validation_prompt_template = """你是一名资深生物信息学专家，擅长单细胞转录组学和轨迹推断。请根据以下 PubMed 文献，对轨迹推断结果进行生物学合理性验证。

**分析任务**：{user_requirements}
**步骤描述**：{step_description}
**代码执行输出**：
{execution_result}

**相关 PubMed 文献**（可能不完整，请结合你的专业知识综合判断）：
{references}

**验证标准**（逐条思考）：
1. 推断的细胞谱系方向是否与已知生物学一致？
2. 根细胞/起始状态的选择是否合理？
3. 主要细胞类型/状态的转变是否有文献依据？
4. 伪时序梯度是否与已知分化过程吻合？

请严格按照以下格式输出（不要添加其他内容）：

验证结论：[通过 或 不通过]
验证说明：[2-3 句话说明理由；通过时简要说明合理之处；不通过时指出具体的生物学问题]
修复建议：[不通过时给出具体的代码修改方向，如"修改根节点为早期祖先细胞群"、"调整 PAGA 连接阈值"、"修正细胞类型注释"等；通过时写"无"]"""

        try:
            prompt = PromptTemplate(
                input_variables=["user_requirements", "step_description", "execution_result", "references"],
                template=validation_prompt_template,
            )
            resp = self.llm.invoke(prompt.format(
                user_requirements=user_requirements,
                step_description=step_description,
                execution_result=execution_result[:1500],
                references=ref_text,
            ))
            result_text = extract_response_content(resp).strip()

            # 解析验证结论
            passed = (
                "验证结论：通过" in result_text
                or "验证结论: 通过" in result_text
                or "验证结论:通过" in result_text
            )

            return BioValidationResult(
                passed=passed,
                feedback=result_text,
                references=references,
                search_query=search_query,
                confidence=confidence,
            )

        except Exception as exc:
            # LLM 调用失败 → 默认通过，不阻断主分析流程
            return BioValidationResult(
                passed=True,
                feedback=f"生物学验证已跳过（LLM 调用失败：{exc}）",
                references=references,
                search_query=search_query,
                confidence=0.0,
            )
