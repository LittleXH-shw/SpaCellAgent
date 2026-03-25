# src/utils/logger_utils.py

import logging
import os
from datetime import datetime
from pathlib import Path

class ExecutionLogger:
    """
    执行日志记录器，用于记录代码迭代过程中的所有关键信息
    """
    def __init__(self, log_dir='./logs', log_level=logging.INFO):
        """
        初始化日志记录器
        
        参数:
            log_dir: 日志文件保存目录
            log_level: 日志级别
        """
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        
        # 创建带时间戳的日志文件名
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        log_file = self.log_dir / f'execution_{timestamp}.log'
        
        # 配置日志格式
        log_format = logging.Formatter(
            '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        
        # 创建 logger
        self.logger = logging.getLogger('CellAgent')
        self.logger.setLevel(log_level)
        
        # 避免重复添加 handler
        if not self.logger.handlers:
            # 文件 handler
            file_handler = logging.FileHandler(log_file, encoding='utf-8')
            file_handler.setLevel(log_level)
            file_handler.setFormatter(log_format)
            self.logger.addHandler(file_handler)
            
            # 控制台 handler
            console_handler = logging.StreamHandler()
            console_handler.setLevel(log_level)
            console_handler.setFormatter(log_format)
            self.logger.addHandler(console_handler)
        
        self.log_file = log_file
        self.logger.info(f"日志记录器已初始化，日志文件: {log_file}")
    
    def log_task_start(self, user_task, data_file_path):
        """记录任务开始"""
        self.logger.info("=" * 80)
        self.logger.info("任务开始")
        self.logger.info(f"用户任务: {user_task}")
        self.logger.info(f"数据文件路径: {data_file_path}")
        self.logger.info("=" * 80)
    
    def log_planning(self, steps):
        """记录规划结果"""
        self.logger.info("\n" + "=" * 80)
        self.logger.info("任务规划完成")
        for idx, step in enumerate(steps, 1):
            self.logger.info(f"步骤 {idx}: {step['description']}")
        self.logger.info("=" * 80 + "\n")
    
    def log_step_start(self, step_num, step_description):
        """记录步骤开始"""
        self.logger.info("\n" + "-" * 80)
        self.logger.info(f"开始执行步骤 {step_num}: {step_description}")
        self.logger.info("-" * 80)
    
    def log_attempt_start(self, attempt, max_attempts):
        """记录尝试开始"""
        self.logger.info(f"\n>>> 尝试第 {attempt}/{max_attempts} 次")
    
    def log_code_generation(self, code, is_optimized=False):
        """记录代码生成"""
        if is_optimized:
            self.logger.info("生成优化后的代码:")
        else:
            self.logger.info("生成的代码:")
        self.logger.info("-" * 40)
        self.logger.info(code)
        self.logger.info("-" * 40)
    
    def log_tool_selection(self, tools):
        """记录工具选择"""
        self.logger.info(f"选择的工具: {tools}")
    
    def log_execution_result(self, execution_result, success=False):
        """记录执行结果"""
        if success:
            self.logger.info("✓ 代码执行成功")
        else:
            self.logger.error("✗ 代码执行失败")
            self.logger.error("执行结果:")
            self.logger.error("-" * 40)
            self.logger.error(execution_result)
            self.logger.error("-" * 40)
    
    def log_evaluation(self, evaluation):
        """记录评估结果"""
        self.logger.info("评估结果:")
        self.logger.info("-" * 40)
        self.logger.info(evaluation)
        self.logger.info("-" * 40)
    
    def log_optimization(self, attempt_number, previous_errors=None):
        """记录优化过程"""
        self.logger.info(f"开始优化代码 (第 {attempt_number} 次尝试)")
        if previous_errors:
            self.logger.warning(f"之前的错误历史: {previous_errors}")
    
    def log_step_complete(self, step_num, success=True):
        """记录步骤完成"""
        if success:
            self.logger.info(f"✓ 步骤 {step_num} 执行成功")
        else:
            self.logger.warning(f"✗ 步骤 {step_num} 执行失败（已达到最大尝试次数）")
        self.logger.info("-" * 80 + "\n")
    
    def log_local_memory(self, local_memory):
        """记录本地内存状态"""
        self.logger.debug("本地内存状态:")
        for item in local_memory:
            self.logger.debug(f"  尝试 {item.get('attempt', '?')}: "
                           f"优化={item.get('optimized', False)}, "
                           f"错误={item.get('error_detected', False)}")
    
    def log_error_summary(self, step_num, attempt, error_type, error_message):
        """记录错误摘要"""
        self.logger.warning(f"步骤 {step_num} - 尝试 {attempt} 错误摘要:")
        self.logger.warning(f"  错误类型: {error_type}")
        self.logger.warning(f"  错误消息: {error_message[:200]}...")  # 只记录前200字符
    
    def log_final_result(self, notebook_path):
        """记录最终结果"""
        self.logger.info("\n" + "=" * 80)
        self.logger.info("所有步骤已完成")
        self.logger.info(f"最终结果已保存至: {notebook_path}")
        self.logger.info("=" * 80)
    
    def get_log_file(self):
        """获取日志文件路径"""
        return str(self.log_file)


