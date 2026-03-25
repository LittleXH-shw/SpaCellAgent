# api.py  ── SpaCellAgent FastAPI 后端
# 启动方式：uvicorn api:app --host 0.0.0.0 --port 8000 --reload

from __future__ import annotations

import asyncio
import io
import json
import os
import queue
import sys
import threading
import time
import traceback
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, UploadFile, File, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse, JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# ══════════════════════════════════════════════════════════════════════════════
# Thread-local stdout 捕获
# 在分析线程内的所有 print() 都被路由到该线程的 AnalysisRunner 事件队列
# ══════════════════════════════════════════════════════════════════════════════
_tls = threading.local()
_orig_stdout = sys.stdout


class _CapturingStdout(io.TextIOBase):
    """把分析线程内的 print() 路由到对应 AnalysisRunner 的事件队列；其余线程写入原始 stdout。"""

    def write(self, text: str) -> int:
        _orig_stdout.write(text)
        _orig_stdout.flush()
        runner: Optional["AnalysisRunner"] = getattr(_tls, "runner", None)
        if runner is not None:
            stripped = text.strip()
            if stripped:
                runner.log(stripped)
        return len(text)

    def flush(self):
        _orig_stdout.flush()

    def __getattr__(self, name):
        return getattr(_orig_stdout, name)


sys.stdout = _CapturingStdout()


# ══════════════════════════════════════════════════════════════════════════════
# 目录初始化
# ══════════════════════════════════════════════════════════════════════════════
UPLOAD_DIR = Path("./uploads")
REPORTS_DIR = Path("./reports")
LOGS_DIR = Path("./logs")
for _d in (UPLOAD_DIR, REPORTS_DIR, LOGS_DIR):
    _d.mkdir(parents=True, exist_ok=True)

CONFIG_FILE = Path("./web_config.json")
HISTORY_FILE = Path("./task_history.json")

# ══════════════════════════════════════════════════════════════════════════════
# Pydantic 模型
# ══════════════════════════════════════════════════════════════════════════════

class LLMConfig(BaseModel):
    provider: str = "deepseek"   # deepseek | openai | ollama
    api_key: str = ""
    base_url: str = ""
    model: str = ""
    max_attempts: int = 5
    kernel: str = "python3"
    notebook_path: str = "./examples/notebooks/analysis.ipynb"
    bio_evaluator_enabled: bool = False    # 生物学验证开关（默认关闭）
    pubmed_api_key: str = ""               # NCBI API Key（可选，提升速率限制）


class StartAnalysisRequest(BaseModel):
    task: str
    file_path: str
    config: LLMConfig


class StopRequest(BaseModel):
    task_id: str


# ══════════════════════════════════════════════════════════════════════════════
# 辅助函数
# ══════════════════════════════════════════════════════════════════════════════

def extract_error_info(execution_result: str):
    if not execution_result or "执行成功" in execution_result:
        return None, None
    error_types = [
        "SyntaxError", "NameError", "TypeError", "ValueError",
        "ImportError", "ModuleNotFoundError", "AttributeError",
        "KeyError", "IndexError", "FileNotFoundError", "CellExecutionError",
    ]
    error_type = next((et for et in error_types if et in execution_result), None)
    error_message = None
    for line in execution_result.split("\n"):
        if "Error:" in line or "Exception:" in line or (error_type and error_type in line):
            error_message = line.strip()
            break
    return error_type, error_message


def _queue_get(q: queue.Queue, timeout: float):
    try:
        return q.get(timeout=timeout)
    except queue.Empty:
        return None


def _load_history() -> List[Dict]:
    if HISTORY_FILE.exists():
        try:
            return json.loads(HISTORY_FILE.read_text("utf-8"))
        except Exception:
            pass
    return []


def _save_history(records: List[Dict]):
    try:
        HISTORY_FILE.write_text(json.dumps(records, ensure_ascii=False, indent=2), "utf-8")
    except Exception:
        pass


def _load_config() -> Dict:
    if CONFIG_FILE.exists():
        try:
            return json.loads(CONFIG_FILE.read_text("utf-8"))
        except Exception:
            pass
    return {}


def _save_config(cfg: Dict):
    try:
        CONFIG_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), "utf-8")
    except Exception:
        pass


# ══════════════════════════════════════════════════════════════════════════════
# AnalysisRunner
# ══════════════════════════════════════════════════════════════════════════════

class AnalysisRunner:
    """
    在独立线程中运行完整分析流程，通过 event_queue 向 SSE 端点推送事件。

    事件类型:
        log              – 日志消息 (time, level, msg)
        data_preview     – 数据结构预览
        planning         – 规划完成 (steps, language, total)
        step_start       – 步骤开始 (step_id, description, current, total)
        step_code        – 代码已生成 (step_id, attempt, code, language, tools)
        step_success     – 步骤成功 (step_id, attempt, execution_result, evaluation)
        step_retry       – 步骤本次失败正在重试 (step_id, attempt, error, evaluation)
        step_failed      – 步骤全部尝试失败 (step_id, attempts)
        bio_validation_start   – 开始生物学验证 (step_id)
        bio_validation_result  – 生物学验证完成 (step_id, passed, feedback, references, search_query, confidence)
        report_ready     – 报告已生成 (report_content)
        complete         – 全部完成
        error            – 致命错误 (message, traceback)
        stopped          – 被用户中止
    """

    def __init__(self, task_id: str, task_desc: str, file_path: str, config: LLMConfig):
        self.task_id = task_id
        self.task_desc = task_desc
        self.file_path = file_path
        self.config = config

        self.event_queue: queue.Queue = queue.Queue()
        self.status: str = "pending"
        self.steps: List[Dict] = []
        self.current_step: int = 0
        self.total_steps: int = 0
        self.report_content: Optional[str] = None
        self.report_path: Optional[Path] = None
        self.language: str = "python"

        self.created_at: str = datetime.now().isoformat()
        self.started_at: Optional[str] = None
        self.completed_at: Optional[str] = None

        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

    # ── 内部工具 ──────────────────────────────────────────────────

    def emit(self, event_type: str, data: Any):
        self.event_queue.put({"type": event_type, "data": data, "ts": datetime.now().isoformat()})

    def log(self, msg: str, level: str = "info"):
        self.emit("log", {"time": datetime.now().strftime("%H:%M:%S"), "level": level, "msg": msg})

    # ── 生命周期 ──────────────────────────────────────────────────

    def start(self):
        self.status = "running"
        self.started_at = datetime.now().isoformat()
        self._thread = threading.Thread(target=self._run, daemon=True, name=f"runner-{self.task_id}")
        self._thread.start()

    def stop(self):
        self._stop_event.set()

    def to_dict(self) -> Dict:
        return {
            "task_id": self.task_id,
            "task": self.task_desc,
            "file_path": self.file_path,
            "status": self.status,
            "language": self.language,
            "current_step": self.current_step,
            "total_steps": self.total_steps,
            "steps": self.steps,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "report_path": str(self.report_path) if self.report_path else None,
        }

    # ── 线程入口 ──────────────────────────────────────────────────

    def _run(self):
        _tls.runner = self
        try:
            self._run_analysis()
            self.status = "complete"
            self.completed_at = datetime.now().isoformat()
            self.emit("complete", {
                "report_content": self.report_content or "",
                "report_path": str(self.report_path) if self.report_path else None,
            })
        except Exception as exc:
            self.status = "error"
            self.completed_at = datetime.now().isoformat()
            self.emit("error", {"message": str(exc), "traceback": traceback.format_exc()})
        finally:
            _tls.runner = None
            _append_history(self)

    # ── 分析主流程（改编自 main.py）────────────────────────────────

    def _run_analysis(self):
        # 延迟导入，避免循环依赖；运行目录必须是项目根目录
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

        cfg = self.config

        # ── LLM ──────────────────────────────────────────────
        self.log("正在初始化 LLM…", "sys")
        llm = self._init_llm()

        # ── 错误模式库 ────────────────────────────────────────
        error_patterns_path = os.getenv("ERROR_PATTERNS_PATH", "./error_patterns.json")
        error_pattern_library = ErrorPatternLibrary(json_path=error_patterns_path)
        error_fix_events_path = os.getenv("ERROR_FIX_EVENTS_PATH", "./error_fix_events.jsonl")

        # ── 生物学验证器 ──────────────────────────────────────
        bio_evaluator = None
        if cfg.bio_evaluator_enabled:
            from src.bio_evaluator import BioEvaluator
            bio_evaluator = BioEvaluator(llm, pubmed_api_key=cfg.pubmed_api_key or None)
            self.log("生物学验证器已启用（BioEvaluator）", "info")

        global_memory = GlobalMemory()

        # ── 数据预览 ──────────────────────────────────────────
        if not os.path.exists(self.file_path):
            raise FileNotFoundError(f"数据文件不存在: {self.file_path}")

        self.log("正在读取数据文件结构…", "info")
        data_representation = preview_data_file(self.file_path)
        self.emit("data_preview", {"preview": data_representation})

        # ── 规划 ──────────────────────────────────────────────
        self.log("正在规划分析步骤…", "info")
        planner = Planner(llm, data_representation)
        steps = planner.plan(self.task_desc)

        if not steps:
            raise ValueError("规划器未能生成有效步骤，请检查 LLM 配置或任务描述")

        selected_language = planner.get_selected_language() or "python"
        self.language = selected_language
        kernel_name = "ir" if selected_language == "r" else "python3"
        kernel_name = os.getenv("JUPYTER_KERNEL_NAME", kernel_name)

        # 应用用户配置的 kernel
        if cfg.kernel and cfg.kernel != "auto":
            kernel_name = cfg.kernel

        self.steps = [{"id": s["id"], "description": s["description"]} for s in steps]
        self.total_steps = len(steps)
        self.emit("planning", {
            "steps": self.steps,
            "language": selected_language,
            "total": len(steps),
        })

        # ── CodeSandbox & Agents ──────────────────────────────
        notebook_path = normalize_path_slashes(
            cfg.notebook_path or os.getenv("NOTEBOOK_PATH", "./examples/notebooks/analysis.ipynb")
        )
        # 确保 notebook 目录存在
        nb_dir = os.path.dirname(notebook_path) or "."
        os.makedirs(nb_dir, exist_ok=True)

        code_sandbox = CodeSandbox(notebook_path=notebook_path, kernel_name=kernel_name)
        executor = Executor(llm, self.file_path, global_memory, language=selected_language)
        evaluator = Evaluator(llm)
        report_generator = ReportGenerator(llm)

        log_dir = os.getenv("LOG_DIR", "./logs")
        logger = ExecutionLogger(log_dir=log_dir)
        logger.log_task_start(self.task_desc, self.file_path)
        logger.log_planning(steps)

        # ── 执行步骤 ──────────────────────────────────────────
        previous_intermediate_file = None

        for i, step in enumerate(steps, 1):
            if self._stop_event.is_set():
                self.emit("stopped", {"step_id": i})
                return

            self.current_step = i
            desc = step["description"]
            self.emit("step_start", {"step_id": i, "description": desc, "current": i, "total": len(steps)})
            logger.log_step_start(i, desc)

            local_memory: List[Dict] = []
            base_path = os.path.splitext(self.file_path)[0]
            intermediate_ext = ".rds" if selected_language == "r" else ".h5ad"
            current_intermediate_file = f"{base_path}_step{i}{intermediate_ext}"

            max_attempts = cfg.max_attempts
            if "批次效应校正" in desc:
                max_attempts = min(max_attempts, 4)

            success = False
            attempt = 0
            tools: List[Dict] = []
            code = ""

            while not success and attempt < max_attempts:
                if self._stop_event.is_set():
                    self.emit("stopped", {"step_id": i})
                    return

                attempt += 1
                logger.log_attempt_start(attempt, max_attempts)

                # 检查是否有优化后的代码
                optimized_code_available = (
                    bool(local_memory) and local_memory[-1].get("optimized", False)
                )
                if optimized_code_available:
                    code = local_memory[-1]["code"]
                    logger.log_code_generation(code, is_optimized=True)
                else:
                    tools = executor.tool_selector.select_tools(desc, self.task_desc)
                    logger.log_tool_selection(tools)
                    code, analysis = executor.code_programmer.generate_code(
                        step_description=desc,
                        user_requirements=self.task_desc,
                        data_description=data_representation,
                        global_memory=global_memory,
                        tools_docs=tools,
                        local_memory=local_memory,
                        previous_intermediate_file=previous_intermediate_file,
                        current_intermediate_file=current_intermediate_file,
                    )
                    local_memory.append({"attempt": attempt, "code": code, "analysis": analysis})
                    global_memory.add_code(code)
                    logger.log_code_generation(code, is_optimized=False)

                self.emit("step_code", {
                    "step_id": i,
                    "attempt": attempt,
                    "code": code,
                    "language": selected_language,
                    "tools": [t["name"] for t in tools] if isinstance(tools, list) else [],
                })

                # 执行
                code_sandbox.clear_cells()
                code_sandbox.add_code_cell(code)
                execution_result = code_sandbox.execute_notebook(kernel_name=kernel_name)

                # 评估
                evaluation = evaluator.evaluate(
                    code=code,
                    execution_result=execution_result,
                    step_description=desc,
                    user_requirements=self.task_desc,
                    data_description=data_representation,
                )
                is_success = evaluator.is_result_satisfactory(evaluation, execution_result)

                if local_memory:
                    local_memory[-1].update({
                        "execution_result": execution_result,
                        "evaluation": evaluation,
                        "error_detected": not is_success,
                    })

                logger.log_execution_result(execution_result, success=is_success)
                logger.log_evaluation(evaluation)

                # ── 生物学验证（仅 TI 步骤 + 开关开启 + 执行成功）────────────
                is_bio_valid = True
                bio_feedback = ""
                if is_success and bio_evaluator and bio_evaluator.is_ti_step(desc):
                    self.log(f"步骤 {i} 是轨迹推断步骤，开始生物学验证...", "info")
                    self.emit("bio_validation_start", {"step_id": i})

                    bio_result = bio_evaluator.validate(desc, execution_result, self.task_desc, code)

                    self.emit("bio_validation_result", {
                        "step_id": i,
                        "passed": bio_result.passed,
                        "feedback": bio_result.feedback,
                        "references": bio_result.references,
                        "search_query": bio_result.search_query,
                        "confidence": bio_result.confidence,
                    })

                    if not bio_result.passed:
                        is_bio_valid = False
                        bio_feedback = bio_result.feedback
                        # 将此次尝试标记为失败（bio 验证失败视同执行失败，用于 fix-event 记录）
                        if local_memory:
                            local_memory[-1]["error_detected"] = True
                        self.log(f"步骤 {i} 生物学验证未通过，将触发重试", "warn")
                    else:
                        self.log(f"步骤 {i} 生物学验证通过", "success")

                final_success = is_success and is_bio_valid

                if final_success:
                    success = True
                    self.emit("step_success", {
                        "step_id": i,
                        "attempt": attempt,
                        "execution_result": execution_result[:800],
                        "evaluation": evaluation,
                    })
                    logger.log_step_complete(i, success=True)

                    # 记录"错误→修复成功"事件
                    try:
                        last_failed = next(
                            (item for item in reversed(local_memory)
                             if item.get("error_detected") and item.get("execution_result") and item.get("code")),
                            None,
                        )
                        if last_failed:
                            m = error_pattern_library.match(last_failed.get("execution_result", ""))
                            if m:
                                error_pattern_library.record_fix_event(
                                    output_jsonl_path=error_fix_events_path,
                                    match=m,
                                    step_description=desc,
                                    tools=tools if isinstance(tools, list) else [],
                                    execution_result_excerpt=last_failed.get("execution_result", ""),
                                    failed_code=last_failed.get("code", ""),
                                    fixed_code=code,
                                    attempt_failed=last_failed.get("attempt"),
                                    attempt_fixed=attempt,
                                )
                    except Exception:
                        pass

                    if os.path.exists(current_intermediate_file):
                        previous_intermediate_file = current_intermediate_file
                else:
                    error_type, error_message = extract_error_info(execution_result)
                    if error_type:
                        logger.log_error_summary(i, attempt, error_type, error_message or "")

                    # 若生物学验证失败，将验证反馈合并到 evaluation 中传给 optimize_code
                    effective_evaluation = evaluation
                    if not is_bio_valid and bio_feedback:
                        effective_evaluation = (
                            f"【生物学验证不通过】\n{bio_feedback}\n\n"
                            f"---\n（代码执行层面评估）\n{evaluation}"
                        )

                    self.emit("step_retry", {
                        "step_id": i,
                        "attempt": attempt,
                        "error": execution_result[:600],
                        "evaluation": effective_evaluation,
                        "bio_validation_failed": not is_bio_valid,
                    })

                    if attempt < max_attempts:
                        optimized_code, optimized_analysis = executor.code_programmer.optimize_code(
                            evaluation_feedback=effective_evaluation,
                            local_memory=local_memory,
                            execution_result=execution_result,
                            attempt_number=attempt + 1,
                            current_intermediate_file=current_intermediate_file,
                            error_pattern_library=error_pattern_library,
                        )
                        local_memory.append({
                            "attempt": attempt + 1,
                            "code": optimized_code,
                            "analysis": optimized_analysis,
                            "optimized": True,
                        })

                logger.log_local_memory(local_memory)

            if not success:
                self.emit("step_failed", {"step_id": i, "attempts": attempt})
                logger.log_step_complete(i, success=False)

        # ── 生成报告 ──────────────────────────────────────────
        report_filename = f"report_{self.task_id}.md"
        self.report_path = REPORTS_DIR / report_filename

        try:
            self.report_content = report_generator.generate_markdown_report(
                user_task=self.task_desc,
                data_file_path=self.file_path,
                data_description=data_representation,
                output_path=str(self.report_path),
            )
            self.log(f"报告已生成：{self.report_path}", "success")
        except Exception as exc:
            self.log(f"生成报告时出错: {exc}", "warn")
            self.report_content = f"# 分析报告\n\n报告生成遇到问题: {exc}"

        self.emit("report_ready", {
            "report_content": self.report_content or "",
            "report_path": str(self.report_path),
        })
        logger.log_final_result(str(self.report_path))

    # ── LLM 初始化 ────────────────────────────────────────────

    def _init_llm(self):
        cfg = self.config
        provider = cfg.provider or "deepseek"

        if provider == "deepseek":
            from langchain_openai import ChatOpenAI
            api_key = cfg.api_key or os.getenv("DEEPSEEK_API_KEY", "")
            if not api_key:
                raise ValueError("未设置 DeepSeek API Key，请在【模型配置】页面填写")
            return ChatOpenAI(
                model=cfg.model or "deepseek-chat",
                base_url=cfg.base_url or "https://api.deepseek.com/v1",
                api_key=api_key,
                temperature=0,
            )

        elif provider == "openai":
            from langchain_openai import ChatOpenAI
            api_key = cfg.api_key or os.getenv("OPENAI_API_KEY", "")
            if not api_key:
                raise ValueError("未设置 OpenAI API Key，请在【模型配置】页面填写")
            return ChatOpenAI(
                model=cfg.model or "gpt-4",
                api_key=api_key,
                temperature=0,
            )

        else:  # ollama
            from langchain_community.llms import Ollama
            return Ollama(
                model=cfg.model or os.getenv("OLLAMA_MODEL", "llama3.1"),
                base_url=cfg.base_url or os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
            )


# ══════════════════════════════════════════════════════════════════════════════
# 任务存储
# ══════════════════════════════════════════════════════════════════════════════

_tasks: Dict[str, AnalysisRunner] = {}


def _append_history(runner: AnalysisRunner):
    records = _load_history()
    # 去重（同 task_id 覆盖）
    records = [r for r in records if r.get("task_id") != runner.task_id]
    records.insert(0, runner.to_dict())
    _save_history(records[:50])  # 最多保留 50 条


# ══════════════════════════════════════════════════════════════════════════════
# FastAPI App
# ══════════════════════════════════════════════════════════════════════════════

app = FastAPI(title="SpaCellAgent API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── 文件上传 ──────────────────────────────────────────────────────────────────

@app.post("/api/upload")
async def upload_file(file: UploadFile = File(...)):
    """上传 h5ad / rds 数据文件，返回服务端保存路径及数据结构预览。"""
    ext = Path(file.filename).suffix.lower()
    if ext not in (".h5ad", ".rds"):
        raise HTTPException(400, f"不支持的文件格式：{ext}，仅支持 .h5ad 和 .rds")

    file_id = str(uuid.uuid4())[:8]
    save_name = f"{file_id}_{file.filename}"
    save_path = UPLOAD_DIR / save_name

    content = await file.read()
    save_path.write_bytes(content)

    # 数据预览（仅 h5ad）
    preview = None
    if ext == ".h5ad":
        try:
            from src.data_preview import preview_data_file
            import io as _io, sys as _sys
            # 静默捕获预览 print
            buf = _io.StringIO()
            _sys.stdout = buf
            preview = preview_data_file(str(save_path))
            _sys.stdout = _CapturingStdout()
        except Exception as exc:
            preview = json.dumps({"error": str(exc), "file": save_name})
    else:
        preview = json.dumps({"format": ext.lstrip("."), "file": save_name,
                              "note": "rds 格式暂不支持预览，分析时直接使用"})

    return {
        "file_id": file_id,
        "file_path": str(save_path),
        "filename": file.filename,
        "size": len(content),
        "preview": preview,
    }


# ── 分析任务 ──────────────────────────────────────────────────────────────────

@app.post("/api/tasks")
async def start_analysis(req: StartAnalysisRequest):
    """创建并启动新的分析任务，立即返回 task_id。"""
    if not req.task.strip():
        raise HTTPException(400, "task 不能为空")
    if not os.path.exists(req.file_path):
        raise HTTPException(400, f"数据文件不存在：{req.file_path}")

    task_id = str(uuid.uuid4())
    runner = AnalysisRunner(task_id, req.task.strip(), req.file_path, req.config)
    _tasks[task_id] = runner
    runner.start()

    return {"task_id": task_id, "status": "running"}


@app.get("/api/tasks/{task_id}/events")
async def task_events(task_id: str):
    """Server-Sent Events 流：实时推送分析进度、日志、代码等事件。"""
    runner = _tasks.get(task_id)
    if not runner:
        raise HTTPException(404, "任务不存在")

    async def generate():
        loop = asyncio.get_event_loop()
        while True:
            event = await loop.run_in_executor(None, _queue_get, runner.event_queue, 2.0)
            if event is None:
                # 心跳
                yield ": ping\n\n"
                if runner.status in ("complete", "error", "stopped"):
                    break
                continue

            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

            if event["type"] in ("complete", "error", "stopped"):
                break

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@app.get("/api/tasks/{task_id}/status")
async def task_status(task_id: str):
    """返回任务当前状态快照。"""
    runner = _tasks.get(task_id)
    if not runner:
        # 尝试从历史记录中找
        for rec in _load_history():
            if rec.get("task_id") == task_id:
                return rec
        raise HTTPException(404, "任务不存在")
    return runner.to_dict()


@app.delete("/api/tasks/{task_id}")
async def stop_task(task_id: str):
    """中止正在运行的任务。"""
    runner = _tasks.get(task_id)
    if not runner:
        raise HTTPException(404, "任务不存在")
    runner.stop()
    return {"task_id": task_id, "status": "stopping"}


@app.get("/api/tasks/{task_id}/report")
async def get_report(task_id: str):
    """返回任务的 Markdown 报告内容。"""
    runner = _tasks.get(task_id)
    if runner and runner.report_content:
        return {"content": runner.report_content}

    # 从文件中读取
    report_path = REPORTS_DIR / f"report_{task_id}.md"
    if report_path.exists():
        return {"content": report_path.read_text("utf-8")}

    raise HTTPException(404, "报告尚未生成")


# ── 历史记录 ──────────────────────────────────────────────────────────────────

@app.get("/api/history")
async def get_history():
    """返回最近 50 条分析历史。"""
    records = _load_history()
    # 补充内存中的运行中任务
    running = [r.to_dict() for r in _tasks.values() if r.status == "running"]
    # 去重合并
    existing_ids = {r["task_id"] for r in records}
    for r in running:
        if r["task_id"] not in existing_ids:
            records.insert(0, r)
    return records


# ── 配置 ──────────────────────────────────────────────────────────────────────

@app.get("/api/config")
async def get_config():
    """返回当前保存的 LLM 配置（api_key 打码返回）。"""
    cfg = _load_config()
    # 打码 api_key
    if cfg.get("api_key"):
        k = cfg["api_key"]
        cfg["api_key_masked"] = k[:4] + "••••" + k[-4:] if len(k) > 8 else "••••"
    return cfg


@app.post("/api/config")
async def save_config(cfg: LLMConfig):
    """保存 LLM 配置到 web_config.json。"""
    data = cfg.model_dump()
    _save_config(data)
    # 同时写入 .env 中对应的 API Key（方便直接运行 main.py）
    try:
        _sync_env(cfg)
    except Exception:
        pass
    return {"status": "ok"}


@app.post("/api/config/test")
async def test_connection(cfg: LLMConfig):
    """测试 LLM 连接是否正常。"""
    try:
        runner = AnalysisRunner.__new__(AnalysisRunner)
        runner.config = cfg
        llm = runner._init_llm()
        resp = llm.invoke("请用中文回答：1+1等于几？只回答数字。")
        from src.utils.response_utils import extract_response_content
        ans = extract_response_content(resp).strip()
        return {"status": "ok", "response": ans}
    except Exception as exc:
        raise HTTPException(400, f"连接失败：{exc}")


def _sync_env(cfg: LLMConfig):
    """把 API Key 写回 .env 文件（仅追加/更新，不删除其他行）。"""
    env_path = Path(".env")
    lines = env_path.read_text("utf-8").splitlines() if env_path.exists() else []
    key_map: Dict[str, str] = {}
    if cfg.provider == "deepseek" and cfg.api_key:
        key_map["DEEPSEEK_API_KEY"] = cfg.api_key
        key_map["DEEPSEEK_BASE_URL"] = cfg.base_url or "https://api.deepseek.com/v1"
        key_map["DEEPSEEK_MODEL"] = cfg.model or "deepseek-chat"
    elif cfg.provider == "openai" and cfg.api_key:
        key_map["OPENAI_API_KEY"] = cfg.api_key
        key_map["OPENAI_MODEL"] = cfg.model or "gpt-4"
    else:
        key_map["OLLAMA_MODEL"] = cfg.model or "llama3.1"
        key_map["OLLAMA_BASE_URL"] = cfg.base_url or "http://localhost:11434"

    existing_keys = set()
    new_lines = []
    for line in lines:
        k = line.split("=")[0].strip() if "=" in line else None
        if k and k in key_map:
            new_lines.append(f"{k}={key_map[k]}")
            existing_keys.add(k)
        else:
            new_lines.append(line)

    for k, v in key_map.items():
        if k not in existing_keys:
            new_lines.append(f"{k}={v}")

    env_path.write_text("\n".join(new_lines) + "\n", "utf-8")


# ── 静态文件（前端）──────────────────────────────────────────────────────────

frontend_dir = Path(__file__).parent / "frontend"
if frontend_dir.exists():
    app.mount("/", StaticFiles(directory=str(frontend_dir), html=True), name="frontend")


# ══════════════════════════════════════════════════════════════════════════════
# 入口
# ══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("api:app", host="0.0.0.0", port=8000, reload=True)
