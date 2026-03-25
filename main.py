# main.py

from src.planner import Planner
from src.executor import Executor
from src.evaluator import Evaluator
from src.memory import GlobalMemory
from src.code_sandbox import CodeSandbox
from src.utils.logger_utils import ExecutionLogger
from src.report_generator import ReportGenerator
from src.data_preview import preview_data_file
from src.error_pattern_library import ErrorPatternLibrary
from src.utils.path_utils import normalize_path_slashes
from datetime import datetime
import os
import time

# 加载 .env 文件中的环境变量
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    print("提示: 安装 python-dotenv 可以支持从 .env 文件加载配置")
    print("运行: pip install python-dotenv")

# LLM 配置选项
# 注意：langchain_openai 和 langchain_community 的导入在 init_llm() 函数内部进行
# 这样可以避免在未安装相应包时出现导入错误

# from fastapi import FastAPI  
# from langserve import add_routes

# from langchain.memory import ConversationBufferMemory

def init_llm():
    """
    初始化 LLM，支持多种配置方式：
    1. DeepSeek API（通过环境变量配置）
    2. OpenAI API（通过环境变量配置）
    3. Ollama 本地模型（默认配置）
    """
    # 优先检查环境变量配置
    deepseek_api_key = os.getenv('DEEPSEEK_API_KEY')
    openai_api_key = os.getenv('OPENAI_API_KEY')
    
    if deepseek_api_key:
        # 使用 DeepSeek API
        try:
            from langchain_openai import ChatOpenAI
            print("正在使用 DeepSeek API...")
            base_url = os.getenv('DEEPSEEK_BASE_URL', 'https://api.deepseek.com/v1')
            model_name = os.getenv('DEEPSEEK_MODEL', 'deepseek-chat')
            llm = ChatOpenAI(
                model=model_name,
                base_url=base_url,
                api_key=deepseek_api_key,
                temperature=0
            )
            return llm
        except ImportError:
            print("错误: 未安装 langchain-openai，请运行: pip install langchain-openai")
            raise
    
    elif openai_api_key:
        # 使用 OpenAI API
        try:
            from langchain_openai import ChatOpenAI
            print("正在使用 OpenAI API...")
            model_name = os.getenv('OPENAI_MODEL', 'gpt-4')
            llm = ChatOpenAI(
                model=model_name,
                api_key=openai_api_key,
                temperature=0
            )
            return llm
        except ImportError:
            print("错误: 未安装 langchain-openai，请运行: pip install langchain-openai")
            raise
    
    else:
        # 默认使用本地 Ollama
        print("正在使用本地 Ollama...")
        from langchain_community.llms import Ollama
        ollama_model = os.getenv('OLLAMA_MODEL', 'llama3.1')
        ollama_base_url = os.getenv('OLLAMA_BASE_URL', 'http://localhost:11434')
        llm = Ollama(model=ollama_model, base_url=ollama_base_url)
        return llm

def extract_error_info(execution_result):
    """
    从执行结果中提取错误信息
    """
    if not execution_result or '执行成功' in execution_result:
        return None, None
    
    # 提取错误类型
    error_types = ['SyntaxError', 'NameError', 'TypeError', 'ValueError', 
                   'ImportError', 'ModuleNotFoundError', 'AttributeError', 
                   'KeyError', 'IndexError', 'FileNotFoundError', 'CellExecutionError']
    
    error_type = None
    for et in error_types:
        if et in execution_result:
            error_type = et
            break
    
    # 提取错误消息（第一行错误消息）
    error_message = None
    lines = execution_result.split('\n')
    for line in lines:
        if 'Error:' in line or 'Exception:' in line or error_type in line:
            error_message = line.strip()
            break
    
    return error_type, error_message

def main():
    """
    运行基于 LLM 的多代理框架的主函数。
    """
    # 初始化日志记录器
    log_dir = os.getenv('LOG_DIR', './logs')
    logger = ExecutionLogger(log_dir=log_dir)
    
    # 初始化 LLM
    llm = init_llm()

    # 初始化错误模式库（用于定向修复常见错误）
    # 优先读取外部配置（可编辑/可扩展）：ERROR_PATTERNS_PATH，默认 ./error_patterns.json
    error_patterns_path = os.getenv(“ERROR_PATTERNS_PATH”, “./error_patterns.json”)
    error_pattern_library = ErrorPatternLibrary(json_path=error_patterns_path)
    # 记录”错误→成功修复”的事件（用于离线总结/回写错误库）
    error_fix_events_path = os.getenv(“ERROR_FIX_EVENTS_PATH”, “./error_fix_events.jsonl”)

    # 初始化生物学验证器（默认关闭，通过 BIO_EVALUATOR_ENABLED=true 开启）
    bio_evaluator = None
    if os.getenv(“BIO_EVALUATOR_ENABLED”, “false”).lower() == “true”:
        from src.bio_evaluator import BioEvaluator
        pubmed_api_key = os.getenv(“PUBMED_API_KEY”, None)
        bio_evaluator = BioEvaluator(llm, pubmed_api_key=pubmed_api_key)
        print(“生物学验证器已启用（BioEvaluator）”)

    # 初始化全局内存
    global_memory = GlobalMemory()

    # 在接收用户任务时，要求提供数据文件路径
    print("欢迎使用自动化 scRNA-Seq 数据分析框架。")
    user_task = input("请输入您的 scRNA-seq 分析任务：\n")
    data_file_path = normalize_path_slashes(input("请输入您的 scRNA-seq 数据文件路径：\n"))
    
    # 记录任务开始
    logger.log_task_start(user_task, data_file_path)

    # 检查数据文件是否存在
    if not os.path.exists(data_file_path):
        print(f"数据文件 {data_file_path} 不存在。请检查路径。")
        return

    # 读取数据并生成数据结构描述 data_representation（data_struc）
    data_representation = preview_data_file(data_file_path)

    # 初始化规划器（Planner 会根据 user_task 选择语言：默认 python，用户指定 R 则切换为 r）
    planner = Planner(llm, data_representation)

    # 先规划（内部会选择语言并打印）
    print("\n正在规划任务...")
    steps = planner.plan(user_task)

    # 语言/Kernel 决策（全局）
    selected_language = planner.get_selected_language() or "python"
    selected_language = selected_language.lower()
    kernel_name = "ir" if selected_language == "r" else "python3"
    # 允许通过环境变量覆盖 kernel（例如自定义 R kernel 名）
    kernel_name = os.getenv("JUPYTER_KERNEL_NAME", kernel_name)

    # 初始化代码沙箱（按语言选择 kernel）
    notebook_path = normalize_path_slashes(os.getenv('NOTEBOOK_PATH', './examples/notebooks/analysis.ipynb'))
    code_sandbox = CodeSandbox(notebook_path=notebook_path, kernel_name=kernel_name)

    # 初始化执行器和评估器（按语言选择工具/代码生成）
    executor = Executor(llm, data_file_path, global_memory, language=selected_language)
    evaluator = Evaluator(llm)
    # 初始化报告生成器
    report_generator = ReportGenerator(llm)
    
    # # 初始化内存
    # memory = ConversationBufferMemory()
    # 初始化code文件保存路径
    # save_path = '/home/share/huadjyin/home/liushiqiang/CellAgent/examples/cases1.1/code'

    # 输出计划
    print("\n生成的计划：")

    for idx, step in enumerate(steps, 1):
        print(f"步骤 {idx}：{step['description']}")
    
    # 记录规划结果
    logger.log_planning(steps)
    
    # 执行并评估每个步骤
    # 跟踪中间结果文件路径
    previous_intermediate_file = None
    
    for i, step in enumerate(steps, 1):
        print(f"\n---\n正在执行步骤 {i}：{step['description']}\n")
        logger.log_step_start(i, step['description'])
        # ========== 正常步骤的执行流程 ==========
        # 初始化本地内存
        local_memory = []
        
        # 生成当前步骤的中间结果文件路径（R 使用 .rds，Python 使用 .h5ad）
        base_path = os.path.splitext(data_file_path)[0]
        intermediate_ext = ".rds" if selected_language == "r" else ".h5ad"
        current_intermediate_file = f"{base_path}_step{i}{intermediate_ext}"

        # 自我迭代优化
        success = False
        attempt = 0
        max_attempts = 5  # 根据不同步骤设置不同的最大尝试次数
        if "批次效应校正" in step['description']:
            max_attempts = 4  # 批次效应校正默认尝试四次

        while not success and attempt < max_attempts:
            attempt += 1
            print(f"尝试第 {attempt} 次...")
            logger.log_attempt_start(attempt, max_attempts)

            # 检查是否有优化后的代码可以使用
            optimized_code_available = False
            if local_memory:
                last_item = local_memory[-1]
                if last_item.get('optimized', False):
                    optimized_code_available = True
                    code = last_item['code']
                    analysis = last_item.get('analysis', '')
                    print("使用优化后的代码...")

            if not optimized_code_available:
                # 工具选择器选择工具
                tools = executor.tool_selector.select_tools(step['description'], user_task)
                logger.log_tool_selection(tools)

                # 代码生成器生成代码（传递前一步的中间结果文件路径）
                code, analysis = executor.code_programmer.generate_code(
                    step_description=step['description'],
                    user_requirements=user_task,
                    data_description=data_representation,
                    global_memory=global_memory,
                    tools_docs=tools,
                    local_memory=local_memory,
                    previous_intermediate_file=previous_intermediate_file,
                    current_intermediate_file=current_intermediate_file
                )

                # 将代码添加到本地内存
                local_memory.append({
                    'attempt': attempt,
                    'code': code,
                    'analysis': analysis
                })

                # 将代码添加到全局内存
                global_memory.add_code(code)
                
                # 记录代码生成
                logger.log_code_generation(code, is_optimized=False)
            else:
                # 记录使用优化后的代码
                logger.log_code_generation(code, is_optimized=True)

            # 清除之前的单元格，确保每次尝试只执行当前代码
            code_sandbox.clear_cells()
            # 将代码添加到代码沙箱（Jupyter Notebook）
            code_sandbox.add_code_cell(code)

            # 执行代码沙箱，捕获执行结果或异常（根据 Planner 选择的语言使用对应 kernel）
            execution_result = code_sandbox.execute_notebook(kernel_name=kernel_name)

            # 评估器评估执行结果
            evaluation = evaluator.evaluate(
                code=code,
                execution_result=execution_result,
                step_description=step['description'],
                user_requirements=user_task,
                data_description=data_representation
            )

            # 保存执行结果和评估结果到本地内存（用于错误追踪）
            is_success = evaluator.is_result_satisfactory(evaluation, execution_result)
            if local_memory:
                local_memory[-1]['execution_result'] = execution_result
                local_memory[-1]['evaluation'] = evaluation
                local_memory[-1]['error_detected'] = not is_success
            
            # 记录执行结果和评估结果
            logger.log_execution_result(execution_result, success=is_success)
            logger.log_evaluation(evaluation)
            
            # 提取并记录错误信息
            if not is_success:
                error_type, error_message = extract_error_info(execution_result)
                if error_type:
                    logger.log_error_summary(i, attempt, error_type, error_message or execution_result[:200])
            
            # ── 生物学验证（仅 TI 步骤 + 开关开启 + 执行成功）────────────
            is_bio_valid = True
            bio_feedback = “”
            if is_success and bio_evaluator and bio_evaluator.is_ti_step(step['description']):
                print(f”步骤 {i} 是轨迹推断步骤，正在进行生物学验证...”)
                bio_result = bio_evaluator.validate(
                    step_description=step['description'],
                    execution_result=execution_result,
                    user_requirements=user_task,
                    code=code,
                )
                if bio_result.passed:
                    print(f”生物学验证通过（置信度 {bio_result.confidence:.1f}）”)
                    if bio_result.references:
                        print(f”参考文献：{', '.join(r['pmid'] for r in bio_result.references[:3])}”)
                else:
                    is_bio_valid = False
                    bio_feedback = bio_result.feedback
                    print(f”生物学验证未通过，将重新优化代码。\n验证反馈：\n{bio_feedback}”)

            final_success = is_success and is_bio_valid

            # 判断结果是否满意
            if final_success:
                print(“步骤执行成功。”)
                success = True

                # 记录”错误→修复成功”的事件：本步骤若之前失败过且命中错误库，则写入 JSONL
                try:
                    last_failed = None
                    for item in reversed(local_memory):
                        if item.get("error_detected") and item.get("execution_result") and item.get("code"):
                            last_failed = item
                            break
                    if last_failed and error_pattern_library:
                        m = error_pattern_library.match(last_failed.get("execution_result", ""))
                        if m:
                            error_pattern_library.record_fix_event(
                                output_jsonl_path=error_fix_events_path,
                                match=m,
                                step_description=step.get("description", ""),
                                tools=tools if isinstance(tools, list) else [],
                                execution_result_excerpt=last_failed.get("execution_result", ""),
                                failed_code=last_failed.get("code", ""),
                                fixed_code=code,
                                attempt_failed=last_failed.get("attempt"),
                                attempt_fixed=attempt,
                            )
                except Exception:
                    pass
                
                # 生成步骤报告
                try:
                    step_info = {
                        'step_number': i,
                        'description': step['description'],
                        'code': code,
                        'execution_result': execution_result,
                        'data_description': data_representation,
                        'success': True
                    }
                    step_report = report_generator.generate_step_report(step_info)
                    print(f"步骤 {i} 的报告已生成。")
                except Exception as e:
                    print(f"生成步骤 {i} 报告时出错: {e}")
                
                # 更新前一步的中间结果文件路径，供下一步使用
                # 检查中间结果文件是否存在（代码应该已经保存了）
                if os.path.exists(current_intermediate_file):
                    previous_intermediate_file = current_intermediate_file
                    print(f"中间结果已保存到: {current_intermediate_file}")
                else:
                    # 如果代码没有自动保存，尝试从 notebook 中提取并保存
                    print(f"警告: 中间结果文件 {current_intermediate_file} 不存在，尝试从 notebook 提取...")
                    # 这里可以添加从 notebook 提取 adata 的逻辑（较复杂，暂时跳过）
                    # 如果代码生成正确，应该已经保存了中间结果
            else:
                print(“步骤执行未通过评估，需要优化。”)
                # 如果未达到最大尝试次数，提示代码生成器优化
                if attempt < max_attempts:
                    # 记录优化过程
                    previous_errors = [item.get('execution_result') for item in local_memory if item.get('error_detected')]
                    logger.log_optimization(attempt + 1, previous_errors)

                    # 若生物学验证失败，将验证反馈合并到 evaluation_feedback
                    if not is_bio_valid and bio_feedback:
                        evaluation_feedback_for_optimization = (
                            f”【生物学验证不通过】\n{bio_feedback}\n\n”
                            f”---\n（代码执行层面评估）\n{evaluation}”
                        )
                    else:
                        evaluation_feedback_for_optimization = evaluation

                    # 接收优化后的代码，传递尝试次数和中间结果文件路径
                    optimized_code, optimized_analysis = executor.code_programmer.optimize_code(
                        evaluation_feedback=evaluation_feedback_for_optimization,
                        local_memory=local_memory,
                        execution_result=execution_result,  # 传递完整的执行结果（包含错误信息）
                        attempt_number=attempt + 1,  # 传递下一次尝试的编号
                        current_intermediate_file=current_intermediate_file,  # 传递中间结果文件路径
                        error_pattern_library=error_pattern_library,  # 传递错误模式库（定向修复）
                    )
                    # 将优化后的代码保存到本地内存，供下一次循环使用
                    local_memory.append({
                        'attempt': attempt + 1,
                        'code': optimized_code,
                        'analysis': optimized_analysis,
                        'optimized': True  # 标记这是优化后的代码
                    })
                    print(f"已生成优化后的代码，将在下一次尝试中使用。")
                else:
                    print("已达到最大尝试次数，跳过此步骤。")
            
            # 记录本地内存状态
            logger.log_local_memory(local_memory)
            print(local_memory)

        # 在步骤完成后，如果步骤失败，也生成报告
        if not success:
            try:
                # 获取最后一次尝试的代码和执行结果
                last_attempt = local_memory[-1] if local_memory else {}
                step_info = {
                    'step_number': i,
                    'description': step['description'],
                    'code': last_attempt.get('code', ''),
                    'execution_result': last_attempt.get('execution_result', ''),
                    'data_description': data_representation,
                    'success': False
                }
                step_report = report_generator.generate_step_report(step_info)
                print(f"步骤 {i} 的报告已生成（失败步骤）。")
            except Exception as e:
                print(f"生成步骤 {i} 报告时出错: {e}")
        
        # 在步骤完成后，重置本地内存
        logger.log_step_complete(i, success=success)
        local_memory = []

    # 最终结果生成
    print("\n所有步骤已完成，正在生成最终结果...")
    final_result = planner.generate_final_result()
    print(f"最终结果已保存至 {notebook_path}")
    print("您可以打开该 Notebook 查看完整的分析流程和结果。")
    
    # 生成 Markdown 格式的分析报告
    try:
        # 确定报告保存路径
        report_dir = os.path.dirname(notebook_path) or './reports'
        report_filename = f"analysis_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
        report_path = os.path.join(report_dir, report_filename)
        
        print("\n正在生成分析报告...")
        report_content = report_generator.generate_markdown_report(
            user_task=user_task,
            data_file_path=data_file_path,
            data_description=data_representation,
            output_path=report_path
        )
        print(f"分析报告已保存至: {report_path}")
    except Exception as e:
        print(f"生成分析报告时出错: {e}")
    
    # 记录最终结果
    logger.log_final_result(notebook_path)
    print(f"\n执行日志已保存至: {logger.get_log_file()}")
            

if __name__ == '__main__':
    main()
