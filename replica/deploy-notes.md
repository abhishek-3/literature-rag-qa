# Publish checklist

1. This folder must become its own git repo: the outer `Code` repo holds old commits of the prototype and untracked unrelated projects. Copy the folder (without `.venv`, `data`, `build_out`) to a new location, `git init`, commit.
2. Before the first commit: `git status` shows no `*.pdf`, `data/`, `settings.json`, `.env` (all in `.gitignore`). Check `LICENSE` holder name.
3. Optional: build `ReferenceTracker.exe` with `build_exe.bat` (needs `pip install pyinstaller`; not in `requirements.txt`).
4. Push and any GitHub release are the owner's step.

# Launch message (draft)

Reference Tracker: a Windows reference manager that also answers questions from your own PDFs, with a citation and page on every sentence, plus a Word panel. Uses your own free Gemini key. Limits: Windows only, free-tier quota makes big libraries slow, paper text goes to Google for indexing.
