# Automation Tools User Guide

This guide explains how to install, configure and use every part of
Automation Tools. It is written for end users; no Python knowledge is required
beyond running commands in a terminal.

Spanish version: [Guía de usuario](GUIA_DE_USUARIO.md)

## Contents

1. [Introduction](#1-introduction)
2. [Installation](#2-installation)
3. [Configuration](#3-configuration)
4. [The interactive dashboard](#4-the-interactive-dashboard)
5. [The command line](#5-the-command-line)
6. [Files tools](#6-files-tools)
7. [Conversion tools](#7-conversion-tools)
8. [AI tools](#8-ai-tools)
9. [Web and media tools](#9-web-and-media-tools)
10. [Utilities](#10-utilities)
11. [Workflows](#11-workflows)
12. [Troubleshooting](#12-troubleshooting)
13. [Reference](#13-reference)

---

## 1. Introduction

Automation Tools bundles 27 independent utilities behind two entry points:

| Command | Purpose |
|---|---|
| `automation-tools` | Opens an interactive dashboard in the terminal. Each tool has a form; you fill it in and press Run. |
| `atools` | Runs a tool directly from the command line. Suited to shell scripts, scheduled jobs and repeated tasks. |

Both entry points call the same code, so a tool behaves identically whichever
way you start it.

### Safety model

The toolkit is designed so that a mistaken command does not destroy data:

- **Dry run by default.** Tools that delete, rename, archive or extract files
  only print what they *would* do until you add `--apply` (or the tool's
  equivalent switch).
- **Originals are preserved.** Image processing, image conversion, PDF tools,
  metadata cleaning and encryption write new files next to the source.
- **Confirmations.** Before an irreversible step, the tool asks for
  confirmation. When nobody can answer (a cron job, a pipe, or any `--json`
  run) the answer is treated as "no" and the step is skipped.
- **Undo where possible.** The Downloads organizer records every move and can
  put the files back (except files it replaced with `--policy overwrite`).

Deletions performed by the toolkit are permanent; files are not sent to the
system trash. Always review the dry-run output first.

---

## 2. Installation

### 2.1 Requirements

| Requirement | Notes |
|---|---|
| Python 3.11 or later | Check with `python3 --version`. |
| Git | Needed by the quick installer to download the project. |
| Python `venv` module | Included with Python on most systems. On Debian and Ubuntu install `python3-venv`. |
| Internet access | Needed for installation, AI tools, downloads, the price monitor and the password breach check. |

### 2.2 Quick installer (Linux, macOS, Termux)

```bash
curl -fsSL https://raw.githubusercontent.com/kahz12/Automation-Tools/main/install.sh -o install.sh
less install.sh
bash install.sh
```

The installer:

1. Checks that Git, Python 3 and the `venv` module are present.
2. Reports which optional programs (LibreOffice, ffmpeg, Poppler) are missing
   and how to install them. Missing optional programs do not stop the
   installation.
3. Clones the repository into `~/Automation-Tools`. Set the
   `AUTOMATION_TOOLS_DIR` environment variable beforehand to choose a different
   folder.
4. Creates a virtual environment inside that folder and installs the package.
5. Writes the `automation-tools` and `atools` launchers to `~/.local/bin`
   (`$PREFIX/bin` on Termux).

If `~/.local/bin` is not on your `PATH`, the installer prints the line to add
to `~/.bashrc` or `~/.zshrc`:

```bash
export PATH="$HOME/.local/bin:$PATH"
```

Open a new terminal (or run `source ~/.bashrc`) after editing the file.

### 2.3 Manual installation (all platforms, including Windows)

```bash
git clone https://github.com/kahz12/Automation-Tools.git
cd Automation-Tools
python3 -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -e ".[all]"          # or `pip install -e .` for minimal core CLI
```

The `automation-tools` and `atools` commands are then available while the
virtual environment is active. To run the dashboard from the source folder
without installing, use `python3 run.py`.

### 2.4 Optional system programs

Some features rely on external programs. Everything else works without them.

| Program | Enables | Without it |
|---|---|---|
| `ffmpeg` | Audio analysis in `flac_check`; merging audio and video streams in the YouTube and Instagram downloaders; MP3 extraction. | FLAC files are only checked at header level; some downloads stay as separate streams. |
| LibreOffice | Full-layout conversion of `.docx`, `.odt` and `.pptx` in `pdf_builder`. | A built-in engine converts the text, without images or complex layout. |
| Poppler (`pdftoppm` or `pdftocairo`) | Rendering PDF pages to images in `converter --from-pdf`. | That option is unavailable. |
| `xclip`, `xsel`, `wl-copy`, `pbcopy`, `clip` or Termux API | Copying passwords to the clipboard. | Passwords are shown but not copied. |

Install commands by platform:

```bash
sudo apt-get install ffmpeg libreoffice poppler-utils xclip   # Debian, Ubuntu
sudo dnf install ffmpeg libreoffice poppler-utils xclip       # Fedora
sudo pacman -S ffmpeg libreoffice poppler xclip               # Arch
pkg install ffmpeg                                            # Termux
```

### 2.5 Verifying the installation

```bash
atools --list
```

The command prints the 27 available tools. Then run `automation-tools` to open
the dashboard.

### 2.6 Updating

Run the installer again. It detects the existing copy, pulls the latest
changes and reinstalls the package. For a manual installation:

```bash
cd Automation-Tools
git pull
source venv/bin/activate
pip install -e ".[all]"          # or `pip install -e .` for minimal core CLI
```

### 2.7 Uninstalling

1. Delete the launchers: `rm ~/.local/bin/automation-tools ~/.local/bin/atools`
   (on Termux: `rm $PREFIX/bin/automation-tools $PREFIX/bin/atools`).
2. Delete the project folder: `rm -rf ~/Automation-Tools` (or the folder you
   set in `AUTOMATION_TOOLS_DIR`).
3. Optionally delete saved data (price history, logs, undo history); see
   [Data locations](#131-data-locations).

---

## 3. Configuration

Most tools need no configuration. Three areas do: AI providers, the Instagram
downloader for private content, and the price monitor.

### 3.1 Where configuration files are read from

Configuration files (`.env` and `productos_a_monitorear.json`) are searched in
three places, in this order:

1. The folder you run the command from.
2. The data directory (see [Data locations](#131-data-locations)), for example
   `~/.local/share/automation-tools/` on Linux.
3. The project folder.

The two files are handled differently:

- **`productos_a_monitorear.json`**: the first file found is used.
- **`.env`**: every file found is read and combined variable by variable. When
  a variable appears in more than one file, the first file in the order above
  wins. A line without a value (`OPENAI_API_KEY=`) is ignored, so an unfilled
  copy of the template never hides a key defined in another file.

For an installed copy, the data directory is the recommended place: the files
are then found regardless of the folder you work in.

Environment variables that are already set in your shell always take
precedence over values in `.env` files.

### 3.2 AI providers

The AI tools (summarizer, translator, README generator, OCR and transcriber)
need an API key from at least one provider. Copy the template and fill in only
the keys you have; keys left empty are ignored:

```bash
mkdir -p ~/.local/share/automation-tools
cp ~/Automation-Tools/.env.example ~/.local/share/automation-tools/.env
```

These commands assume Linux or Termux and the installer's default folder.
Replace `~/Automation-Tools` if you cloned the project elsewhere, and on macOS
or Windows use the data directory listed in
[Data locations](#131-data-locations).

Example `.env`:

```bash
AI_PROVIDER=anthropic
ANTHROPIC_API_KEY=sk-ant-...
GOOGLE_API_KEY=AIza...
```

| Provider | `--provider` value | Key variable | Text | Vision | Audio | Default text model |
|---|---|---|---|---|---|---|
| Gemini | `gemini` | `GOOGLE_API_KEY` | Yes | Yes | Yes | `gemini-2.5-flash` |
| OpenAI | `openai` | `OPENAI_API_KEY` | Yes | Yes | Yes | `gpt-4o-mini` |
| Groq | `groq` | `GROQ_API_KEY` | Yes | Yes | Yes | `openai/gpt-oss-120b` |
| Anthropic | `anthropic` | `ANTHROPIC_API_KEY` | Yes | Yes | No | `claude-sonnet-4-5` |
| Grok (xAI) | `grok` | `XAI_API_KEY` | Yes | Yes | No | `grok-4.5` |
| Qwen (Alibaba DashScope) | `qwen` | `DASHSCOPE_API_KEY` | Yes | Yes | No | `qwen-plus` |
| MiniMax | `minimax` | `MINIMAX_API_KEY` | Yes | Yes | No | `MiniMax-Text-01` |
| DeepSeek | `deepseek` | `DEEPSEEK_API_KEY` | Yes | No | No | `deepseek-v4-flash` |

What each capability is used for:

- **Text:** summarizer, translator, README generator.
- **Vision:** OCR.
- **Audio:** transcriber.

Choosing a provider:

- `AI_PROVIDER` sets the default. If it is unset, Gemini is used.
- `--provider <name>` overrides the default for one run.
- `--model <name>` replaces the provider's default model for one run.
- `--key <value>` passes a key directly, without `.env`. Prefer `.env`: a key
  on the command line can be seen by other users through the process list.

A tool only accepts providers that support the capability it needs. For
example, `atools ocr scan.png --provider deepseek` stops immediately with a
message listing the providers that can perform OCR.

Temporary errors from a provider (rate limits, service unavailable) are retried
automatically with increasing waits before the tool gives up.

### 3.3 Instagram session (optional)

Public posts, reels and profiles download without logging in. Stories,
highlights and private accounts you follow require a logged-in session. Two
methods are available:

- **Cookies file.** Install a "cookies.txt" browser extension, log in to
  instagram.com, export the cookies in Netscape format and save the file
  somewhere private. Pass it with `--cookies /path/to/cookies.txt`, or set it
  once in `.env`:

  ```bash
  INSTAGRAM_COOKIES=/home/you/private/instagram_cookies.txt
  ```

- **Browser.** On a computer, `--browser firefox` (or `chrome`, `brave`,
  `chromium`, `edge`, `opera`, `safari`, `vivaldi`) reads the cookies directly
  from that browser's profile.

Treat the cookies file like a password: anyone holding it can act as your
account.

### 3.4 Price monitor

The monitor reads its product list and notification settings from
`productos_a_monitorear.json`. Create it from the template:

```bash
mkdir -p ~/.local/share/automation-tools
cp ~/Automation-Tools/productos_a_monitorear.example.json ~/.local/share/automation-tools/productos_a_monitorear.json
```

The file has two sections:

```json
{
    "settings": {
        "currency_code": "COP",
        "decimal_separator": ",",
        "thousands_separator": ".",
        "telegram_token": "",
        "telegram_chat_id": "",
        "ml_access_token": ""
    },
    "products": [
        {
            "name": "Mechanical keyboard",
            "url": "https://articulo.mercadolibre.com.co/MCO-000000000-example",
            "target_price": 150000,
            "alert_drop_percent": 10
        }
    ]
}
```

**`settings`**

| Field | Meaning |
|---|---|
| `currency_code` | Currency label shown in the terminal and in notifications, for example `"COP"`, `"USD"`, `"EUR"`. |
| `decimal_separator` | The single character that separates decimals in the price the store displays: `"."` or `","`. MercadoLibre Colombia shows `$ 446.900`, so for COP it is `","`. |
| `thousands_separator` | The single character that separates thousands in the displayed price: `","` or `"."`. For COP on MercadoLibre it is `"."`. |
| `telegram_token` | Token of your Telegram bot. Leave empty to disable Telegram notifications. |
| `telegram_chat_id` | Your Telegram chat ID. |
| `ml_access_token` | MercadoLibre API token. Recommended: from many connections MercadoLibre answers automated page requests with an account-verification page, and without a token no price can be read. When present, prices are read from the official API first. |

**`products`**

| Field | Required | Meaning |
|---|---|---|
| `name` | Yes | Label used in the terminal and in notifications. |
| `url` | Yes | Product page on MercadoLibre or Amazon. Remove tracking parameters (everything after `?` or `#`). For Amazon, the short `/dp/XXXXXXXXXX` form works. |
| `target_price` | No | Whole number without separators. An alert is sent when the price is equal to or lower than this value. |
| `alert_drop_percent` | No | An alert is sent when the price falls by at least this percentage compared with the previous check. |

The monitor also detects stock changes and notifies when a product goes out of
stock or comes back. When the price cannot be read and the page does not say
the product is unavailable, the stored stock state is left unchanged, so a
failed reading never produces a false alert.

**Setting up Telegram notifications**

1. In Telegram, open `@BotFather`, send `/newbot` and follow the steps. The
   username must end in `bot`. Copy the token it returns into `telegram_token`.
2. Open `@userinfobot` and send `/start`. Copy the ID it returns into
   `telegram_chat_id`.
3. Find your new bot by its username and send it `/start` once. A bot cannot
   message you until you have done this.

**Getting a MercadoLibre token (recommended)**

1. Sign in at [developers.mercadolibre.com](https://developers.mercadolibre.com).
2. Create an application (any name).
3. Copy the access token from the Credentials section into `ml_access_token`.

The file holds private tokens. It is excluded from version control; do not
share it.

---

## 4. The interactive dashboard

Start it with:

```bash
automation-tools
```

### 4.1 Layout

- **Header.** Shows the number of tools, whether the key for the current AI
  provider is set, and the date and time.
- **Search box.** Filters the tool cards as you type.
- **Detail line.** Describes the tool card that has focus.
- **Recent.** The last five tools you opened, for quick access.
- **Categories.** Files, Conversion, AI, Web & Multimedia, and Utilities,
  each with its tool cards.

### 4.2 Keys on the home screen

| Key | Action |
|---|---|
| Arrow keys | Move between tool cards. |
| `Enter` | Open the selected tool. Clicking a card with the mouse also opens it. |
| `/` | Jump to the search box. |
| `Down` or `Enter` in the search box | Move to the first matching card. |
| `Esc` | Clear the search; if it is already empty, leave the search box; otherwise quit. |
| `q` | Quit. |

### 4.3 Running a tool

1. Open the tool. A form appears with the tool's options.
2. Fill in the fields. Paths can be absolute (`/home/you/Pictures`) or relative
   to the folder where you started the dashboard. `~` is accepted.
3. Press **RUN** or `Ctrl+R`. If a field is invalid, an error message appears
   below the form and nothing runs.
4. The execution screen shows the live output and a progress bar.
5. When the tool asks for confirmation, a dialog appears. Press `y` to accept,
   `n` or `Esc` to decline.
6. When the run ends, press **BACK** or `Esc` to return to the form.

| Key | Form screen | Execution screen |
|---|---|---|
| `Ctrl+R` | Run the tool | |
| `Esc` | Back to the home screen | Cancel the run, or go back when it has finished |
| `Ctrl+C` | | Cancel the run |

Cancelling stops the tool at the next safe point. Files already written are
kept, and the organizer records any moves made before the cancellation so they
can still be undone.

Each form offers the same options as the tool's command-line version,
described in sections 6 to 10. The one exception is the vault's
`--password-file`, which exists for scripts; in the dashboard the password is
typed into hidden fields instead.

AI tool forms include a provider selector, an API key field and an optional
model field. The key field is filled in from your configuration; a key or model
typed there is used for that run. Choosing another provider clears the model
field, since model names differ between providers.

---

## 5. The command line

### 5.1 Basic usage

```bash
atools --list                 # list every tool
atools <tool> --help          # show the options of one tool
atools <tool> [arguments]     # run a tool
```

Quote paths that contain spaces:

```bash
atools metadata "/home/you/My Photos/beach.jpg"
```

### 5.2 Spanish option names

Almost every option also has a Spanish alias. These pairs are equivalent:

```bash
atools archiver create ./project --apply --exclude "*.log"
atools archiver create ./project --aplicar --excluir "*.log"
```

`atools <tool> --help` lists both forms. This guide uses the English names,
except for the renamer's mode names (`patron`, `fecha`, `reemplazo`), which
only exist in Spanish.

### 5.3 JSON output

Add `--json` to receive a single JSON object on standard output, convenient for
scripts:

```bash
atools --json file_type ./downloads
```

```json
{"tool": "file_type", "ok": true, "exit_code": 0, "output": "..."}
```

| Field | Meaning |
|---|---|
| `tool` | Tool name. |
| `ok` | `true` when the run succeeded. |
| `exit_code` | Same value as the process exit code. |
| `output` | Everything the tool printed, as plain text. |
| `error` | Present on some failures, with the error message. |

In JSON mode no question can be answered, so every confirmation counts as "no".

### 5.4 Exit codes

| Code | Meaning |
|---|---|
| `0` | Success. |
| `1` | The tool ran but a check failed or the work could not be completed (for example, `integrity verify` found modified files). |
| `2` | Invalid arguments or unknown tool name. |
| `130` | Cancelled with `Ctrl+C`. |

### 5.5 Scheduled and unattended runs

Confirmations cannot be answered in cron, systemd timers or when standard
input is not a terminal; they count as "no". Tools that need explicit consent,
such as `duplicate_finder` without `--delete`, will report what they skipped
and exit normally.

Example crontab entry that verifies a backup folder every night at 03:00 and
appends the result to a log:

```
0 3 * * * $HOME/.local/bin/atools integrity verify $HOME/backups >> $HOME/integrity.log 2>&1
```

---

## 6. Files tools

### 6.1 Bulk Renamer (`renamer`)

Dashboard: Files > Massive Renamer

Renames all files directly inside a folder (subfolders are not entered). It
runs as a dry run until you add `--apply`.

```bash
atools renamer <folder> --mode {patron,fecha,reemplazo} [options]
```

| Option | Description |
|---|---|
| `--mode` | `patron`: sequential numbering. `fecha`: name by date. `reemplazo`: find and replace text. Required. |
| `--apply` | Perform the renaming. Without it, only the plan is shown. |
| `--ext EXT` | Only process files with this extension, for example `.jpg`. |
| `--pattern TEXT` | Pattern mode: new name with a number placeholder, without extension. |
| `--continue-sequence` | Pattern mode: keep files already numbered and continue after the highest number (default). |
| `--restart-sequence` | Pattern mode: renumber every file from 1. |
| `--date-format FORMAT` | Date mode: date layout, default `%Y-%m-%d`. |
| `--keep-name` | Date mode: keep the original name after the date. |
| `--old-text TEXT` | Replace mode: text to find. Required in this mode. |
| `--new-text TEXT` | Replace mode: replacement text. Empty by default, which removes the found text. |

**Pattern mode.** The pattern uses a Python placeholder for the number.
`{:03d}` means "three digits, padded with zeros". The original extension is
kept.

```bash
atools renamer ./photos --mode patron --pattern "trip_{:03d}"          # preview
atools renamer ./photos --mode patron --pattern "trip_{:03d}" --apply  # rename
# IMG_4821.jpg -> trip_001.jpg, IMG_4822.jpg -> trip_002.jpg, ...
```

Files are processed in alphabetical order. If some files already follow the
pattern (for example `trip_001` to `trip_040`), the new ones continue at
`trip_041`. Use `--restart-sequence` to renumber everything. If you omit
`--pattern`, the tool detects the most common existing pattern in the folder
and continues it.

**Date mode.** Uses the date the photo was taken (EXIF) when available, or the
file's modification date otherwise.

```bash
atools renamer ./photos --mode fecha --apply
# IMG_4821.jpg -> 2024-07-14_001.jpg
atools renamer ./photos --mode fecha --keep-name --date-format "%Y%m%d" --apply
# IMG_4821.jpg -> 20240714_IMG_4821.jpg
```

Common date codes: `%Y` year, `%m` month, `%d` day, `%H` hour, `%M` minute,
`%S` second.

**Replace mode.** Changes text inside the name (the extension is not touched).

```bash
atools renamer ./docs --mode reemplazo --old-text "copy of " --apply
atools renamer ./docs --mode reemplazo --old-text "draft" --new-text "final" --apply
```

If two files would end up with the same name, a suffix (`_1`, `_2`) is added
instead of overwriting.

### 6.2 Downloads Organizer (`organizer`)

Dashboard: Files > Organize Downloads

Moves the files at the top level of your Downloads folder into category
subfolders. Unlike most tools, it acts immediately, because every move is
recorded and can be undone.

```bash
atools organizer [--policy {rename,skip,overwrite}] [--undo]
```

| Option | Description |
|---|---|
| `--policy rename` | If a file with the same name already exists in the category folder, add `_1`, `_2` to the new one (default). |
| `--policy skip` | Leave the file where it is. |
| `--policy overwrite` | Replace the existing file. The replaced file is lost; `--undo` cannot bring it back. |
| `--undo` | Move back the files from the most recent run. |

The Downloads folder is detected automatically: the shared `Download` folder
on Android, the system Downloads folder on Windows, and `~/Descargas` or
`~/Downloads` elsewhere.

| Folder created | Extensions |
|---|---|
| `Imágenes` | jpg, jpeg, png, gif, bmp, tiff, webp |
| `Documentos` | pdf, doc, docx, txt, xls, xlsx, ppt, pptx, odt, ods, odp |
| `Videos` | mp4, mov, avi, mkv, flv, wmv |
| `Audio` | mp3, wav, aac, flac, ogg |
| `Comprimidos` | zip, rar, 7z, tar, gz |
| `Ejecutables` | exe, dmg, app, deb, rpm, AppImage, apk |
| `Programación` | py, js, html, css, json, xml, java, c, cpp, ts, go, rs, md |
| `Otros` | Everything else |

Each run saves a record in `.organizer_history/` inside the data directory.
`--undo` reverts the most recent run and, once every file is back, deletes its
record, so running it again reverts the run before.

If some files cannot be returned (they were deleted or moved since, or a file
with the same name is already in Downloads), the record is kept so a later
`--undo` can retry them, and every further `--undo` keeps targeting that same
run. To reach older runs, resolve the files reported as not found or skipped,
or delete that record from `.organizer_history/`. In the dashboard you can also
list the saved history.

### 6.3 Duplicate Finder (`duplicate_finder`)

Dashboard: Files > Duplicate Detector

Finds files with byte-identical content anywhere under a folder, regardless of
their names.

```bash
atools duplicate_finder <folder> [--exclude PATTERNS] [--export FILE.csv] [--delete]
```

| Option | Description |
|---|---|
| `--exclude` | Comma-separated name patterns to skip, for example `"*.tmp,backup_*"`. |
| `--export FILE` | Save a CSV report of every duplicate group. |
| `--delete` | Delete the copies without asking. |

In each group, the oldest file (by modification date) is treated as the
original and kept. Without `--delete`, the tool shows the groups and asks
whether to delete the copies; in unattended runs the answer is "no". Folders
such as `.git`, `node_modules`, `venv` and `__pycache__` are skipped.

```bash
atools duplicate_finder ~/Pictures --export duplicates.csv
```

### 6.4 Similar Photos (`similar_images`)

Dashboard: Files > Similar Photos

Groups pictures that look the same even when the files differ: resized copies,
re-compressed images, photos re-sent through messaging apps. It compares a
visual fingerprint of each picture, not its bytes. Supports PNG, JPG, WebP,
BMP, TIFF and GIF.

```bash
atools similar_images <folder> [options]
```

| Option | Description |
|---|---|
| `-t`, `--threshold N` | How different two fingerprints may be and still count as the same picture. `0` is strict; default `5`. Higher values find more matches and more false positives. |
| `--no-recursive` | Do not look inside subfolders. |
| `-x`, `--exclude PATTERNS` | Name patterns to skip, separated by spaces, for example `-x "*_thumb.jpg" ".thumbnails"`. |
| `--export FILE` | Save a CSV report. |
| `--apply` | Delete the extra copies after confirmation. Without it, only the report is shown. |

In each group the copy with the most pixels is kept; ties go to the larger
file (less compression). The report shows how much space would be freed.

```bash
atools similar_images ~/Pictures --threshold 8 --export similar.csv
atools similar_images ~/Pictures --apply
```

Review the groups before deleting: burst shots and very similar scenes can be
grouped together at higher thresholds.

### 6.5 Space Cleaner (`space_cleaner`)

Dashboard: Files > Space Cleaner

Scans a folder for three kinds of files: regenerable junk, large files and old
files. It is a dry run unless `--apply` is given, and even then it asks for
confirmation.

```bash
atools space_cleaner <folder> [options]
```

| Option | Description |
|---|---|
| `--large MB` | Size above which a file counts as large. Default `100`. |
| `--old DAYS` | Age above which a file counts as old. Default `365`. |
| `--no-junk` | Skip the junk search. |
| `--no-large` | Skip the large-file search. |
| `--no-old` | Skip the old-file search. |
| `--apply` | Delete the junk found, after confirmation. |
| `--all` | With `--apply`, also delete the large and old files, not only junk. |
| `--export FILE` | Save the report as JSON or CSV, depending on the extension. |

Junk includes cache and build folders (`__pycache__`, `node_modules`,
`.mypy_cache`, `.pytest_cache`, `.cache`, `.gradle`, `build`, `dist`, `target`,
`.next` and similar), system files (`.DS_Store`, `Thumbs.db`, `desktop.ini`)
and files ending in `.pyc`, `.pyo`, `.log`, `.tmp`, `.bak` or `.swp`. Items
such as `.git`, `.env`, `venv`, `config`, `.ssh` and `.gnupg` are always
protected.

```bash
atools space_cleaner ~/projects --export cleanup.json    # inspect
atools space_cleaner ~/projects --apply                  # delete junk only
```

Note that `build`, `dist` and `target` folders are treated as junk. If one of
them holds something you want to keep, exclude that search with `--no-junk` or
move it first.

### 6.6 Archiver (`archiver`)

Dashboard: Files > Archiver

Creates, lists and extracts backups in zip or tar formats, without external
programs. Creating and extracting are dry runs unless `--apply` is given.

**Create**

```bash
atools archiver create <sources...> [options]
```

| Option | Description |
|---|---|
| `-o`, `--output PATH` | Archive name. Default: `<first source>_<YYYYMMDD_HHMMSS>.<ext>` in the current folder. |
| `-f`, `--format` | `zip` (default), `tar`, `tar.gz` or `tar.bz2`. |
| `-x`, `--exclude PATTERNS` | Name patterns to leave out, separated by spaces. |
| `--hidden` | Include hidden files (names starting with a dot). |
| `--apply` | Write the archive. |

```bash
atools archiver create ./project -x "*.log" "__pycache__" --apply
atools archiver create ./docs ./notes.txt -f tar.gz -o backup.tar.gz --apply
```

**List**

```bash
atools archiver list backup.zip
```

**Extract**

```bash
atools archiver extract <archive> [-d FOLDER] [--overwrite] [--apply]
```

| Option | Description |
|---|---|
| `-d`, `--dest FOLDER` | Destination. Default: a folder named after the archive. |
| `--overwrite` | Replace existing files. By default they are kept. |
| `--apply` | Perform the extraction. |

Extraction refuses entries that would land outside the destination folder, and
does not follow links stored in the archive, so a malicious archive cannot
write elsewhere on your system.

### 6.7 Log Analyzer (`log_analyzer`)

Dashboard: Files > Log Analyzer

Searches a log file, or every `.log` file under a folder, for keywords or a
regular expression.

```bash
atools log_analyzer <file-or-folder> --keywords TEXT [options]
```

| Option | Description |
|---|---|
| `--keywords TEXT` | Comma-separated words, or a regular expression when `--regex` is used. Required. |
| `--regex` | Treat `--keywords` as one regular expression. |
| `--case-sensitive` | Distinguish uppercase and lowercase. Off by default. |
| `--out FILE` | Save the full report to a file. |

```bash
atools log_analyzer /var/log/myapp --keywords "ERROR,CRITICAL" --out report.txt
atools log_analyzer app.log --keywords "timeout after [0-9]+ ms" --regex
```

---

## 7. Conversion tools

### 7.1 Image Converter (`converter`)

Dashboard: Conversion > Image Converter

Converts an image, or every image directly inside a folder, to another format.
It can also render PDF pages as images.

```bash
atools converter <file-or-folder> <format> [options]
```

| Option | Description |
|---|---|
| `<format>` | `png`, `jpg`, `jpeg`, `webp`, `bmp`, `tiff` or `gif`. |
| `--quality N` | JPEG and WebP quality from 1 to 100. Default `85`. |
| `--from-pdf` | Treat the input as a PDF and export each page as an image. Requires Poppler. |
| `--dpi N` | Resolution for PDF rendering. Default `200`. |

New files are saved next to the originals. If the name is taken, a suffix is
added. JPG does not support transparency, so it is discarded when converting to
JPG; transparent areas may show unexpected colors. PDF pages are written to `<name>_pages/`
as `page_001.png`, `page_002.png` and so on.

```bash
atools converter ./photos webp --quality 80
atools converter manual.pdf png --from-pdf --dpi 150
```

### 7.2 Image Processor (`image_processor`)

Dashboard: Conversion > Image Processor

Resizes, compresses or watermarks images in bulk. Results go to a separate
folder; originals are never modified.

```bash
atools image_processor <file-or-folder> [options]
```

| Option | Description |
|---|---|
| `--op` | `resize` (default), `compress` or `watermark`. |
| `--out-dir FOLDER` | Output folder. Default: a `processed` folder inside the input folder (or next to the input file). |
| `--recursive` | Include subfolders. |
| `--max-size PX` | Resize: maximum length of the longest side. Default `1920`. |
| `--scale PERCENT` | Resize: scale by a percentage instead of `--max-size`. |
| `--quality N` | JPEG and WebP quality from 1 to 100. Default `80`. |
| `--text TEXT` | Watermark: text to print. |
| `--position` | Watermark: `top-left`, `top-right`, `bottom-left`, `bottom-right` (default) or `center`. |
| `--opacity N` | Watermark: opacity from 0 to 100. Default `50`. |

```bash
atools image_processor ./photos --op resize --max-size 1024
atools image_processor ./photos --op resize --scale 50
atools image_processor ./photos --op compress --quality 70
atools image_processor ./photos --op watermark --text "(c) 2026 Studio" --position center --opacity 30
```

### 7.3 PDF Builder (`pdf_builder`)

Dashboard: Conversion > Convert to PDF

Creates PDFs from documents and images.

| Subcommand | Purpose |
|---|---|
| `document` | Convert one document to PDF. |
| `images` | Put images into one PDF, one per page. |
| `merge` | Convert several files of mixed types and join them in order. |

Supported inputs: `.docx`, `.odt`, `.pptx`, `.txt`, `.md`, `.markdown`,
`.csv`, images (`.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp`, `.tiff`, `.tif`,
`.gif`) and, for `merge`, existing `.pdf` files.

| Option | Applies to | Description |
|---|---|---|
| `-o`, `--output PATH` | all | Output PDF. |
| `--page-size` | all | `a4` (default) or `letter`. |
| `--no-libreoffice` | `document`, `merge` | Always use the built-in engine. |
| `--exact` | `images` | Size each page to its image instead of fitting it on a sheet. |

Default output names: `document` writes `<name>.pdf` next to the source;
`images` writes `<first input>_images.pdf`; `merge` writes
`<first input>_merged.pdf`. If the output file already exists, the tool asks
before replacing it (unattended runs keep the existing file), and it never
writes over one of its own inputs.

When LibreOffice is installed, office documents keep their layout, images and
tables. Without it, a built-in engine produces a clean text PDF.

```bash
atools pdf_builder document report.docx
atools pdf_builder images ./scans -o scans.pdf
atools pdf_builder merge cover.docx ./photos appendix.pdf -o dossier.pdf
```

### 7.4 PDF Toolkit (`pdf_toolkit`)

Dashboard: Conversion > PDF Toolkit

Edits existing PDFs without external programs.

| Subcommand | Usage | Default output |
|---|---|---|
| `merge` | `atools pdf_toolkit merge <folder or "a.pdf,b.pdf"> <output.pdf>` | The path you give |
| `split` | `atools pdf_toolkit split <file.pdf> [--out-dir FOLDER]` | `<name>_pages/` |
| `extract` | `atools pdf_toolkit extract <file.pdf> <pages> [--out FILE]` | `<name>_extract.pdf` |
| `rotate` | `atools pdf_toolkit rotate <file.pdf> <90/180/270> [--pages SEL] [--out FILE]` | `<name>_rotated.pdf` |
| `encrypt` | `atools pdf_toolkit encrypt <file.pdf> [password] [--out FILE]` | `<name>_encrypted.pdf` |
| `decrypt` | `atools pdf_toolkit decrypt <file.pdf> [password] [--out FILE]` | `<name>_decrypted.pdf` |

Page selections are 1-based and combine ranges and single pages:
`"1-3,5,8-10"`. Rotation is clockwise and applies to all pages unless
`--pages` is given. If you omit the password for `encrypt` or `decrypt`, it is
requested without being shown on screen, which is safer than typing it in the
command. Every subcommand except `split` asks before overwriting an existing
output file.

```bash
atools pdf_toolkit merge "intro.pdf,body.pdf,annex.pdf" book.pdf
atools pdf_toolkit extract book.pdf "1-3,10" --out excerpt.pdf
atools pdf_toolkit rotate scan.pdf 90 --pages "2,4"
atools pdf_toolkit encrypt contract.pdf
```

---

## 8. AI tools

All AI tools share these options:

| Option | Description |
|---|---|
| `--provider NAME` | Provider for this run. See [AI providers](#32-ai-providers). |
| `--model NAME` | Model for this run, instead of the provider's default. |
| `--key VALUE` | API key for this run, if it is not configured in `.env`. |

The content of the files you process is sent to the selected provider. Do not
use these tools on confidential material unless the provider's terms are
acceptable to you.

### 8.1 AI Summarizer (`summarizer`)

Dashboard: AI > Document Summarizer

Produces an executive summary with key points from a document. Long documents
are split into parts and summarized in stages.

```bash
atools summarizer <file> [--out FILE] [--provider NAME] [--model NAME]
```

Supported inputs: `.pdf`, `.txt`, `.md`, `.py`, `.json`. Scanned PDFs without
a text layer cannot be read; run them through OCR first (see
[Workflows](#11-workflows)). The summary is printed and, with `--out`, saved to
a file.

```bash
atools summarizer report.pdf --out summary.txt
atools summarizer notes.md --provider groq
```

### 8.2 File Translator (`translator`)

Dashboard: AI > File Translator

Translates a file while preserving its structure: in source code only
comments and strings are translated, subtitle timings and numbering are kept,
only JSON values are translated (never the keys), and Markdown formatting is
preserved.

```bash
atools translator <file> --lang LANGUAGE [--out FILE] [--provider NAME] [--model NAME]
```

Supported inputs: `.txt`, `.md`, `.srt`, `.py`, `.json`, `.csv`, `.xml`,
`.html`, `.css`, `.js`. The target language is written in plain words
(`Spanish`, `English`, `Portuguese`, `French`...). The terminal shows a preview
of the first 4,000 characters; use `--out` to save the full translation.

```bash
atools translator subtitles.srt --lang Spanish --out subtitles.es.srt
atools translator README.md --lang English --out README.en.md
```

### 8.3 README Generator (`readme_generator`)

Dashboard: AI > README Generator

Analyzes a project's folder structure and its most representative files, then
drafts a `README.md`. The generated README is written in Spanish.

```bash
atools readme_generator <project-folder> [--out FILE]
```

The default output is `README_generado.md` in the current folder, so an
existing `README.md` is never overwritten. Up to ten key files are read, and
files that commonly hold secrets (`.env`, credentials, private keys, tokens,
`productos_a_monitorear.json`) are never sent to the provider.

```bash
atools readme_generator ~/projects/my-app --out ~/projects/my-app/README_draft.md
```

### 8.4 Image OCR (`ocr`)

Dashboard: AI > Image OCR

Extracts text from photos, screenshots and scans using a provider with vision
support.

```bash
atools ocr <image-or-folder> [options]
```

| Option | Description |
|---|---|
| `--out PATH` | For one image: output file. For a folder: output folder. |
| `--markdown` | Rebuild headings, lists and tables as Markdown instead of plain text. |
| `--language LANG` | Hint about the main language of the text. |
| `--recursive` | With a folder, include subfolders. |

Supported inputs: `.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp`, `.gif`, `.tif`,
`.tiff`. For a single image, the text is printed and saved only with `--out`.
For a folder, one `.txt` (or `.md`) file is written per image, next to each
image or in `--out`; existing files are never overwritten.

```bash
atools ocr receipt.jpg --out receipt.txt
atools ocr ./scans --markdown --language Spanish --out ./scans_text
```

### 8.5 Audio and Video Transcriber (`transcriber`)

Dashboard: AI > A/V Transcriber

Transcribes speech from an audio or video file to SRT subtitles or plain text.
Only Gemini, OpenAI and Groq support audio.

```bash
atools transcriber <file> [--mode {srt,txt}] [--out FILE] [--provider NAME]
```

| Option | Description |
|---|---|
| `--mode` | `srt` subtitles with timings (default) or `txt` plain transcript. |
| `--out FILE` | Output file. Default: the source name with `.srt` or `.txt`. |

Provider notes:

- **OpenAI and Groq** use dedicated speech models and return accurate
  timings, but accept files of up to 25 MB.
- **Gemini** accepts larger files. Its timings are generated by the model and
  may be less precise.

```bash
atools transcriber interview.mp3 --mode txt
atools transcriber lecture.mp4 --mode srt --provider gemini --out lecture.srt
```

For long recordings with OpenAI or Groq, compress the audio first, for example
`ffmpeg -i lecture.mp4 -vn -ac 1 -b:a 48k lecture.mp3`.

---

## 9. Web and media tools

### 9.1 Price Monitor (`monitor`)

Dashboard: Web & Multimedia > Price Monitor

Tracks prices on MercadoLibre and Amazon, keeps a history and sends alerts
when a price reaches your target, drops by a set percentage, or when stock
changes. Configure it first as described in [Price monitor](#34-price-monitor).

```bash
atools monitor [--now] [--history] [--interval MINUTES]
```

| Option | Description |
|---|---|
| `--now` | Run one check and exit. |
| `--history` | Show the saved price history. |
| `--interval N` | Keep checking every N minutes. Default `60`. |
| (no option) | Keep checking every 60 minutes until stopped with `Ctrl+C`. |

Alerts appear in the terminal and, if Telegram is configured, on your phone.
Price history is stored in a database in the data directory.

```bash
atools monitor --now
atools monitor --interval 30
```

For unattended checks, prefer a scheduled `atools monitor --now` (cron, systemd
timer, Termux:API job) over a terminal left open.

### 9.2 YouTube Downloader (`youtube_downloader`)

Dashboard: Web & Multimedia > YouTube Downloader

Downloads videos or audio from YouTube using `yt-dlp`.

```bash
atools youtube_downloader <url> [--mode {video,audio}] [--playlist] [--no-resume]
```

| Option | Description |
|---|---|
| `--mode video` | Best available quality as MP4 (default). |
| `--mode audio` | Audio only, converted to MP3 at the best quality. Requires `ffmpeg`. |
| `--playlist` | Download the whole playlist. Links to a playlist page (`/playlist?list=...`) are detected automatically. A link to a video playing inside a playlist or a Mix (`watch?v=...&list=...`) downloads only that video unless this option is given. |
| `--no-resume` | Do not resume partial downloads or skip previously downloaded items. |

Files are saved in your Downloads folder. A playlist goes into a subfolder
named after it, with each file numbered (`001 - Title.mp4`). Records of
finished downloads in the Downloads folder (`.yt_archive.txt` for video,
`.yt_archive_audio.txt` for audio) let you rerun the same playlist to fetch
only new items. Video and audio are tracked separately, so you can still
download the MP3 of a video you already have.

```bash
atools youtube_downloader "https://youtu.be/VIDEO_ID"
atools youtube_downloader "https://www.youtube.com/playlist?list=LIST_ID" --mode audio
```

Download only content you have the right to save.

### 9.3 Instagram Downloader (`instagram_downloader`)

Dashboard: Web & Multimedia > Instagram Downloader

Downloads photos, videos, reels and carousels from a post, or the content of a
whole profile, its stories and highlights.

```bash
atools instagram_downloader <url-or-@user> [options]
```

| Option | Description |
|---|---|
| `--media` | `all` (default), `images` or `videos`. |
| `--limit N` | Profiles only: download the newest N posts. |
| `--cookies FILE` | Session cookies file. Default: the `INSTAGRAM_COOKIES` variable. |
| `--browser NAME` | Read the session from a browser instead. |
| `--out-dir FOLDER` | Destination. Default: `Downloads/Instagram`. |

Accepted input: a post or reel link, a profile link, a `@username`, or a
stories or highlights link. Files are saved as
`<folder>/<account>/<post>_<n>.<ext>`; running the same command again skips
files already downloaded. Stories, highlights and private accounts require a
session (see [Instagram session](#33-instagram-session-optional)).

```bash
atools instagram_downloader "https://www.instagram.com/p/POST_ID/"
atools instagram_downloader @account --limit 20 --media images
atools instagram_downloader "https://www.instagram.com/stories/account/" --cookies ~/private/ig.txt
```

### 9.4 Web Clipper (`web_clipper`)

Dashboard: Web & Multimedia > Web Clipper

Extracts the main article of a web page, without menus, ads or sidebars, as
Markdown or plain text.

```bash
atools web_clipper <url> [options]
```

| Option | Description |
|---|---|
| `--text` | Plain text instead of Markdown. |
| `--no-images` | Drop image references (Markdown only). |
| `--out FILE` | Save to this file. |
| `--save` | Save with a name generated from the page title, in the current folder. |
| `--timeout N` | Network timeout in seconds. Default `20`. |

Without `--out` or `--save`, the result is printed. If the URL has no scheme,
`https://` is assumed.

```bash
atools web_clipper https://example.com/article --out article.md
atools web_clipper example.com/news/item --text --save
```

---

## 10. Utilities

### 10.1 Metadata Extractor (`metadata`)

Dashboard: Utilities > Metadata Extractor

Shows the metadata of an image (camera, dates, GPS position and other EXIF
fields) or a PDF (document properties, page count, encryption status), plus
basic file information. Supported images: `.jpg`, `.jpeg`, `.png`, `.tiff`,
`.webp`, `.bmp`. It can also produce a copy of an image without EXIF data.

```bash
atools metadata <file> [--export FILE] [--clean-exif]
```

| Option | Description |
|---|---|
| `--export FILE` | Save the metadata as JSON or CSV, depending on the extension. |
| `--clean-exif` | Images only: write `<name>_clean.<ext>` without EXIF. The original is kept. |

```bash
atools metadata photo.jpg
atools metadata photo.jpg --clean-exif      # before sharing a photo publicly
```

Photos from phones often include the exact location where they were taken.
Clean them before publishing.

### 10.2 Password Manager (`password_generator`)

Dashboard: Utilities > Password Manager

Generates passwords and passphrases, scores password strength and checks
whether a password appears in known data breaches.

| Subcommand | Purpose |
|---|---|
| `generate` | Random character passwords. |
| `passphrase` | Passwords made of words, easier to remember. |
| `check` | Score a password and look it up in HaveIBeenPwned. |
| `copy` | Copy a password to the clipboard. |

**generate**

| Option | Description |
|---|---|
| `-l`, `--length N` | Length. Default `16`, minimum `4`. |
| `-n`, `--count N` | How many to generate. Default `5`. |
| `--no-upper` | Exclude uppercase letters. |
| `--no-digits` | Exclude digits. |
| `--no-special` | Exclude symbols. |
| `--no-ambiguous` | Exclude characters that look alike (`l`, `1`, `O`, `0`). |

**passphrase**

| Option | Description |
|---|---|
| `-w`, `--words N` | Number of words. Default `4`. |
| `-n`, `--count N` | How many to generate. Default `5`. |
| `-s`, `--separator S` | Separator between words. Default `-`. |
| `--no-capitalize` | Do not capitalize words. |
| `--no-number` | Do not add a number. |
| `--special` | Add a symbol. |

**check** and **copy** take the password as an optional argument. Omit it and
the tool asks for it without showing it, which keeps it out of your shell
history. `check --offline` skips the breach lookup.

The breach lookup uses k-anonymity: only the first five characters of the
password's SHA-1 hash are sent, so neither the password nor its full hash
leaves your machine. Strength is reported as Very Weak, Weak, Moderate, Strong
or Very Strong, with the estimated entropy in bits.

```bash
atools password_generator generate --length 24 --count 3 --no-ambiguous
atools password_generator passphrase --words 5 --separator "."
atools password_generator check
```

### 10.3 Encryption Vault (`vault`)

Dashboard: Utilities > Encryption Vault

Encrypts and decrypts files or entire folders with a password.

```bash
atools vault <file-or-folder> {encrypt,decrypt} [options]
```

| Option | Description |
|---|---|
| `--password-file FILE` | Read the password from the first line of a file. Useful for scripts. |
| `--password TEXT` | Pass the password directly. Not recommended: it is visible to other users in the process list. |
| `--out-dir FOLDER` | Write results to this folder instead of next to each file. |
| `--remove-originals` | Delete each source file after it is processed successfully. Asks for confirmation. |
| `--shred` | Overwrite each original with random data before deleting it. Implies `--remove-originals`. |
| `--no-recursive` | Do not process subfolders. |

Behavior:

- Without a password option, the password is requested twice when encrypting
  and once when decrypting, without being shown.
- A password shorter than 12 characters, or mixing fewer than three of
  lowercase, uppercase, digits and symbols, triggers a warning and a
  confirmation.
- Encrypting `report.pdf` produces `report.pdf.enc`. Decrypting removes the
  `.enc` suffix.
- Encrypting a folder processes every file in it; decrypting a folder processes
  every `.enc` file.
- Any modification to an encrypted file, or a wrong password, is detected; no
  corrupted output is produced.
- Files encrypted by earlier versions of the toolkit still decrypt.

Technical details: the key is derived with scrypt (memory-hard, which makes
password guessing expensive), and data is encrypted with AES-256-GCM in 1 MiB
authenticated chunks, so files of any size are processed with little memory.

```bash
atools vault ./private encrypt
atools vault ./private decrypt
atools vault taxes.pdf encrypt --remove-originals
atools vault ./backups encrypt --password-file ~/.config/atools/password
```

Important:

- **There is no password recovery.** If you lose the password, the data cannot
  be recovered by anyone.
- On SSDs, memory cards and phones, `--shred` cannot guarantee that the old
  data is physically erased, because the storage controller may keep copies.
  It makes casual recovery harder, nothing more.
- Protect a password file with restrictive permissions: `chmod 600 FILE`.

### 10.4 Integrity Checker (`integrity`)

Dashboard: Utilities > Integrity Checker

Records a checksum of every file in a folder and later verifies that nothing
was modified, corrupted or deleted. Useful for backups, external drives and
file transfers.

**create**

```bash
atools integrity create <folder> [options]
```

| Option | Description |
|---|---|
| `-o`, `--output FILE` | Manifest path. Default: `<folder>/checksums.<algorithm>`. |
| `-a`, `--algorithm` | `md5`, `sha1`, `sha256` (default) or `sha512`. |
| `-x`, `--exclude PATTERNS` | Name patterns to leave out. |
| `--hidden` | Include hidden files. |

**verify** (read-only)

```bash
atools integrity verify <folder> [options]
```

| Option | Description |
|---|---|
| `-m`, `--manifest FILE` | Manifest to use. Default: the `checksums.*` file in the folder. |
| `--extra` | Also report files that are on disk but not in the manifest. |
| `-x`, `--exclude PATTERNS` | Patterns to ignore in the `--extra` scan. |
| `--hidden` | Include hidden files in the `--extra` scan. |

The result lists files that are OK, modified, missing or unreadable. The exit
code is `1` if any file is modified, missing or unreadable. The manifest format
is compatible with `sha256sum -c` and similar system tools.

```bash
atools integrity create /media/usb/photos
atools integrity verify /media/usb/photos --extra
```

### 10.5 Dotenv Manager (`env_manager`)

Dashboard: Utilities > Dotenv Manager

Helps manage `.env` files, which usually hold secrets.

| Action | Usage | Result |
|---|---|---|
| `generate` | `atools env_manager generate .env [--out FILE]` | Writes a template with the same keys and empty values. Default: `.env.example`. Comments are kept, but commented-out assignments (`# KEY=value`) lose their value too. |
| `scan` | `atools env_manager scan <folder>` | Lists `.env`, `*.env.local` and `*.env.development` files, skipping `node_modules`, `venv`, `.venv`, `env`, `.git` and `__pycache__`. |
| `validate` | `atools env_manager validate .env --example .env.example` | Reports keys missing from `.env` and keys not present in the template. Exit code `1` if they differ. |

```bash
atools env_manager scan ~/projects
atools env_manager validate .env --example .env.example
```

Make sure every file reported by `scan` is listed in the project's
`.gitignore`.

### 10.6 File Type Check (`file_type`)

Dashboard: Utilities > File Type Check

Reads the first bytes of each file (its signature) to confirm the file really
is what its extension says. It detects, for example, an executable disguised as
`.jpg` or a renamed archive.

```bash
atools file_type <file-or-folder> [options]
```

| Option | Description |
|---|---|
| `--no-recursive` | Do not look inside subfolders. |
| `-x`, `--exclude PATTERNS` | Name patterns to skip. |
| `--export FILE` | Save a CSV report. |
| `--show-unknown` | Also list files with no recognized signature. |

| Verdict | Meaning |
|---|---|
| ok | The signature matches the extension. |
| mismatch | The content is a different type from the extension. The exit code is `1`. |
| unnamed | A recognized format under an extension without a rule (for example, a PNG named `.dat`). Worth a look. |
| unknown | No signature recognized. Normal for text formats (`.txt`, `.csv`, `.md`, `.py`). |

Do not open a file flagged as mismatch until you know why its extension is
wrong.

```bash
atools file_type ~/Downloads --export filetypes.csv
```

### 10.7 FLAC Authenticity (`flac_check`)

Dashboard: Utilities > FLAC Authenticity

Determines whether `.flac` files really contain lossless audio or are lossy
files (such as MP3) re-encoded as FLAC. Requires `ffmpeg` for audio analysis.

```bash
atools flac_check <file-or-folder> [options]
```

| Option | Description |
|---|---|
| `--no-recursive` | Do not look inside subfolders. |
| `-x`, `--exclude PATTERNS` | Patterns to skip, for example `"demos/*"`. |
| `--export FILE` | Save a CSV report. |
| `--spectrograms FOLDER` | Save a spectrum image per file, for visual review. |
| `--no-md5` | Skip the full decode of each file. Much faster, but two checks are lost: corruption, and 24-bit files that are really 16-bit padded with zeros. |
| `--seconds N` | Seconds of audio analyzed per file. Default `30`. |
| `--all` | Also list the files that passed. |

| Verdict | Meaning |
|---|---|
| authentic | Full-range audio and the file's internal checksum matches. With `--no-md5` it only means full-range audio: the checksum and the bit depth were not checked. |
| transcoded | Sharp frequency cutoff typical of a lossy encoder. It was an MP3 or similar. |
| upscaled | The declared sample rate or bit depth is higher than the real content (for example, "24-bit/96 kHz" that is really 16-bit/44.1 kHz). Bit depth is only checked without `--no-md5`. |
| corrupt | The checksum stored in the file does not match its audio. This is proof, not an estimate. |
| inconclusive | Not enough high-frequency content to decide. Common with quiet, old or sparse recordings. It is not an accusation. |
| unreadable | Not a valid FLAC, or it could not be decoded. |

The exit code is `1` when any file is transcoded, upscaled, corrupt or
unreadable. A 320 kbps MP3 and a CD master with a steep filter near 20 kHz can
be indistinguishable; in that case the verdict is inconclusive rather than a
guess. Use `--spectrograms` to inspect borderline cases.

```bash
atools flac_check ~/Music --no-md5 --export flac_report.csv   # quick first pass
atools flac_check ~/Music/Album --spectrograms ./spectra --all  # full check
```

Without `ffmpeg`, only headers are checked and the audio analysis is reported
as skipped, never as passed.

---

## 11. Workflows

Tools can be chained. Some common combinations:

**Summarize a scanned document.** OCR produces text that the summarizer can
read.

```bash
atools converter scan.pdf png --from-pdf      # writes scan_pages/page_001.png, ...
atools ocr scan_pages --out scan_text
cat scan_text/*.txt > scan.txt
atools summarizer scan.txt --out summary.txt
```

**Save and translate an article.**

```bash
atools web_clipper https://example.com/article --out article.md
atools translator article.md --lang Spanish --out article.es.md
```

**Subtitle a video in another language.**

```bash
atools transcriber talk.mp4 --mode srt --out talk.srt
atools translator talk.srt --lang Spanish --out talk.es.srt
```

**Prepare photos for publishing.**

```bash
atools image_processor ./event --op resize --max-size 1600 --out-dir ./web
atools image_processor ./web --op watermark --text "(c) Studio" --out-dir ./final
for f in ./final/*.jpg; do atools metadata "$f" --clean-exif; done
```

**Secure backup.**

```bash
atools archiver create ~/Documents -x "*.tmp" --apply -o docs.zip
atools vault docs.zip encrypt --remove-originals     # produces docs.zip.enc
cp docs.zip.enc /media/usb/backups/
atools integrity create /media/usb/backups
# later, to confirm the copy is intact:
atools integrity verify /media/usb/backups
```

**Clean up a photo library.**

```bash
atools duplicate_finder ~/Pictures --export dupes.csv
atools similar_images ~/Pictures --export similar.csv
# review both reports, then:
atools duplicate_finder ~/Pictures --delete
atools similar_images ~/Pictures --apply
```

---

## 12. Troubleshooting

| Problem | Solution |
|---|---|
| `atools: command not found` | `~/.local/bin` is not on your `PATH`. Add `export PATH="$HOME/.local/bin:$PATH"` to `~/.bashrc` or `~/.zshrc` and open a new terminal. For a manual installation, activate the virtual environment. |
| Installer says the `venv` module is missing | Install it: `sudo apt-get install python3-venv` (Debian, Ubuntu). |
| The dashboard header shows the key as "not set" | The key for the active provider is missing. Check `AI_PROVIDER` and the matching variable in `.env`, and confirm the `.env` file is in one of the locations in [section 3.1](#31-where-configuration-files-are-read-from). |
| "unknown $AI_PROVIDER" | `AI_PROVIDER` contains an invalid name. Use one of the values in the provider table. |
| An AI tool rejects the provider | The provider lacks the required capability (for example, DeepSeek has no vision). The message lists the valid providers. |
| Transcription fails with a size error | OpenAI and Groq accept up to 25 MB. Compress the audio or use `--provider gemini`. |
| A dry-run tool did nothing | That is expected. Add `--apply` once you are satisfied with the preview. |
| A confirmation was skipped in a script | Unattended runs answer "no". Use the explicit switch (`--delete`, `--apply`) where the tool provides one. |
| PDF to image fails | Install Poppler (`poppler-utils`). If the message mentions `pdf2image`, your installation predates it: update as described in [section 2.6](#26-updating). |
| Office document converted without images | LibreOffice is not installed; install it for full-layout conversion. |
| FLAC results are all inconclusive or skipped | Install `ffmpeg`. |
| A YouTube download leaves separate audio and video files | Install `ffmpeg`, which merges the streams. |
| Instagram stories or private profiles fail | Provide a session with `--cookies` or `--browser`. Re-export the cookies if the session expired. |
| "MercadoLibre asked for an account verification" | MercadoLibre blocks automated page requests from your connection. Configure `ml_access_token` ([section 3.4](#34-price-monitor)). If it is already set, check that it is valid and has not expired. |
| Price not detected | Use a clean product URL without tracking parameters. For MercadoLibre, configure `ml_access_token`. Store page changes can break scraping. |
| No Telegram messages | Confirm the token and chat ID, and that you sent `/start` to your bot. |
| Text looks misaligned or colors are wrong | Use a terminal with Unicode and 256-color support and widen the window. The dashboard switches to a compact header below 72 columns. |

The log file (`automation_tools.log` in the data directory) records details of
each run and is the first place to look when something fails.

---

## 13. Reference

### 13.1 Data locations

The toolkit writes its own state to a per-user data directory, never into the
project folder:

| System | Data directory |
|---|---|
| Linux, Termux | `~/.local/share/automation-tools/` (or `$XDG_DATA_HOME/automation-tools/`) |
| macOS | `~/Library/Application Support/automation-tools/` |
| Windows | `%LOCALAPPDATA%\automation-tools\` |

| File | Content |
|---|---|
| `automation_tools.log` | Activity log. |
| `historial_precios.db` | Price monitor history. |
| `.organizer_history/` | Undo records of the Downloads organizer. |
| `.menu_history.json` | Recently used tools in the dashboard. |
| `.env`, `productos_a_monitorear.json` | Your configuration, if you place it here. |

### 13.2 Tool index

| Tool | Command | Dashboard section | Changes files |
|---|---|---|---|
| Bulk Renamer | `renamer` | Files | With `--apply` |
| Downloads Organizer | `organizer` | Files | Yes (undoable) |
| Duplicate Finder | `duplicate_finder` | Files | After confirmation or with `--delete` |
| Similar Photos | `similar_images` | Files | With `--apply` and confirmation |
| Space Cleaner | `space_cleaner` | Files | With `--apply` and confirmation |
| Archiver | `archiver` | Files | Writes new files with `--apply` |
| Log Analyzer | `log_analyzer` | Files | No |
| Image Converter | `converter` | Conversion | Writes new files |
| Image Processor | `image_processor` | Conversion | Writes new files |
| PDF Builder | `pdf_builder` | Conversion | Writes new files |
| PDF Toolkit | `pdf_toolkit` | Conversion | Writes new files |
| AI Summarizer | `summarizer` | AI | Only with `--out` |
| File Translator | `translator` | AI | Only with `--out` |
| README Generator | `readme_generator` | AI | Writes a new file |
| Image OCR | `ocr` | AI | Writes new files |
| A/V Transcriber | `transcriber` | AI | Writes a new file |
| Price Monitor | `monitor` | Web & Multimedia | Own database only |
| YouTube Downloader | `youtube_downloader` | Web & Multimedia | Writes new files |
| Instagram Downloader | `instagram_downloader` | Web & Multimedia | Writes new files |
| Web Clipper | `web_clipper` | Web & Multimedia | Only with `--out` or `--save` |
| Metadata Extractor | `metadata` | Utilities | Writes a new file with `--clean-exif` |
| Password Manager | `password_generator` | Utilities | No |
| Encryption Vault | `vault` | Utilities | Writes new files; deletes originals only on request |
| Integrity Checker | `integrity` | Utilities | `create` writes a manifest; `verify` is read-only |
| Dotenv Manager | `env_manager` | Utilities | `generate` writes a template |
| File Type Check | `file_type` | Utilities | No |
| FLAC Authenticity | `flac_check` | Utilities | No |

### 13.3 Network access

| Tool | Contacts |
|---|---|
| AI tools | The selected AI provider. File contents are sent to it. |
| `monitor` | MercadoLibre, Amazon and, if configured, Telegram. |
| `youtube_downloader` | YouTube. |
| `instagram_downloader` | Instagram. |
| `web_clipper` | The requested page. |
| `password_generator check` | HaveIBeenPwned, with only a 5-character hash prefix. |

All other tools work entirely offline.

### 13.4 Further reading

- [CLI cookbook](CLI.md): one runnable example per tool.
- [Dependencies](DEPENDENCIES.md): optional programs and platform notes.
