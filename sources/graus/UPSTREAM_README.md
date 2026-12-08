# From Legal Text to Executable Decision Models

Code and data for the paper:

> David Graus. 2026. **From Legal Text to Executable Decision Models: Evaluating Structured Representations for Legal Decision Model Generation.** In *Proceedings of the International Conference on Artificial Intelligence and Law (ICAIL 2026)*. ACM.

## Overview

We evaluate how structured representations (Semantic Role Labeling and input/output constraints) improve LLM-based generation of executable decision models from legal text. We use a unique dataset of 95 production decision models from the Dutch [Environment and Planning Act](https://www.government.nl/topics/environment-and-planning-act) (*Omgevingswet*) that power the [Environment and Planning Portal](https://www.government.nl/topics/environment-and-planning-act/the-environment-and-planning-portal) (*Omgevingsloket*).

## Repository structure

```
├── raw_legal_data/          # Raw legal XML (STOP/TPOD format)
├── source_models/           # Original decision models in DMN XML format
├── gold_models/             # Gold standard models in simplified JSON
├── generated_models/        # LLM-generated decision models
├── legal_text/              # Activity index and SRL data
├── preprocessing/           # Data extraction and conversion scripts
├── experiments/             # Generation pipeline and prompts
├── evaluation/              # Evaluation entry point
├── metrics/                 # Evaluation metrics (graph kernels, execution)
└── results/                 # Evaluation output files
```

### Decision model types

- **Outcome** (N=50): Determines the regulatory outcome for an activity (permit-free, general rules apply, notification required, or permit required)
- **Requirements** (N=45): Determines whether submission requirements are met (SR Notification N=23, SR Permit N=22)

### Experimental conditions

We compare four input conditions for LLM-based decision model generation:

- **Text**: Raw legal article text only
- **Text+SRL**: Legal text enriched with semantic role labels (actors, actions, objects, recipients)
- **Text+IO**: Legal text with oracle input/output variable specifications
- **Text+SRL+IO**: Combined SRL labels and I/O specifications

## Requirements

```bash
pip install -r requirements.txt
python -m spacy download nl_core_news_sm
```

## Usage

### 1. Preprocessing

```bash
# Step 1: Extract articles from raw legal XML
python -m preprocessing.step1_extract_articles

# Step 1.5: Run flintfiller-srl, then parse its output to JSONL
# [External: run flintfiller-srl on legal_text/SRL/text_for_srl.csv]
python -m preprocessing.parse_srl

# Step 2: Build activity index with SRL labels
python -m preprocessing.step2_build_index

# Step 3: Convert source DMN XML to simplified JSON graph representation
python -m preprocessing.reduce_dmn

# Step 4: Build decision model index
python -m preprocessing.step3_build_dmn_index

# Or run all steps together:
python -m preprocessing.run_preprocessing
```

### 2. Generation

```bash
# Test run (5 activities)
python -m experiments.generate_all --limit 5

# Single condition
python -m experiments.generate_all --conditions baseline --limit 10

# Full experiment (requires API key)
export OPENAI_API_KEY="sk-..."
python -m experiments.generate_all
```

### 3. Evaluation

```bash
# Run full evaluation
python -m evaluation.run_evaluation

# Test run with limited files
python -m evaluation.run_evaluation --limit 10

# Custom output path
python -m evaluation.run_evaluation --output results/custom.csv
```

The evaluation computes:
- **Structural similarity**: Shortest-Path kernel similarity between gold and generated graphs
- **Descriptive statistics**: nodes, edges, external variables, rules
- **Outcome equivalence**: Functional correctness by executing models on test inputs

Results are written to `results/metrics.csv` by default.

## External Tools and Data Sources

### SRL Tool
For semantic role labeling, we use [FlintFiller-SRL](https://gitlab.com/normativesystems/flintfillers/flintfiller-srl), a Dutch BERT model fine-tuned on legal text with FLINT semantic roles (actors, actions, objects, recipients).

### Legal Text and Decision Models
The raw XML legal text (*Omgevingswet*) and source DMN decision models (*Omgevingsloket*) are from KOOP's [bruidsschat-teruglevering](https://gitlab.com/koop/PR04/bruidsschat-teruglevering) repository. The source data is published by the Dutch government. No explicit license is provided in the repository, but the data is assumed to be freely reusable under the Dutch *Wet hergebruik van overheidsinformatie* (Act on the Re-use of Government Information), which implements the EU Open Data Directive and mandates that government data is available for re-use without restrictions, unless explicitly stated otherwise.

## License

This repository is licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

## Citation

If you use this code or data, please cite:

```bibtex
@inproceedings{graus2026legal,
  author    = {David Graus},
  title     = {From Legal Text to Executable Decision Models: Evaluating Structured Representations for Legal Decision Model Generation},
  booktitle = {Proceedings of the International Conference on Artificial Intelligence and Law (ICAIL 2026)},
  year      = {2026},
  publisher = {ACM},
  address   = {New York, NY, USA},
  doi       = {TODO}
}
```
