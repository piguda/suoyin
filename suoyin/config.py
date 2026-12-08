"""全局常量与默认配置。"""

from __future__ import annotations

import os
from pathlib import Path

DB_DIRNAME = ".suoyin"
DB_FILENAME = "index.db"
SCHEMA_VERSION = 1

# 分块参数（字符数）
CHUNK_SIZE = 700
CHUNK_OVERLAP = 110
CHUNK_MIN = 60

# 特征哈希维度
EMBED_DIM = 2048

# 单文件大小上限
MAX_FILE_BYTES = 4 * 1024 * 1024

# 永不进入的目录
EXCLUDED_DIRS = {
    ".git", ".hg", ".svn", ".suoyin", "__pycache__", "node_modules",
    ".venv", "venv", "env", ".tox", ".mypy_cache", ".pytest_cache",
    ".idea", ".vs", ".vscode", "dist", "build", "target", "bin", "obj",
    ".next", ".nuxt", "coverage", "htmlcov", ".gradle", ".terraform",
    "$RECYCLE.BIN", "System Volume Information", ".cache",
}

# 跳过的文件名模式
EXCLUDED_FILE_SUFFIXES = {
    ".pyc", ".pyo", ".pyd", ".so", ".dll", ".exe", ".lib", ".obj", ".o",
    ".a", ".class", ".jar", ".zip", ".7z", ".rar", ".gz", ".bz2", ".xz",
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp", ".tif", ".tiff",
    ".mp3", ".mp4", ".mkv", ".avi", ".mov", ".wav", ".flac",
    ".ttf", ".otf", ".woff", ".woff2", ".eot",
    ".db", ".sqlite", ".sqlite3", ".bin", ".dat", ".pkl", ".npy", ".npz",
    ".pt", ".pth", ".onnx", ".gguf", ".safetensors",
    ".doc", ".xls", ".ppt", ".msi", ".iso", ".lnk", ".url",
}

# 按扩展名走的文本类文件
TEXT_SUFFIXES = {
    ".txt", ".md", ".markdown", ".rst", ".org", ".tex", ".log", ".csv",
    ".tsv", ".json", ".jsonl", ".ndjson", ".yaml", ".yml", ".toml", ".ini",
    ".cfg", ".conf", ".env", ".properties", ".xml", ".html", ".htm", ".xhtml",
    ".css", ".scss", ".sass", ".less", ".js", ".jsx", ".ts", ".tsx", ".vue",
    ".svelte", ".py", ".pyi", ".ps1", ".psm1", ".bat", ".cmd", ".sh", ".bash",
    ".zsh", ".c", ".h", ".cc", ".cpp", ".hpp", ".cs", ".java", ".kt", ".go",
    ".rs", ".rb", ".php", ".swift", ".m", ".mm", ".lua", ".r", ".sql",
    ".ipynb", ".sln", ".csproj", ".vcxproj", ".cmake", ".gradle", ".diff",
    ".patch", ".gitignore", ".dockerfile", ".ejs", ".hbs", ".jinja", ".j2",
    ".proto", ".graphql", ".gql", ".makefile", ".mk", ".lock",
}

# 需要解包的 Office 格式
OFFICE_SUFFIXES = {".docx", ".pptx", ".xlsx"}

# 文件类型的中文标签
KIND_LABELS = {
    # 代码
    ".py": "Python", ".pyi": "Python", ".js": "JavaScript", ".jsx": "JavaScript",
    ".ts": "TypeScript", ".tsx": "TypeScript", ".vue": "Vue", ".svelte": "Svelte",
    ".cs": "C#", ".java": "Java", ".kt": "Kotlin", ".go": "Go", ".rs": "Rust",
    ".rb": "Ruby", ".php": "PHP", ".swift": "Swift", ".lua": "Lua", ".r": "R",
    ".sql": "SQL", ".cpp": "C++", ".cc": "C++", ".c": "C", ".h": "C/C++ 头文件",
    ".hpp": "C++", ".m": "Objective-C", ".mm": "Objective-C",
    ".ps1": "PowerShell", ".psm1": "PowerShell", ".bat": "批处理", ".cmd": "批处理",
    ".sh": "Shell", ".bash": "Shell", ".zsh": "Shell",
    # 文档
    ".md": "Markdown", ".markdown": "Markdown", ".txt": "纯文本", ".rst": "reST",
    ".org": "Org", ".tex": "LaTeX", ".log": "日志", ".csv": "CSV", ".tsv": "TSV",
    ".docx": "Word", ".pptx": "PowerPoint", ".xlsx": "Excel",
    ".html": "HTML", ".htm": "HTML", ".xhtml": "HTML", ".xml": "XML",
    ".pdf": "PDF", ".json": "JSON", ".jsonl": "JSONL", ".yaml": "YAML",
    ".yml": "YAML", ".toml": "TOML", ".ini": "INI", ".cfg": "配置",
    ".conf": "配置", ".ipynb": "Notebook", ".sln": "解决方案",
    ".csproj": "项目文件", ".css": "CSS", ".scss": "SCSS",
}

def default_db_path(cwd: Path | None = None) -> Path:
    base = Path(cwd or os.getcwd())
    return base / DB_DIRNAME / DB_FILENAME


def badge_for(suffix: str) -> str:
    suffix = suffix.lower().lstrip(".")
    return (suffix or "file")[:3].upper()
