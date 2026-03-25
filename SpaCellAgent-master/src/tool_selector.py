# src/tool_selector.py

from langchain_core.prompts import PromptTemplate
import json
from src.tools.tool_registry import ToolRegistry
from src.utils.json_utils import extract_and_parse_json

class ToolSelector:
    """
    工具选择器，负责为当前任务步骤选择合适的工具。
    """
    def __init__(self, llm, language: str = "python"):
        self.llm = llm
        # 默认语言（可在运行过程中由 Planner 再覆盖）
        self.language = (language or "python").lower()
        self.tool_registry = ToolRegistry()
        # 定义工具选择器的系统提示
        self.prompt_template = """你是一名专业的生物信息学工具选择专家。
请根据用户的需求和当前任务步骤，从可用的工具列表中选择最合适的工具。
输出格式为 JSON。

当前代码语言（必须遵循，禁止跨语言选择工具）：
{language}

用户需求：
{user_requirements}

当前任务步骤：
{step_description}

可用工具列表（仅包含当前语言下可用的工具，每个工具都带有 name / description / language 字段）：
{available_tools}

输出格式要求：
{{
  "selected_tools": ["工具1", "工具2", ...]
}}

要求：
1、请确保输出的 JSON 格式必须正确，方便提取。
2、请确保选择的工具在可用工具列表中。
3、如果数据含有空间坐标，优先使用能够处理空间信息的工具；如果是单细胞数据，优先使用处理单细胞的工具。
4、请确保 selected_tools 是一个列表，包含了所选工具的名称。
5、严禁跨语言选择：只能从当前语言对应的工具列表中选择。
"""

    def set_language(self, language: str):
        """允许在运行时由 Planner 更新当前语言。"""
        self.language = (language or "python").lower()

    def select_tools(self, step_description, user_requirements):
        prompt = PromptTemplate(
            input_variables=["language", "user_requirements", "step_description", "available_tools"],
            template=self.prompt_template
        )
        formatted_prompt = prompt.format(
            language=self.language,
            user_requirements=user_requirements,
            step_description=step_description,
            available_tools=json.dumps(self.tool_registry.get_available_tools(language=self.language), ensure_ascii=False)
        )

        # 使用 LLM 获取响应
        response = self.llm.invoke(formatted_prompt)

        print(response)

        # 解析 JSON 响应
        parsed_json = extract_and_parse_json(response)

        print(parsed_json)

        if parsed_json:
            selected_tools = parsed_json.get('selected_tools', [])
            # 获取工具的文档（包含 language 字段）
            tools_docs = self.tool_registry.get_tools_docs(selected_tools)

            # 再次在代码侧严格过滤一次语言，防止 LLM 走神
            filtered = [t for t in tools_docs if t.get("language", self.language) == self.language]
            if len(filtered) < len(tools_docs):
                print("警告：部分选中的工具语言与当前语言不符，已在代码侧过滤。")
            return filtered
        else:
            print("工具选择器生成的 JSON 无法解析，请检查提示模板或 LLM 输出。")
            return []

