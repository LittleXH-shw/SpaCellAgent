#src/code_sandbox.py

import nbformat
from nbconvert.preprocessors import ExecutePreprocessor
import os
import traceback
from datetime import datetime

class CodeSandbox:
    """
    代码沙箱，使用 Jupyter Notebook 来执行代码。
    
    支持按 kernel_name（如 python3 / ir）切换执行语言。
    """
    def __init__(self, notebook_path, kernel_name: str = "python3"):
        """
        初始化沙箱，指定要保存的 Notebook 路径。
        
        :param notebook_path: Notebook 文件的保存路径
        :param kernel_name: 默认使用的 Jupyter kernel 名称（Python 通常为 python3，R 通常为 ir）
        """
        self.notebook_path = notebook_path
        self.kernel_name = kernel_name
        self.nb = nbformat.v4.new_notebook()
        self.nb['cells'] = []

    def clear_cells(self):
        """
        清除所有代码单元格，用于在每次尝试前清理之前的代码。
        """
        self.nb['cells'] = []

    def add_code_cell(self, code):
        """
        添加代码单元格到 Notebook。
        
        :param code: 要执行的代码
        """
        cell = nbformat.v4.new_code_cell(code)
        self.nb['cells'].append(cell)

    def _generate_unique_filename(self, base_path):
        """
        生成唯一的文件名，如果文件存在则在文件名后添加时间戳或递增编号。
        
        :param base_path: 基础文件路径
        :return: 不重名的文件路径
        """
        if not os.path.exists(base_path):
            return base_path
        else:
            # 添加时间戳避免重名
            base, ext = os.path.splitext(base_path)
            timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            return f"{base}_{timestamp}{ext}"

    def execute_notebook(self, kernel_name: str | None = None):
        """
        执行 Notebook 并保存结果。
        
        :return: 执行结果信息，成功或错误信息
        """
        try:
            # 获取 Notebook 保存的目录路径
            notebook_dir = os.path.dirname(self.notebook_path)
            if not os.path.exists(notebook_dir):
                os.makedirs(notebook_dir)

            # 检查是否有重名文件，生成唯一文件名
            unique_notebook_path = self._generate_unique_filename(self.notebook_path)

            # ExecutePreprocessor 设置（允许调用方覆盖 kernel_name）
            effective_kernel = kernel_name or self.kernel_name or "python3"
            ep = ExecutePreprocessor(timeout=600, kernel_name=effective_kernel)

            # 设置工作目录为 Notebook 所在目录
            execute_path = {'metadata': {'path': notebook_dir if notebook_dir else './'}}

            # 执行 Notebook
            print(f"正在执行 Notebook: {unique_notebook_path}")
            ep.preprocess(self.nb, execute_path)

            # **关键修复**：检查每个 cell 的输出，提取错误信息
            error_outputs = []
            for i, cell in enumerate(self.nb.cells):
                if cell.cell_type == 'code':
                    # 检查 cell 的输出
                    if hasattr(cell, 'outputs') and cell.outputs:
                        for output in cell.outputs:
                            # 检查是否是错误输出
                            if output.output_type == 'error':
                                # 提取完整的错误信息
                                error_info = {
                                    'cell_index': i,
                                    'ename': output.get('ename', 'UnknownError'),
                                    'evalue': output.get('evalue', ''),
                                    'traceback': output.get('traceback', [])
                                }
                                error_outputs.append(error_info)
                            
                            # 也检查 text 输出中是否包含错误关键词
                            elif output.output_type == 'stream' and output.get('name') == 'stderr':
                                error_text = ''.join(output.get('text', []))
                                if any(keyword in error_text for keyword in ['Error', 'Exception', 'Traceback']):
                                    error_outputs.append({
                                        'cell_index': i,
                                        'type': 'stderr',
                                        'message': error_text
                                    })

            # 如果发现错误，构建错误消息
            if error_outputs:
                error_messages = []
                for err in error_outputs:
                    if 'traceback' in err:
                        # 构建完整的 Traceback
                        tb_lines = err.get('traceback', [])
                        error_msg = f"Cell [{err['cell_index']}] 执行出错：\n"
                        error_msg += f"错误类型: {err['ename']}\n"
                        error_msg += f"错误消息: {err['evalue']}\n"
                        if tb_lines:
                            error_msg += "Traceback:\n" + ''.join(tb_lines)
                        error_messages.append(error_msg)
                    else:
                        error_messages.append(f"Cell [{err['cell_index']}] 错误: {err.get('message', '')}")
                
                error_message = "\n\n".join(error_messages)
                print(f"检测到执行错误：\n{error_message}")
                
                # 即使有错误，也保存 Notebook（包含错误信息）
                with open(unique_notebook_path, 'w', encoding='utf-8') as f:
                    nbformat.write(self.nb, f)
                
                return f"执行出错：\n{error_message}"

            # 保存执行后的 Notebook
            with open(unique_notebook_path, 'w', encoding='utf-8') as f:
                nbformat.write(self.nb, f)

            print(f"Notebook 已成功保存到: {unique_notebook_path}")
            return f"执行成功，保存为: {unique_notebook_path}"

        except Exception as e:
            # 捕获完整的 Traceback 信息，包括错误堆栈
            error_traceback = traceback.format_exc()
            error_message = f"执行出错：\n{error_traceback}\n\n错误类型: {type(e).__name__}\n错误消息: {str(e)}"
            print(error_message)
            return error_message
