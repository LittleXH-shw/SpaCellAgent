# SpaCellAgent

This is the official repository for **SpaCellAgent**, an LLM-driven multi-agent framework for automated scRNA-seq and spatial transcriptomics analysis.

## Features

- Multi-agent pipeline: Planner, ToolSelector, CodeProgrammer, CodeSandbox, Evaluator, ReportGenerator
- Self-correcting code generation with error pattern library and automatic retry (up to 5 attempts per step)
- BioEvaluator: biological validation of trajectory inference results via PubMed literature search
- Web interface with real-time streaming (SSE) for step progress, generated code, and analysis reports
- Supports Python (Scanpy, Squidpy, PAGA, DPT, slingshot) and R (Seurat, monocle3) analysis stacks
- Compatible with `.h5ad` (AnnData) and `.rds` (Seurat) data formats

## Usage

### Web Interface

The main entry point for the web interface is [`api.py`](api.py).

```bash
cd SpaCellAgent
uvicorn api:app --host 0.0.0.0 --port 8000 --reload
```

Then open `http://localhost:8000` in your browser.

### CLI

The command-line entry point is [`main.py`](main.py).

```bash
python main.py
```

Follow the prompts to enter a task description and data file path.

### Configuring the LLM

Before running, configure your LLM API key via a `.env` file in the project root:

```bash
DEEPSEEK_API_KEY=your_api_key
```

Or set it directly through the **Settings** page in the web interface. SpaCellAgent supports DeepSeek, OpenAI, and local Ollama models.

---

## Pipeline

```
User input (task description + data file)
        |
        v
   Planner              -- decomposes task into ordered steps, selects Python or R
        |
        v (per step)
   ToolSelector         -- selects tools from registry (Scanpy / PAGA / Seurat ...)
        |
        v
   CodeProgrammer       -- generates executable Python or R code
        |
        v
   CodeSandbox          -- executes code in a Jupyter kernel, captures output
        |
        v
   Evaluator            -- LLM-based assessment of execution result
        |
     pass / fail (retry up to max_attempts, guided by ErrorPatternLibrary)
        |
        v  (TI steps only, if BioEvaluator is enabled)
   BioEvaluator         -- searches top-3 PubMed papers, LLM validates biological plausibility
        |
     pass / fail (on failure, inject feedback into optimize_code and retry)
        |
        v
   ReportGenerator      -- produces a structured Markdown report
```

---

## BioEvaluator

BioEvaluator is triggered after a trajectory inference step (PAGA / DPT / slingshot / monocle3) executes successfully. It is **disabled by default** and can be enabled from the web Settings page or via environment variable.

**Validation criteria:**
1. Whether the inferred cell lineage direction is consistent with known biology
2. Whether the root cell / initial state selection is appropriate
3. Whether major cell state transitions have literature support
4. Whether the pseudotime gradient matches known differentiation processes

**How it works:**

1. LLM extracts cell type, tissue, species, and TI method from the execution output
2. Queries PubMed ESearch (`sort=relevance`) to retrieve the top 3 most relevant paper PMIDs
3. Retrieves titles and journals via PubMed ESummary
4. LLM evaluates biological plausibility against the retrieved papers
5. If validation fails, the feedback (explanation + fix suggestion) is prepended to `evaluation_feedback` and passed to `optimize_code()` for a new attempt

To enable BioEvaluator via `.env`:

```bash
BIO_EVALUATOR_ENABLED=true
PUBMED_API_KEY=your_ncbi_key   # optional; increases rate limit from 3/s to 10/s
```

An NCBI API key is not required. Free keys can be obtained at [ncbi.nlm.nih.gov/account](https://www.ncbi.nlm.nih.gov/account/).

---

## Example Structure

```
SpaCellAgent/
├── api.py
├── main.py
├── frontend/
│   └── index.html
└── src/
    ├── planner.py
    ├── code_programmer.py
    ├── bio_evaluator.py
    ├── ...
```

---

## Requirements

- Python 3.9+
- Jupyter kernel: `python3` for Python analysis, `ir` for R analysis
- At least one LLM API key (DeepSeek / OpenAI) or a running Ollama instance

Install dependencies:

```bash
pip install -r requirements.txt
```
