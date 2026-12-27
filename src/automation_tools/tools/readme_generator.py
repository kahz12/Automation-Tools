from contextlib import suppress
import os
from automation_tools.core import cancel
from automation_tools.core.cli import ArgumentParser
import re
from collections import Counter
from typing import Dict, Optional, List, Tuple

from automation_tools.ai import AIProviderError, Capability, get_provider
from automation_tools.ai.chunking import redact_secrets, strip_code_fence
from automation_tools.core import fs
from automation_tools.core.logger import console, print_error, print_step, print_success


# Mapping of file extensions to their respective programming languages
LANG_EXTENSIONS: Dict[str, str] = {
    ".py": "Python",
    ".js": "JavaScript",
    ".ts": "TypeScript",
    ".tsx": "TypeScript (React)",
    ".jsx": "JavaScript (React)",
    ".go": "Go",
    ".rs": "Rust",
    ".java": "Java",
    ".kt": "Kotlin",
    ".swift": "Swift",
    ".c": "C",
    ".cpp": "C++",
    ".h": "C/C++ Header",
    ".cs": "C#",
    ".rb": "Ruby",
    ".php": "PHP",
    ".sh": "Bash",
    ".lua": "Lua",
    ".dart": "Dart",
    ".scala": "Scala",
    ".clj": "Clojure",
}

# Signal files that indicate a specific project stack (stronger indicator than extensions)
STACK_MARKERS: List[Tuple[str, str]] = [
    ("pyproject.toml", "Python"),
    ("requirements.txt", "Python"),
    ("setup.py", "Python"),
    ("package.json", "Node.js / JavaScript"),
    ("tsconfig.json", "TypeScript"),
    ("Cargo.toml", "Rust"),
    ("go.mod", "Go"),
    ("pom.xml", "Java (Maven)"),
    ("build.gradle", "Java / Kotlin (Gradle)"),
    ("Gemfile", "Ruby"),
    ("composer.json", "PHP"),
    ("pubspec.yaml", "Dart / Flutter"),
]


SOURCE_EXCLUDES = list(fs.DEFAULT_EXCLUDES) + ['dist', 'build', 'env']


def detect_primary_language(directory: str) -> Optional[str]:
    """Dominant language of a project, by source-file count plus stack markers."""
    stack_hits: List[str] = []
    ext_counter: Counter = Counter()

    for full in fs.walk_files(directory, excludes=SOURCE_EXCLUDES):
        name = os.path.basename(full)
        for marker, lang in STACK_MARKERS:
            if name == marker:
                stack_hits.append(lang)
        ext = os.path.splitext(name)[1].lower()
        if ext in LANG_EXTENSIONS:
            ext_counter[LANG_EXTENSIONS[ext]] += 1

    # Stack markers have priority over file counts
    if stack_hits:
        return Counter(stack_hits).most_common(1)[0][0]
    if ext_counter:
        return ext_counter.most_common(1)[0][0]
    return None


_SENSITIVE_FILE_PATTERNS = re.compile(
    r"(^|\.)("
    r"env(\..+)?|netrc|npmrc|pypirc|pgpass|htpasswd|"
    r"credentials?(\..+)?|secrets?(\..+)?|tokens?(\..+)?|"
    r"service[-_]?account.*\.json|productos_a_monitorear\.json|"
    r"id_(rsa|dsa|ecdsa|ed25519)(\.pub)?|.*\.pem|.*\.key|.*\.p12|.*\.pfx"
    r")$",
    re.IGNORECASE,
)


def _is_sensitive_filename(filename: str) -> bool:
    """Returns True if a file name matches known secret or credential patterns."""
    name = os.path.basename(filename)
    if name.startswith(".env"):
        return True
    return bool(_SENSITIVE_FILE_PATTERNS.search(name))


def get_project_tree(
    directory: str,
    ignore_dirs: Optional[List[str]] = None,
    *,
    max_depth: int = 4,
    max_entries: int = 250,
) -> str:
    """Text tree of the directory structure, bounded in depth and entry count."""
    if ignore_dirs is None:
        ignore_dirs = ['.git', '__pycache__', 'venv', 'env', 'node_modules', '.idea', '.vscode', '.venv']
    ignore_set = set(ignore_dirs)

    # Collected as parts and joined once: repeated += on a str copies it every time.
    tree: List[str] = [f"{os.path.basename(os.path.abspath(directory))}/\n"]
    entries = 0

    for root, dirs, files in os.walk(directory, followlinks=False):
        cancel.check()
        rel_root = os.path.relpath(root, directory)
        level = 0 if rel_root == "." else rel_root.count(os.sep) + 1
        dirs[:] = sorted(
            d for d in dirs
            if d not in ignore_set
            and not os.path.islink(os.path.join(root, d))
            and level < max_depth
        )
        indent = '│   ' * level
        subindent = '│   ' * (level + 1)

        if level > 0:
            tree.append(f"{indent}├── {os.path.basename(root)}/\n")
            entries += 1
            if entries >= max_entries:
                tree.append(f"{indent}└── ... (truncated)\n")
                break

        for f in sorted(files):
            if _is_sensitive_filename(f):
                continue
            tree.append(f"{subindent}├── {f}\n")
            entries += 1
            if entries >= max_entries:
                tree.append(f"{subindent}└── ... (truncated)\n")
                break
        if entries >= max_entries:
            break

    return "".join(tree)


def read_key_files(directory: str, max_files: int = 10) -> str:
    """Concatenates the most telling project files, capped at `max_files` so the prompt stays within token limits."""
    key_extensions = ['.py', '.js', '.html', '.md', '.json', '.txt', '.sh', '.yml', '.yaml', '.ts', '.go', '.rs', '.cpp', '.h', '.java']
    important_files = [
        'pyproject.toml', 'requirements.txt', 'package.json', 'Dockerfile',
        'main.py', 'app.py', 'index.js', 'Cargo.toml', 'go.mod',
    ]
    ignored_dirs = {'.git', 'venv', 'env', 'node_modules', '__pycache__', '.venv', '.idea', '.vscode'}

    content: List[str] = []
    files_read = 0

    for root, dirs, files in os.walk(directory, followlinks=False):
        cancel.check()
        dirs[:] = [
            d for d in dirs
            if d not in ignored_dirs and not os.path.islink(os.path.join(root, d))
        ]

        for f in files:
            if _is_sensitive_filename(f):
                continue

            filepath = os.path.join(root, f)
            if os.path.islink(filepath):
                continue

            ext = os.path.splitext(f)[1].lower()

            if f in important_files or ext in key_extensions:
                if files_read >= max_files:
                    break

                # Unreadable or not text: leave it out of the sample.
                with suppress(OSError, ValueError):
                    with open(filepath, 'r', encoding='utf-8') as file:
                        # Read up to 10KB per file and redact secrets before sending to an LLM.
                        file_content = redact_secrets(file.read(10240))
                        content.append(f"\n--- Content of {f} ---\n{file_content}\n")
                        files_read += 1

        if files_read >= max_files:
            break

    return "".join(content)


def generate_toc(markdown: str, *, heading: str = "Table of Contents") -> str:
    """Builds a GitHub-flavoured table of contents from the ## and ### headings."""
    lines = markdown.splitlines()
    toc: List[str] = []
    for line in lines:
        m = re.match(r"^(#{2,4})\s+(.+?)\s*$", line)
        if not m:
            continue
        level = len(m.group(1))
        title = m.group(2).strip()
        # Skip self-referencing TOC titles
        if title.lower() in {"tabla de contenidos", "tabla de contenido", "table of contents", "contents", "toc"}:
            continue
        slug = re.sub(r"[^\w\s-]", "", title).strip().lower().replace(" ", "-")
        indent = "  " * (level - 2)
        toc.append(f"{indent}- [{title}](#{slug})")
    if not toc:
        return ""
    return f"## {heading}\n\n" + "\n".join(toc) + "\n"


def _inject_toc(markdown: str, *, heading: str = "Table of Contents") -> str:
    """Inserts a Table of Contents right after the first H1 title."""
    toc = generate_toc(markdown, heading=heading)
    if not toc:
        return markdown
    lines = markdown.splitlines()
    insert_at = 0
    for i, line in enumerate(lines):
        if line.startswith("# "):
            insert_at = i + 1
            break
    # Add a blank line if necessary
    if insert_at < len(lines) and lines[insert_at].strip() == "":
        insert_at += 1
    return "\n".join(lines[:insert_at] + ["", toc] + lines[insert_at:])


def run_readme_generator(directory: str, api_key: Optional[str] = None,
                         out_path: str = "README_generado.md",
                         provider: Optional[str] = None,
                         model: Optional[str] = None,
                         lang: str = "Spanish",
                         base_url: Optional[str] = None) -> bool:
    """Analyses a project and has the AI write a README to `out_path`."""
    from automation_tools.core.result import ToolResult, record_result

    if not os.path.isdir(directory):
        print_error(f"The directory '{directory}' does not exist.")
        return False

    provider_kwargs: dict[str, Optional[str]] = {
        "name": provider, "api_key": api_key, "model": model,
    }
    if base_url:
        provider_kwargs["base_url"] = base_url
    try:
        ai = get_provider(Capability.TEXT, **provider_kwargs)
    except AIProviderError as e:
        print_error(str(e))
        return False

    print_step(f"Analyzing project at: {directory}...")
    language = detect_primary_language(directory) or "unidentified"
    console.print(f"[dim]Primary language detected: [bold]{language}[/bold][/dim]")

    tree = get_project_tree(directory)
    code_context = read_key_files(directory)

    print_step("Sending context to AI...")

    # Language-specific setup hints
    lang_hint = ""
    if language.lower().startswith("python"):
        lang_hint = "Include virtual environment (venv) and `pip install` commands matching pyproject.toml or requirements.txt."
    elif "node" in language.lower() or "javascript" in language.lower() or "typescript" in language.lower():
        lang_hint = "Include `npm install` / `npm run` commands based on package.json scripts."
    elif "rust" in language.lower():
        lang_hint = "Include `cargo build` and `cargo run` commands."
    elif "go" in language.lower():
        lang_hint = "Include `go build` and `go run ./...` commands."
    elif "java" in language.lower():
        lang_hint = "Include Maven/Gradle commands as appropriate."

    target_lang = (lang or "Spanish").strip()
    is_spanish = target_lang.lower() in ("es", "esp", "spanish", "español", "espanol")
    toc_heading = "Tabla de Contenidos" if is_spanish else "Table of Contents"

    instruction = f"""You are an expert developer. Write a complete, professional, and well-structured README.md (in {target_lang}) for the following project.

Primary language: {language}. {lang_hint}

Use the folder structure and code snippets to understand the project's purpose, functionality, installation, and usage.

The README must contain:
1. Title and short description (what the project does)
2. Main features (bullet points)
3. Prerequisites and installation (step-by-step commands)
4. Usage (with command examples)
5. Project structure (using a tree)

Final instructions:
- Return ONLY the Markdown code for the README.
- Do not include introductory comments.
- DO NOT wrap your response in ```markdown blocks (just raw Markdown).
- DO NOT include a table of contents; it will be added automatically."""

    prompt_text = f"Folder Structure (real tree):\n{tree}\n\nCode and Key Files:\n{code_context[:50000]}"

    readme_content = ai.generate_text(prompt_text, system=instruction)

    if readme_content:
        readme_content = strip_code_fence(readme_content).strip()
        readme_content = _inject_toc(readme_content, heading=toc_heading)

        try:
            with fs.atomic_write(out_path, mode="w", encoding="utf-8") as f:
                f.write(readme_content)
            print_success(f"README generated and saved at: {out_path}")
        except OSError as e:
            print_error(f"Error saving file: {e}")
            return False
        record_result(ToolResult(
            ok=True,
            data={"language": language, "output_lang": target_lang, "provider": getattr(ai, "name", provider or "unknown")},
            files=[out_path],
            text=readme_content,
        ))
        return True
    print_error("The AI returned no README content.")
    return False


def main() -> None:
    """Main entry point for the README generator CLI."""
    from automation_tools.core.cli import run_cli

    parser = ArgumentParser(description="AI-powered Automatic README Generator")
    parser.add_argument("directory", help="Project directory to analyze")
    parser.add_argument("--key", help="API key for the chosen provider (optional)")
    parser.add_argument("--out", default="README_generado.md", help="Output file path")
    parser.add_argument("--provider", help="AI provider (default: $AI_PROVIDER, or gemini)")
    parser.add_argument("--model", help="Override the provider's default model")
    parser.add_argument("--base-url", help="Custom OpenAI-compatible endpoint URL (or $AI_BASE_URL)")
    parser.add_argument("--lang", default="Spanish", help="Output language (e.g. Spanish, English)")
    args = parser.parse_args()

    run_cli(lambda: run_readme_generator(
        args.directory,
        args.key,
        args.out,
        provider=args.provider,
        model=args.model,
        lang=args.lang,
        base_url=args.base_url,
    ))


if __name__ == "__main__":
    main()
