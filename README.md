# Automation Tools

A command-line toolkit of 27 Python utilities for file management, document
conversion, AI-assisted text processing, web downloads and security tasks.
Every tool is available from an interactive terminal dashboard and as a
scriptable command.

[![CI](https://github.com/kahz12/Automation-Tools/actions/workflows/ci.yml/badge.svg)](https://github.com/kahz12/Automation-Tools/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

## Highlights

- **Two interfaces.** `automation-tools` opens a keyboard-driven dashboard;
  `atools` runs any tool non-interactively for scripts, cron jobs and CI.
- **Safe defaults.** Operations that delete, rename or extract files run as a
  dry run or ask for confirmation unless you pass an explicit flag such as
  `--apply`. The Downloads organizer acts immediately, but every move can be
  undone. Image, PDF and encryption tools write new files instead of modifying
  the originals.
- **Provider-agnostic AI.** Summarization, translation, OCR, transcription and
  README generation work with Gemini, OpenAI, Groq, Anthropic, Grok, Qwen,
  MiniMax or DeepSeek.
- **Portable.** Pure-Python implementations run the same on Linux, macOS,
  Windows and Termux. External programs are optional.

## Requirements

- Python 3.11 or later
- Git (for the installer)
- Optional: `ffmpeg`, LibreOffice, Poppler and a clipboard helper. See
  [Dependencies](docs/DEPENDENCIES.md) for what each one enables.

## Installation

The installer clones the repository to `~/Automation-Tools`, creates a virtual
environment and places the `automation-tools` and `atools` launchers in
`~/.local/bin`:

```bash
curl -fsSL https://raw.githubusercontent.com/kahz12/Automation-Tools/main/install.sh -o install.sh
less install.sh   # review before running
bash install.sh
```

To install manually:

```bash
git clone https://github.com/kahz12/Automation-Tools.git
cd Automation-Tools
python3 -m venv venv
source venv/bin/activate
pip install -e ".[all]"     # full toolkit (or `pip install -e .` for minimal core CLI)
```

Optional extras: `tui`, `ai`, `images`, `pdf`, `web`, `media`, `crypto`, `all`.
`install.sh` installs `.[all]` by default and also supports `--minimal` or `--extras=tui,ai,pdf`.

## Quick start

```bash
automation-tools                       # open the interactive dashboard
atools --list                          # list every tool
atools <tool> --help                   # show a tool's options

atools renamer ./photos --mode patron --pattern "trip_{:03d}" --apply
atools pdf_toolkit merge "a.pdf,b.pdf" merged.pdf
atools summarizer report.pdf --out summary.txt --provider anthropic
atools vault ./private encrypt
atools --json integrity verify ./backups
```

## Tools

| Category | Tools |
|---|---|
| Files | `renamer`, `organizer`, `duplicate_finder`, `similar_images`, `space_cleaner`, `archiver`, `log_analyzer` |
| Conversion | `converter`, `image_processor`, `pdf_builder`, `pdf_toolkit` |
| AI | `summarizer`, `translator`, `readme_generator`, `ocr`, `transcriber` |
| Web and media | `monitor`, `youtube_downloader`, `instagram_downloader`, `web_clipper` |
| Utilities | `metadata`, `password_generator`, `vault`, `integrity`, `env_manager`, `file_type`, `flac_check` |

Each tool is described in detail, with its options and examples, in the user
guide.

## Configuration

AI tools read the key for the selected provider from the environment or from a
`.env` file. Copy the template and fill in only the providers you use; empty
entries are ignored:

```bash
cp .env.example .env
```

| Provider | `--provider` | Variable | Capabilities |
|---|---|---|---|
| Gemini (default) | `gemini` | `GOOGLE_API_KEY` | Text, vision, audio |
| OpenAI | `openai` | `OPENAI_API_KEY` | Text, vision, audio |
| Groq | `groq` | `GROQ_API_KEY` | Text, vision, audio |
| Anthropic | `anthropic` | `ANTHROPIC_API_KEY` | Text, vision |
| Grok (xAI) | `grok` | `XAI_API_KEY` | Text, vision |
| Qwen | `qwen` | `DASHSCOPE_API_KEY` | Text, vision |
| MiniMax | `minimax` | `MINIMAX_API_KEY` | Text, vision |
| DeepSeek | `deepseek` | `DEEPSEEK_API_KEY` | Text |
| Ollama (Local) | `ollama` | `OLLAMA_API_KEY` *(optional)* | Text, vision |
| LM Studio (Local) | `lmstudio` | `LMSTUDIO_API_KEY` *(optional)* | Text, vision |

Set `AI_PROVIDER` to change the default, `AI_BASE_URL` (or `--base-url`) to
target any OpenAI-compatible server, and `AI_MODEL` (or `--model`) to override
the model. Batch tools also accept `--workers N` for parallel processing.

## Workflows, Presets, Watch & Completions

```bash
# Deep-link straight into a tool inside the TUI (Ctrl+O browses paths, Ctrl+B manages presets)
automation-tools flac_check

# Generate shell completions (bash, zsh or fish)
eval "$(atools completions bash)"

# Save and re-run shared CLI/TUI presets (JSON or TOML)
atools preset save resize-web image_processor -- --op resize --max-size 1600 --workers 4
atools preset run resize-web ./photos

# Chain tools into a pipeline (declarative TOML/JSON or inline)
atools pipeline exec "web_clipper {input} --no-images" "summarizer {prev_file}" --input https://example.com

# Watch a directory with debounce (pure Python, ignores .part/.crdownload/.tmp)
atools watch ~/Downloads --ext .jpg .png --tool image_processor -- "{path}" --op compress --quality 80
```

## Documentation

- [User Guide (English)](docs/USER_GUIDE.md)
- [Guía de usuario (Español)](docs/GUIA_DE_USUARIO.md)
- [CLI cookbook](docs/CLI.md): one example per tool, JSON output, exit codes
- [Dependencies](docs/DEPENDENCIES.md): optional system programs per platform

## Development

```bash
pip install -e ".[all,dev]"
pytest                       # offline test suite
ruff check src/ tests/
mypy src/
```

CI runs the suite on Python 3.11, 3.12, 3.13 and 3.14 on Linux (including a
core-only job without optional extras), plus Python 3.13 on Windows and macOS.

## License

Released under the [MIT License](LICENSE).
