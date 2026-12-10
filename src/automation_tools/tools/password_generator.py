from contextlib import suppress
from automation_tools.core.cli import ArgumentParser, exit_code, int_range
import hashlib
import shutil
import string
import subprocess  # nosec B404 - only runs fixed external tools with argument lists, never a shell
import secrets
import math
import re
from typing import Any, Dict, List, Optional, Tuple

from rich.table import Table
from rich.panel import Panel
from rich.text import Text

from automation_tools.core.logger import console, print_error, print_success, print_warning


def check_pwned(password: str, timeout: float = 5.0) -> Optional[int]:
    """Check a password against Have I Been Pwned (k-anonymity API).

    Returns how many times it shows up in known breaches, 0 if it does not, or
    None if the check could not run. Only the first 5 chars of the SHA-1 hash
    go over the wire; the password itself never leaves the machine.
    """
    try:
        import requests
    except ImportError:
        return None

    # The HIBP range API requires SHA-1; it only identifies the password and is never stored.
    sha1 = hashlib.sha1(password.encode("utf-8"), usedforsecurity=False).hexdigest().upper()
    prefix, suffix = sha1[:5], sha1[5:]
    try:
        resp = requests.get(
            f"https://api.pwnedpasswords.com/range/{prefix}",
            timeout=timeout,
            headers={"Add-Padding": "true"},
        )
        if resp.status_code != 200:
            return None
        for line in resp.text.splitlines():
            tail, _, count = line.partition(":")
            if tail.strip().upper() == suffix:
                try:
                    return int(count.strip())
                except ValueError:
                    return None
        return 0
    except requests.RequestException:  # offline or HIBP unavailable: no verdict
        return None


def copy_to_clipboard(text: str) -> bool:
    """Best-effort clipboard copy across Termux, Linux, macOS and Windows."""
    candidates = [
        ["termux-clipboard-set"],
        ["wl-copy"],
        ["xclip", "-selection", "clipboard"],
        ["xsel", "--clipboard", "--input"],
        ["pbcopy"],  # macOS
        ["clip"],    # Windows
    ]
    for cmd in candidates:
        if not shutil.which(cmd[0]):
            continue
        # A clipboard tool that fails or hangs: try the next one.
        with suppress(subprocess.SubprocessError, OSError):
            p = subprocess.run(cmd, input=text.encode("utf-8"), check=True, timeout=3)  # nosec B603 - fixed command, text via stdin
            if p.returncode == 0:
                return True
    return False

# ─── Word list for memorable passphrases ───
# Short, common Spanish words, written without accents so a passphrase types
# the same on any keyboard layout. Each word adds log2(len(WORD_LIST)) bits of
# entropy, so the list must only grow: removing words weakens every passphrase.
WORD_LIST = [
    "aceite", "acero", "agua", "aguila", "aire", "alfa", "alma", "alto",
    "ambar", "amor", "angel", "anillo", "arbol", "arco", "arena", "arma",
    "astro", "atlas", "aurora", "avion", "azul", "bahia", "baile", "banco",
    "banda", "barco", "barro", "base", "beso", "beta", "bicho", "blanco",
    "bloque", "boca", "bolsa", "bomba", "bosque", "bravo", "brazo", "brisa",
    "bronce", "bruja", "buho", "cable", "cabra", "cacao", "cadena", "cafe",
    "calma", "cama", "campo", "canal", "canto", "capa", "carbon", "cargo",
    "carne", "carta", "casa", "casco", "causa", "caza", "cedro", "celda",
    "celta", "censo", "cerdo", "cerro", "chapa", "charco", "chico", "chispa",
    "cielo", "cifra", "cinco", "circo", "cisne", "clase", "clave", "clima",
    "cobre", "cofre", "cola", "color", "cometa", "conde", "conejo", "copa",
    "coral", "coro", "corona", "corte", "costa", "crema", "cruz", "cubo",
    "cuento", "cuero", "cueva", "cumbre", "cuna", "curso", "curva", "dardo",
    "delfin", "delta", "diana", "disco", "donde", "doble", "dragon", "duende",
    "duque", "eco", "elite", "enigma", "enlace", "enano", "era", "escudo",
    "esfera", "espada", "estrella", "extra", "faro", "fauna", "feria",
    "fibra", "fiera", "fiesta", "filo", "filtro", "final", "firme", "flama",
    "flash", "flecha", "flora", "fondo", "forma", "forja", "frase", "frente",
    "fruta", "fuego", "fuente", "fuerza", "gallo", "garra", "gato", "genio",
    "globo", "golpe", "gorila", "gota", "gracia", "grano", "gris", "gruta",
    "guante", "guia", "hacha", "halcon", "halo", "hierba", "hierro", "hilo",
    "hogar", "hoja", "hongo", "honor", "huella", "hueso", "icono", "idea",
    "imagen", "indio", "isla", "jabon", "jaguar", "jardin", "jarra", "jaula",
    "joven", "juego", "jugo", "jungla", "junco", "lago", "lanza", "largo",
    "laser", "lava", "leche", "lente", "leon", "letra", "libre", "liebre",
    "limon", "linea", "lince", "lira", "llama", "llave", "lobo", "loma",
    "loto", "lucero", "lumbre", "luna", "macro", "madre", "magia", "mango",
    "manto", "mapa", "marca", "marea", "marte", "masa", "media", "mente",
    "mesa", "metal", "metro", "miel", "mina", "mirlo", "mito", "molde",
    "monte", "mora", "motor", "muela", "muro", "musgo", "nardo", "nave",
    "nexo", "nido", "ninja", "noble", "noche", "norte", "nota", "nube",
    "nudo", "oasis", "obra", "ocaso", "omega", "once", "opera", "orden",
    "oro", "oruga", "oso", "padre", "palma", "panda", "panel", "pardo",
    "parte", "pasta", "patio", "pavo", "paz", "perla", "perro", "peso",
    "pico", "piedra", "pieza", "pino", "pinta", "pirata", "pista", "placa",
    "plano", "plata", "playa", "plaza", "pluma", "poeta", "polvo", "porta",
    "poste", "pozo", "prado", "presa", "primo", "proa", "prueba", "pulso",
    "puma", "punta", "punto", "queso", "radio", "raiz", "rama", "rango",
    "rayo", "red", "reina", "reloj", "remo", "resto", "retro", "ritmo",
    "rival", "roble", "roca", "rocio", "rojo", "rombo", "rosa", "rostro",
    "rubi", "rueda", "runa", "ruta", "sabio", "sal", "salto", "salva",
    "samba", "sauce", "selva", "serie", "sierra", "sigma", "sirena", "sitio",
    "solar", "sombra", "soplo", "suelo", "surco", "tabla", "talon", "tango",
    "tarde", "tea", "techo", "tela", "templo", "tigre", "timbre", "tinta",
    "titan", "tonel", "toque", "torre", "tramo", "tren", "tribu", "trigo",
    "trozo", "trueno", "tumba", "turbo", "turno", "ultra", "umbral", "unica",
    "vaca", "vacio", "valle", "vapor", "vela", "venda", "verde", "verso",
    "viaje", "vida", "vidrio", "viento", "vincha", "vino", "viola", "virus",
    "vital", "vuelo", "yate", "yerba", "zafiro", "zarpa", "zona", "zorro",
]


# ─── Password Generator ───

def generate_password(
    length: int = 16,
    use_uppercase: bool = True,
    use_lowercase: bool = True,
    use_digits: bool = True,
    use_special: bool = True,
    exclude_ambiguous: bool = False,
) -> Optional[str]:
    """Builds a random password with `secrets`.

    None when every character class is switched off. `exclude_ambiguous` drops the
    Il1O0o family.
    """
    charset = ""
    required = []

    ambiguous = "Il1O0o" if exclude_ambiguous else ""

    if use_lowercase:
        pool = string.ascii_lowercase
        if exclude_ambiguous:
            pool = "".join(c for c in pool if c not in ambiguous)
        charset += pool
        required.append(secrets.choice(pool))

    if use_uppercase:
        pool = string.ascii_uppercase
        if exclude_ambiguous:
            pool = "".join(c for c in pool if c not in ambiguous)
        charset += pool
        required.append(secrets.choice(pool))

    if use_digits:
        pool = string.digits
        if exclude_ambiguous:
            pool = "".join(c for c in pool if c not in ambiguous)
        charset += pool
        required.append(secrets.choice(pool))

    if use_special:
        pool = "!@#$%^&*()-_=+[]{}|;:,.<>?"
        charset += pool
        required.append(secrets.choice(pool))

    if not charset:
        print_error("At least one character type must be selected.")
        return None

    if length < len(required):
        length = len(required)

    remaining = length - len(required)
    password_chars = required + [secrets.choice(charset) for _ in range(remaining)]

    # Securely shuffle the characters
    result = list(password_chars)
    for i in range(len(result) - 1, 0, -1):
        j = secrets.randbelow(i + 1)
        result[i], result[j] = result[j], result[i]

    return "".join(result)


# ─── Memorable Passphrase Generator ───

def generate_passphrase(
    num_words: int = 4,
    separator: str = "-",
    capitalize: bool = True,
    add_number: bool = True,
    add_special: bool = False,
) -> str:
    """Builds a memorable passphrase from random words."""
    words = [secrets.choice(WORD_LIST) for _ in range(num_words)]

    if capitalize:
        words = [w.capitalize() for w in words]

    phrase = separator.join(words)

    if add_number:
        phrase += separator + str(secrets.randbelow(900) + 100)

    if add_special:
        symbols = "!@#$%&*?"
        phrase += secrets.choice(symbols)

    return phrase


# ─── Strength Evaluator ───

COMMON_PASSWORDS = {
    "password", "123456", "12345678", "qwerty", "abc123", "letmein",
    "admin", "welcome", "monkey", "master", "dragon", "login",
    "password1", "123456789", "1234567890", "000000", "111111",
    "contraseña", "usuario", "acceso", "hola1234", "123abc",
}


def calculate_entropy(password: str) -> float:
    """Entropy of a password, in bits."""
    charset_size = 0
    if re.search(r"[a-z]", password):
        charset_size += 26
    if re.search(r"[A-Z]", password):
        charset_size += 26
    if re.search(r"\d", password):
        charset_size += 10
    if re.search(r"[^a-zA-Z0-9]", password):
        charset_size += 32

    if charset_size == 0:
        return 0.0
    return len(password) * math.log2(charset_size)


# Strength scoring tables. Length: (below this many characters, points, advice);
# from the last limit on, a password gets _LENGTH_MAX_POINTS.
_LENGTH_TIERS = (
    (6, 5, "Too short — use at least 8 characters"),
    (8, 12, "Short — consider using 12+ characters"),
    (12, 22, None),
    (16, 30, None),
)
_LENGTH_MAX_POINTS = 35
_CHAR_CLASSES = (("lowercase", r"[a-z]"), ("UPPERCASE", r"[A-Z]"), ("numbers", r"\d"), ("symbols", r"[^a-zA-Z0-9]"))
# Entropy: (at least this many bits, points).
_ENTROPY_TIERS = ((70, 25), (50, 18), (35, 10), (20, 5))
# Level: (at least this score, label, text colour, bar colour).
_LEVELS = (
    (80, "Very Strong", "bold green", "green"),
    (60, "Strong", "green", "green"),
    (40, "Moderate", "yellow", "yellow"),
    (20, "Weak", "red", "red"),
    (0, "Very Weak", "bold red", "red"),
)


def _length_points(length: int) -> Tuple[int, Optional[str]]:
    """Points for the length, and advice when it is too short."""
    for limit, points, advice in _LENGTH_TIERS:
        if length < limit:
            return points, advice
    return _LENGTH_MAX_POINTS, None


def _entropy_points(entropy: float) -> int:
    """Points for the entropy, by tier."""
    return next((points for threshold, points in _ENTROPY_TIERS if entropy >= threshold), 0)


def _strength_level(score: int) -> Tuple[str, str, str]:
    """Label, text colour and bar colour for a 0-100 score."""
    return next((label, color, bar) for threshold, label, color, bar in _LEVELS if score >= threshold)


def evaluate_strength(password: str) -> Dict[str, Any]:
    """Scores a password: entropy, level and feedback."""
    score = 0
    feedback: List[str] = []
    details: Dict[str, str] = {}
    length = len(password)

    # ── Length (0-35 pts) ──
    points, advice = _length_points(length)
    score += points
    if advice:
        feedback.append(advice)
    details["Length"] = f"{length} characters"

    # ── Character variety (0-40 pts) ──
    types_present = [name for name, pattern in _CHAR_CLASSES if re.search(pattern, password)]
    variety = len(types_present)
    score += variety * 10
    details["Character Types"] = ", ".join(types_present) if types_present else "none"

    if variety < 3:
        feedback.append("Add more character types (uppercase, numbers, symbols)")

    # ── Entropy (0-25 pts) ──
    entropy = calculate_entropy(password)
    details["Entropy"] = f"{entropy:.1f} bits"

    score += _entropy_points(entropy)

    # ── Penalties ──

    # Consecutive repeated characters (aaa, 111)
    if re.search(r"(.)\1{2,}", password):
        score -= 10
        feedback.append("Avoid 3+ consecutive repeated characters")

    # Common sequences
    sequences = [
        "abcdef", "123456", "qwerty", "asdfgh", "zxcvbn",
        "abcde", "12345", "qwert",
    ]
    pw_lower = password.lower()
    for seq in sequences:
        if seq in pw_lower or seq[::-1] in pw_lower:
            score -= 15
            feedback.append("Contains predictable sequences")
            break

    # Common passwords check
    if pw_lower in COMMON_PASSWORDS:
        score = 3
        feedback = ["This is one of the most common passwords in the world — change it immediately"]

    # Only one char type and short
    if variety == 1 and length < 10:
        score -= 10
        feedback.append("Use a combination of character types")

    score = max(0, min(100, score))

    level, color, bar_color = _strength_level(score)

    if not feedback:
        feedback.append("Good password")

    return {
        "score": score,
        "level": level,
        "color": color,
        "bar_color": bar_color,
        "entropy": entropy,
        "details": details,
        "feedback": feedback,
    }


# ─── Visualization Functions ───

def display_strength(result: Dict[str, Any]) -> None:
    """Displays the strength analysis result using Rich components.
    """
    score = result["score"]
    filled = int(score / 100 * 30)
    empty = 30 - filled
    bar = f"[{result['bar_color']}]{'█' * filled}[/{result['bar_color']}][dim]{'░' * empty}[/dim]"

    console.print()
    console.print(Panel(
        f"{bar}  [{result['color']}]{score}/100 — {result['level']}[/{result['color']}]",
        title="Strength",
        border_style="cyan",
        padding=(0, 2),
    ))

    # Details table
    table = Table(show_header=False, box=None, padding=(0, 2))
    table.add_column(style="bold cyan", no_wrap=True)
    table.add_column(style="white")

    for key, val in result["details"].items():
        table.add_row(key, val)

    console.print(table)

    # Recommendations / Feedback
    if result["feedback"]:
        console.print()
        for tip in result["feedback"]:
            icon = "+" if "Good" in tip else "!"
            style = "green" if "Good" in tip else "yellow"
            console.print(f"  [{style}][{icon}][/{style}] {tip}")
    console.print()


def display_passwords(passwords: List[str], title: str = "Generated Passwords") -> None:
    """Displays a list of generated passwords along with their strength evaluation.
    """
    table = Table(title=title, title_style="bold magenta", border_style="cyan")
    table.add_column("#", style="dim", width=3)
    table.add_column("Password", style="bold white")
    table.add_column("Strength", justify="center")
    table.add_column("Entropy", justify="right", style="dim")

    for i, pwd in enumerate(passwords, 1):
        result = evaluate_strength(pwd)
        label = f"[{result['color']}]{result['level']}[/{result['color']}]"
        # A Text so markup never touches it: symbols include "[" and "]", and
        # "ab[d]cd" would otherwise print as "abcd", a password that is not yours.
        table.add_row(str(i), Text(pwd), label, f"{result['entropy']:.0f} bits")

    console.print()
    console.print(table)
    console.print()


# ─── Public Entry Points ───

def run_generate_password(
    length: int = 16,
    use_uppercase: bool = True,
    use_lowercase: bool = True,
    use_digits: bool = True,
    use_special: bool = True,
    exclude_ambiguous: bool = False,
    count: int = 5,
) -> bool:
    """Generates and displays multiple secure passwords.
    """
    passwords = []
    for _ in range(count):
        pwd = generate_password(
            length=length,
            use_uppercase=use_uppercase,
            use_lowercase=use_lowercase,
            use_digits=use_digits,
            use_special=use_special,
            exclude_ambiguous=exclude_ambiguous,
        )
        if pwd:
            passwords.append(pwd)

    if passwords:
        display_passwords(passwords, title=f"Passwords ({length} chars)")
        print_success(f"{len(passwords)} passwords generated.")
        return True
    return False


def run_generate_passphrase(
    num_words: int = 4,
    separator: str = "-",
    capitalize: bool = True,
    add_number: bool = True,
    add_special: bool = False,
    count: int = 5,
) -> bool:
    """Generates and displays multiple memorable passphrases.
    """
    phrases = []
    for _ in range(count):
        phrase = generate_passphrase(
            num_words=num_words,
            separator=separator,
            capitalize=capitalize,
            add_number=add_number,
            add_special=add_special,
        )
        phrases.append(phrase)

    if phrases:
        display_passwords(phrases, title=f"Passphrases ({num_words} words)")
        bits = num_words * math.log2(len(WORD_LIST))
        console.print(f"  [dim]Words in dictionary: {len(WORD_LIST)} | Base entropy: ~{bits:.0f} bits[/dim]\n")
        print_success(f"{len(phrases)} passphrases generated.")
        return True
    return False


def run_evaluate_strength(password: str, check_breach: bool = True) -> bool:
    """Evaluates and displays the strength of a password, optionally checking HIBP.
    """
    if not password:
        print_error("No password provided.")
        return False

    result = evaluate_strength(password)
    display_strength(result)

    if check_breach:
        console.print("[dim]🔍 Querying HaveIBeenPwned (k-anonymity, your password is not sent)…[/dim]")
        count = check_pwned(password)
        if count is None:
            print_warning("Could not check HaveIBeenPwned (no connection or request error).")
        elif count == 0:
            print_success("✓ Does not appear in known data breaches.")
        else:
            print_error(
                f"⚠ Appeared in {count:,} data breaches. Do not use this password!"
            )
    return True


def run_copy_password(password: str) -> bool:
    """Copies a password to the system clipboard.
    """
    if copy_to_clipboard(password):
        print_success("Password copied to clipboard.")
        return True
    else:
        print_warning(
            "Could not copy to clipboard (ensure 'termux-api', 'xclip', 'wl-copy', 'pbcopy' or 'clip' is installed)."
        )
    return False


def main() -> None:
    """CLI entry point for the Password Manager.

    Offers the same four actions as the menu screen: generate, passphrase,
    check (strength plus the HIBP lookup) and copy.
    """
    parser = ArgumentParser(
        description="Generate passwords or passphrases and score their strength."
    )
    sub = parser.add_subparsers(dest="action", required=True)

    gen = sub.add_parser("generate", help="Random character passwords.")
    gen.add_argument("-l", "--length", type=int_range(4), default=16)
    gen.add_argument("-n", "--count", type=int_range(1), default=5)
    gen.add_argument("--no-upper", action="store_true", help="Leave out A-Z.")
    gen.add_argument("--no-digits", action="store_true", help="Leave out 0-9.")
    gen.add_argument("--no-special", action="store_true", help="Leave out symbols.")
    gen.add_argument("--no-ambiguous", action="store_true",
                     help="Leave out characters that read alike (l, 1, O, 0).")

    phrase = sub.add_parser("passphrase", help="Word-based passphrases.")
    phrase.add_argument("-w", "--words", type=int_range(1), default=4)
    phrase.add_argument("-n", "--count", type=int_range(1), default=5)
    phrase.add_argument("-s", "--separator", default="-")
    phrase.add_argument("--no-capitalize", action="store_true")
    phrase.add_argument("--no-number", action="store_true")
    phrase.add_argument("--special", action="store_true", help="Append a symbol.")

    check = sub.add_parser("check", help="Score a password and look it up in HIBP.")
    check.add_argument("password", nargs="?", help="Password to check (prompted hidden if omitted).")
    check.add_argument("--offline", action="store_true",
                       help="Skip the HaveIBeenPwned lookup.")

    copy = sub.add_parser("copy", help="Put a password on the clipboard.")
    copy.add_argument("password", nargs="?", help="Password to copy (prompted hidden if omitted).")

    args = parser.parse_args()

    try:
        if args.action == "generate":
            result = run_generate_password(
                length=args.length,
                use_uppercase=not args.no_upper,
                use_digits=not args.no_digits,
                use_special=not args.no_special,
                exclude_ambiguous=args.no_ambiguous,
                count=args.count,
            )
        elif args.action == "passphrase":
            result = run_generate_passphrase(
                num_words=args.words,
                separator=args.separator,
                capitalize=not args.no_capitalize,
                add_number=not args.no_number,
                add_special=args.special,
                count=args.count,
            )
        elif args.action == "check":
            import getpass
            pw = args.password if args.password is not None else getpass.getpass("Password to check: ")
            result = run_evaluate_strength(pw, check_breach=not args.offline)
        else:
            import getpass
            pw = args.password if args.password is not None else getpass.getpass("Password to copy: ")
            result = run_copy_password(pw)
    except KeyboardInterrupt:
        raise SystemExit(130)
    raise SystemExit(exit_code(result))


if __name__ == "__main__":
    main()
