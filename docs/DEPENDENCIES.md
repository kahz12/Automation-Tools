# Dependencies and platform notes

The Python package declares a lightweight core in `pyproject.toml` (`rich` and
`python-dotenv`) plus modular extras (`tui`, `ai`, `images`, `pdf`, `web`,
`media`, `crypto`, `all`). Installing with `pip install -e ".[all]"` (the
default in `install.sh`) pulls every optional family; `pip install -e .`
installs only the core CLI utilities. Development tools are available with
`pip install -e ".[all,dev]"`.

## Optional Python extras

| Extra | Packages | Tools unlocked |
|---|---|---|
| `tui` | `textual` | `automation-tools` interactive dashboard |
| `ai` | `google-genai`, `openai`, `anthropic` | `summarizer`, `translator`, `readme_generator`, `ocr`, `transcriber` |
| `images` | `Pillow` | `converter`, `image_processor`, `similar_images`, EXIF cleaning in `metadata` |
| `pdf` | `pypdf`, `fpdf2`, `pdf2image`, `Pillow` | `pdf_builder`, `pdf_toolkit`, PDF reading in `summarizer`/`metadata` |
| `web` | `requests`, `beautifulsoup4` | `monitor`, `web_clipper` |
| `media` | `yt-dlp`, `gallery-dl` | `youtube_downloader`, `instagram_downloader` |
| `crypto` | `cryptography` | `vault` |
| `all` | All of the above | Every tool and the interactive dashboard |

On Termux/Android, installing prebuilt native packages (`pkg install python-pillow python-cryptography`) before running `install.sh` avoids compiling C/Rust extensions from source.

## Optional system programs

| Program | Used by | Behaviour when absent |
|---|---|---|
| `ffmpeg` | `flac_check`, `youtube_downloader` and `instagram_downloader` post-processing | FLAC checks can inspect headers but cannot analyse audio; YouTube and Instagram downloads may not merge separate audio/video streams. |
| `libreoffice`/`soffice` | `pdf_builder` document conversion | The pure-Python fallback extracts text but cannot preserve full office layout. |
| Poppler (`pdftoppm` or `pdftocairo`) | `converter --from-pdf` through `pdf2image` | PDF rendering is unavailable until Poppler is installed. |
| `xclip`, `xsel`, `wl-copy`, `pbcopy`, `clip` or Termux API | `password_generator copy` | The password is printed/generated but cannot be copied automatically. |

Install the programs with the package manager for your platform. For example:

```bash
# Debian/Ubuntu
sudo apt-get install ffmpeg libreoffice poppler-utils xclip

# Fedora
sudo dnf install ffmpeg libreoffice poppler-utils xclip

# Arch
sudo pacman -S ffmpeg libreoffice poppler xclip

# Termux (where available)
pkg install ffmpeg
```

The installer only treats Git, Python 3 and the `venv` module as mandatory;
it prints hints for optional programs without failing the installation.

## Network and credentials

AI tools need a key for the selected provider (`.env.example` lists the
supported variables). `monitor` may contact MercadoLibre/Amazon and Telegram;
`web_clipper`, `youtube_downloader` and `instagram_downloader` need network
access. The Instagram downloader reads stories, highlights and private
accounts only with a logged-in session: a cookies file named by
`INSTAGRAM_COOKIES` or `--cookies`, or `--browser`. Password breach checking
uses HaveIBeenPwned's k-anonymity API. Tests mock these services and run
offline.

Keep `.env`, provider keys and password files outside version control. Use
`atools env_manager scan .` to find accidentally exposed dotenv files.

## Reproducible setup

```bash
git clone https://github.com/kahz12/Automation-Tools.git
cd Automation-Tools
python3 -m venv venv
. venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[all]"
atools --list
```

Pin the generated environment with your organisation's normal lockfile/tool
if you need byte-for-byte deployments; the project intentionally does not
publish release archives or pre-built packages.

