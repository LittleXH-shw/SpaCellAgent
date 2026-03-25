# src/report_generator.py

from datetime import datetime
from langchain_core.prompts import PromptTemplate
from src.utils.response_utils import extract_response_content
import os
import pandas as pd

class ReportGenerator:
    """
    报告生成器，负责为每个步骤生成解释报告，并生成最终的 Markdown 格式报告。
    """
    def __init__(self, llm, prompts_config_path=None):
        self.llm = llm
        self.step_reports = []
        
        # 初始化提示词模板（使用 PromptTemplate，与 CellAgent 其他模块保持一致）
        self._init_prompt_templates()
    
    def _init_prompt_templates(self):
        """初始化提示词模板"""
        # 步骤解释报告的提示词模板
        self.step_explanation_template = PromptTemplate(
            input_variables=["step_description", "code", "execution_summary", "data_description"],
            template="""你是一名专业的生物信息学分析专家。
请为以下分析步骤生成详细的解释报告。

当前任务步骤：
{step_description}

执行的代码：
```python
{code}
```

执行结果摘要：
{execution_summary}

数据描述：
{data_description}

请生成一份详细的解释报告，包括：
1. 该步骤的目的和意义
2. 代码执行的关键操作
3. 结果的含义和生物学意义
4. 该步骤在整个分析流程中的作用

要求：
- 使用清晰、专业的语言，避免过于技术化的术语
- 重点说明该步骤对整体分析的贡献
- 如果执行失败，请说明可能的原因和改进方向
"""
        )
        
        # 最终汇总报告的提示词模板
        self.final_summary_template = PromptTemplate(
            input_variables=["user_task", "data_description", "step_summaries"],
            template="""你是一名专业的生物信息学分析专家。
请基于以下完整的分析流程，生成一份综合分析报告。

用户任务描述：
{user_task}

数据描述：
{data_description}

已完成的步骤：
{step_summaries}

请生成一份完整的分析报告，包括：
1. 分析概述（简要说明分析目标和数据特点）
2. 每个步骤的关键发现和意义
3. 整体结论（综合分析结果）
4. 建议的后续分析方向或改进建议

要求：
- 报告应该结构清晰、逻辑连贯，突出关键发现
- 使用专业的生物学术语，但保持可读性
- 如果某些步骤执行失败，请在报告中说明并给出建议
"""
        )
    
    def generate_step_report(self, step_info):
        """
        为单个步骤生成解释报告
        
        参数:
            step_info: 包含步骤信息的字典，包括：
                - step_number: 步骤编号
                - description: 步骤描述
                - code: 执行的代码
                - execution_result: 执行结果
                - data_description: 数据描述
                - success: 是否成功
        """
        step_number = step_info.get('step_number', 0)
        step_description = step_info.get('description', '')
        code = step_info.get('code', '')
        execution_result = step_info.get('execution_result', '')
        data_description = step_info.get('data_description', '')
        success = step_info.get('success', True)
        
        # 提取执行结果摘要（避免太长）
        execution_summary = self._extract_execution_summary(execution_result)
        
        # 限制代码长度，避免 prompt 过长
        code_display = code[:1000] + '\n... (代码已截断)' if len(code) > 1000 else code
        
        # 使用 PromptTemplate 构建 prompt
        formatted_prompt = self.step_explanation_template.format(
            step_description=step_description,
            code=code_display,
            execution_summary=execution_summary,
            data_description=data_description
        )
        
        # 调用 LLM 生成解释
        try:
            response = self.llm.invoke(formatted_prompt)
            explanation = extract_response_content(response)
        except Exception as e:
            print(f"生成步骤 {step_number} 报告时出错: {e}")
            explanation = f"步骤执行{'成功' if success else '失败'}，但无法生成详细解释。错误信息：{str(e)}"
        
        # 保存步骤报告
        step_report = {
            'step_number': step_number,
            'description': step_description,
            'explanation': explanation,
            'code': code,
            'execution_summary': execution_summary,
            'success': success
        }
        self.step_reports.append(step_report)
        
        return step_report
    
    def generate_final_report(self, user_task, data_description):
        """
        生成最终汇总报告
        
        参数:
            user_task: 用户任务描述
            data_description: 数据描述
        """
        # 格式化步骤摘要
        step_summaries = self._format_step_summaries()
        
        # 使用 PromptTemplate 构建 prompt
        formatted_prompt = self.final_summary_template.format(
            user_task=user_task,
            data_description=data_description,
            step_summaries=step_summaries
        )
        
        # 调用 LLM 生成最终报告
        try:
            response = self.llm.invoke(formatted_prompt)
            final_summary = extract_response_content(response)
        except Exception as e:
            print(f"生成最终报告时出错: {e}")
            final_summary = f"无法生成最终报告摘要。错误信息：{str(e)}"
        
        return final_summary
    
    def generate_markdown_report(self, user_task, data_file_path, data_description, output_path=None):
        """
        生成 Markdown 格式的完整报告
        
        参数:
            user_task: 用户任务描述
            data_file_path: 数据文件路径
            data_description: 数据描述
            output_path: 输出文件路径（可选）
        """
        report_lines = []
        
        # 报告头部
        report_lines.append("# 单细胞 RNA-Seq 分析报告\n")
        report_lines.append(f"**生成时间**：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n")
        report_lines.append(f"**任务描述**：{user_task}\n\n")
        report_lines.append(f"**数据文件**：`{data_file_path}`\n\n")
        report_lines.append(f"**数据概览**：\n```\n{data_description}\n```\n\n")
        report_lines.append("---\n\n")
        
        # 每个步骤的详细报告
        report_lines.append("## 分析步骤详情\n\n")
        for step_report in self.step_reports:
            step_num = step_report['step_number']
            desc = step_report['description']
            success = step_report['success']
            
            report_lines.append(f"### 步骤 {step_num}：{desc}\n\n")
            report_lines.append(f"**执行状态**：{'✓ 成功' if success else '✗ 失败'}\n\n")
            
            # 代码片段
            code = step_report['code']
            if code:
                # 限制代码显示长度
                code_display = code[:500] + '...' if len(code) > 500 else code
                report_lines.append(f"**执行代码**：\n```python\n{code_display}\n```\n\n")
            
            # 执行结果摘要
            exec_summary = step_report.get('execution_summary', '')
            if exec_summary:
                report_lines.append(f"**执行结果摘要**：\n```\n{exec_summary}\n```\n\n")
            
            # 详细解释
            explanation = step_report.get('explanation', '')
            if explanation:
                report_lines.append(f"**详细解释**：\n\n{explanation}\n\n")
            
            report_lines.append("---\n\n")
        
        # 最终总结
        report_lines.append("## 分析总结\n\n")
        final_summary = self.generate_final_report(user_task, data_description)
        report_lines.append(f"{final_summary}\n\n")
        
        # 报告尾部
        report_lines.append("---\n\n")
        report_lines.append(f"*报告由 CellAgent 自动生成*\n")
        
        # 合并所有行
        report_content = "\n".join(report_lines)
        
        # 保存报告
        if output_path:
            self.save_report(report_content, output_path)
        
        return report_content
    
    def save_report(self, report_content, output_path):
        """
        保存报告到文件
        
        参数:
            report_content: 报告内容
            output_path: 输出文件路径
        """
        # 确保目录存在
        output_dir = os.path.dirname(output_path)
        if output_dir and not os.path.exists(output_dir):
            os.makedirs(output_dir)
        
        # 保存 Markdown 文件
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(report_content)
        
        print(f"报告已保存至: {output_path}")
    
    def _extract_execution_summary(self, execution_result, max_length=500):
        """
        从执行结果中提取摘要
        
        参数:
            execution_result: 完整的执行结果
            max_length: 最大长度
        """
        if not execution_result:
            return "无执行结果"
        
        # 如果执行成功，提取关键信息
        if '执行成功' in execution_result or 'Notebook 已成功保存' in execution_result:
            # 提取文件路径等信息
            lines = execution_result.split('\n')
            summary_lines = []
            for line in lines:
                if '保存' in line or '成功' in line or '完成' in line:
                    summary_lines.append(line.strip())
                    if len('\n'.join(summary_lines)) > max_length:
                        break
            return '\n'.join(summary_lines) if summary_lines else execution_result[:max_length]
        
        # 如果执行失败，提取错误信息
        elif '执行出错' in execution_result or 'Error' in execution_result:
            # 提取错误类型和消息
            lines = execution_result.split('\n')
            error_lines = []
            for line in lines:
                if any(keyword in line for keyword in ['Error', 'Exception', 'Traceback', '错误']):
                    error_lines.append(line.strip())
                    if len('\n'.join(error_lines)) > max_length:
                        break
            return '\n'.join(error_lines) if error_lines else execution_result[:max_length]
        
        # 其他情况，直接截取
        return execution_result[:max_length] + '...' if len(execution_result) > max_length else execution_result
    
    def _format_step_summaries(self):
        """
        格式化步骤摘要，用于最终报告生成
        """
        summaries = []
        for step_report in self.step_reports:
            step_num = step_report['step_number']
            desc = step_report['description']
            success = step_report['success']
            explanation = step_report.get('explanation', '')
            
            summary = f"步骤 {step_num}：{desc}\n"
            summary += f"状态：{'成功' if success else '失败'}\n"
            if explanation:
                # 只取解释的前200字符
                summary += f"关键发现：{explanation[:200]}...\n"
            summaries.append(summary)
        
        return "\n\n".join(summaries)
    
    def clear_reports(self):
        """清空所有报告"""
        self.step_reports = []

