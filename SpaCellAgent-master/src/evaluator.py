# src/evaluator.py

from langchain_core.prompts import PromptTemplate
from src.utils.response_utils import extract_response_content

class Evaluator:
    """
    评估器类，评估生成代码和执行结果的质量。
    """
    def __init__(self, llm):
        self.llm = llm
        # 定义评估器的系统提示
        self.prompt_template = """你是一名经验丰富的生物信息学专家。
请根据代码执行结果，判断执行是否成功，并给出评估。

**重要判断规则**：
1. 如果执行结果中包含以下任何关键词，说明执行失败：
   - "执行出错"、"执行失败"
   - "Error"、"Exception"、"Traceback"
   - "NameError"、"ValueError"、"TypeError"、"AttributeError" 等错误类型
   - "An error occurred while executing"

2. 如果执行结果中包含"执行成功"、"Notebook 已成功保存"，说明执行成功。

3. 如果执行结果中只有正常的输出信息（如 print 输出），没有错误信息，说明执行成功。

用户需求：
{user_requirements}

数据描述：
{data_description}

当前任务步骤：
{step_description}

代码执行结果：
{execution_result}

请严格按照以下格式输出（不要添加其他内容）：

评估结果：
[明确说明：执行成功 或 执行失败。如果失败，简要说明错误类型]

改进建议：
[如果执行失败，说明错误原因和修复方法；如果执行成功，请写"无"或"暂无"]
"""

    def evaluate(self, code, execution_result, step_description, user_requirements, data_description):
        prompt = PromptTemplate(
            input_variables=["user_requirements", "data_description", "step_description", "execution_result"],
            template=self.prompt_template
        )
        formatted_prompt = prompt.format(
            user_requirements=user_requirements,
            data_description=data_description,
            step_description=step_description,
            execution_result=execution_result
        )

        # 使用 LLM 获取响应
        response = self.llm.invoke(formatted_prompt)
        
        # 统一提取响应内容（支持 AIMessage 对象和字符串）
        return extract_response_content(response).strip()

    def is_result_satisfactory(self, evaluation, execution_result=None):
        """
        根据评估结果和执行结果，判断是否需要改进。
        
        参数:
            evaluation: LLM 的评估文本
            execution_result: 代码执行结果（可选）
        """
        # 首先直接检查执行结果中的错误关键词（不依赖 LLM）
        if execution_result:
            # 错误关键词列表
            error_keywords = [
                '执行出错', '执行失败', 'error', 'Error', 'ERROR',
                'Exception', 'Traceback', 'NameError', 'ValueError',
                'TypeError', 'AttributeError', 'KeyError', 'IndexError',
                'ImportError', 'RuntimeError', 'OSError', 'FileNotFoundError',
                'An error occurred', 'failed', 'Failed', 'FAILED',
                'cannot', 'Cannot', 'CANNOT', 'unable', 'Unable'
            ]
            
            execution_result_lower = execution_result.lower()
            if any(keyword.lower() in execution_result_lower for keyword in error_keywords):
                # 明确检测到错误，返回 False
                print(f"检测到执行错误关键词，判定为失败")
                return False
        
        # 如果执行结果包含成功关键词，直接返回成功
        if execution_result:
            success_keywords = ['执行成功', 'Notebook 已成功保存', '保存为']
            if any(keyword in execution_result for keyword in success_keywords):
                # 检查是否同时没有错误关键词
                execution_result_lower = execution_result.lower()
                error_keywords_lower = [kw.lower() for kw in ['error', 'exception', 'traceback', '执行出错']]
                if not any(kw in execution_result_lower for kw in error_keywords_lower):
                    print(f"检测到执行成功关键词，判定为成功")
                    return True
        
        # 然后检查 LLM 的评估
        if '改进建议' in evaluation:
            # 检查是否有改进建议
            evaluation_lower = evaluation.lower()
            if any(phrase in evaluation_lower for phrase in ['无', '暂无', '不需要', '没有', '无需']):
                return True
            else:
                return False  # 有改进建议，需要优化
        
        # 检查评估结果中是否明确说明执行失败
        if '执行失败' in evaluation or '失败' in evaluation:
            return False
        
        # 如果没有"改进建议"字段，默认认为需要改进
        return False
