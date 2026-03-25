# src/planner.py

from langchain_core.prompts import PromptTemplate
from src.utils.json_utils import extract_and_parse_json
import re

class Planner:
    """
    规划器类，负责将用户的主要任务分解为可执行的步骤。
    """
    def __init__(self, llm, data_representation):
        self.llm = llm
        self.data_representation = data_representation
        # 默认语言：python；若用户明确指定使用 R，则切换为 r
        self.selected_language = "python"
        # 定义用于规划的提示模板
        # 说明：
        # - 生物学验证步骤的自动添加逻辑已从 Planner 中移除，由执行阶段负责是否验证
        # - 这里仅负责规划分析步骤本身
        self.prompt_template = """你是一名专门从事生物信息学的规划助手。
请根据以下信息，为用户的 scRNA-seq 数据分析任务生成详细的任务规划。
输出格式为 JSON，以便于后续子任务的提取。

当前代码执行语言（由系统预先选择，请严格遵守）：
{language}

语言相关规则：
- 如果 language 为 "r"：
  - 请选择 R 生态的轨迹推断方法，例如 monocle3、slingshot、dynverse 等。
  - 不要选择依赖 Python/scanpy 的 PAGA、DPT 等方法。
- 如果 language 为 "python"：
  - 可以选择基于 scanpy 的 PAGA、DPT 等 Python 方法。

用户任务描述：
{user_task}

用户数据描述：
{data_representation}

输出格式要求：
{{
  "steps": [
    {{
      "id": 1,
      "description": "步骤一描述"
    }},
    {{
      "id": 2,
      "description": "步骤二描述"
    }},
    ...
  ]
}}

请确保输出的 JSON 格式正确，且包含所有必要的步骤。
"""

    def choose_language(self, user_task: str) -> str:
        """
        根据用户需求选择语言：
        - 用户明确指定 R/Seurat/monocle3/slingshot 等 → r
        - 用户明确指定 Python/scanpy 等 → python
        - 默认 → python
        """
        text = (user_task or "").strip()
        if not text:
            self.selected_language = "python"
            return self.selected_language

        t = text.lower()

        # 显式指定 python 优先（如果用户同时提到 r 和 python，以“最后一次明确指令”为准过于复杂，这里先做简单优先级）
        python_markers = [
            "python", "py", "scanpy", "squidpy", "anndata", "h5ad",
        ]
        r_markers = [
            "r语言", "用r", "使用r", "r代码", "seurat", "monocle", "monocle3", "slingshot", "dynverse", "bioconductor",
        ]

        # 中文/英文混写场景：匹配独立的 R（例如“用 R 做”）
        has_r_word = bool(re.search(r"(^|[^a-z0-9])r([^a-z0-9]|$)", t))

        wants_r = any(m in t for m in r_markers) or has_r_word
        wants_python = any(m in t for m in python_markers)

        if wants_r and not wants_python:
            self.selected_language = "r"
        elif wants_python and not wants_r:
            self.selected_language = "python"
        elif wants_r and wants_python:
            # 同时出现时：默认 python（更符合当前项目生态），除非出现更明确的“使用 R/用 R”
            if any(m in t for m in ["使用r", "用r", "r语言", "use r", "using r"]):
                self.selected_language = "r"
            else:
                self.selected_language = "python"
        else:
            self.selected_language = "python"

        return self.selected_language

    def get_selected_language(self) -> str:
        return self.selected_language

    def plan(self, user_task):
        # 先选择语言（默认 python；用户明确指定则切换）
        lang = self.choose_language(user_task)
        print(f"Planner 选择的代码语言：{lang}")

        prompt = PromptTemplate(
            input_variables=["user_task", "data_representation", "language"],
            template=self.prompt_template
        )
        formatted_prompt = prompt.format(
            user_task=user_task,
            data_representation=self.data_representation,
            language=lang,
        )

        # 使用 LLM 获取响应
        response = self.llm.invoke(formatted_prompt)
        print(response)

        # 尝试提取 JSON 并解析
        parsed_json = extract_and_parse_json(response)
        # 解析 JSON 响应
        if parsed_json:
            steps = parsed_json.get('steps', [])
            
            # 直接返回LLM规划的步骤（LLM已经在prompt指导下添加了生物学验证步骤）
            # 确保步骤id连续
            for idx, step in enumerate(steps, 1):
                step['id'] = idx
            
            print(f"规划完成，共 {len(steps)} 个步骤")
            # 检查是否包含生物学验证步骤
            validation_steps = [s for s in steps if "生物学合理性验证" in s.get('description', '') or "生物学验证" in s.get('description', '')]
            if validation_steps:
                print(f"检测到 {len(validation_steps)} 个生物学验证步骤（由LLM规划添加）")
            
            return steps
        else:
            print("规划器生成的 JSON 无法解析，请检查提示模板或 LLM 输出。")
            return []

    def generate_final_result(self):
        """
        生成最终结果，可能包括结果汇总、可视化等。
        """
        # 由于所有步骤的代码和结果都已在 Jupyter Notebook 中
        # 因此可以直接将 Notebook 作为最终结果
        pass
