"""Shared command-line conventions.

Tools do not all spell equivalent options the same way (``--out`` versus
``--output``, and a few are declared in Spanish, like the renamer's
``--aplicar``). ``ArgumentParser`` below registers each option under the
spelling the tool declares plus its English and Spanish aliases, so a script
can use whichever one it expects with any tool.
"""

from __future__ import annotations

import argparse
from typing import Any, Callable, Iterable, List, Optional


# Aliases apply to options only. Positional arguments and subcommand names
# are never aliased, so one can never be read as the other.
_OPTION_ALIASES: dict[str, tuple[str, ...]] = {
    "--out": ("--output", "--salida"),
    "--output": ("--out", "--salida"),
    "--dest": ("--destination", "--destino"),
    "--export": ("--exportar",),
    "--key": ("--api-key", "--clave"),
    "--provider": ("--proveedor",),
    "--model": ("--modelo",),
    "--apply": ("--aplicar",),
    "--delete": ("--borrar", "--eliminar"),
    "--exclude": ("--excluir",),
    "--hidden": ("--ocultos",),
    "--overwrite": ("--sobrescribir",),
    "--format": ("--formato",),
    "--quality": ("--calidad",),
    "--timeout": ("--tiempo-espera",),
    "--interval": ("--intervalo",),
    "--recursive": ("--recursivo",),
    "--no-recursive": ("--no-recursivo", "--sin-recursivo"),
    "--lang": ("--language", "--idioma"),
    "--language": ("--lang", "--idioma"),
    "--password": ("--contrasena", "--contraseña"),
    "--password-file": ("--archivo-contrasena", "--archivo-contraseña"),
    "--out-dir": ("--output-dir", "--directorio-salida"),
    "--from-pdf": ("--desde-pdf",),
    "--dpi": ("--resolucion",),
    "--show-unknown": ("--mostrar-desconocidos",),
    "--case-sensitive": ("--sensible-mayusculas",),
    "--regex": ("--expresion-regular",),
    "--keywords": ("--palabras-clave",),
    "--mode": ("--modo",),
    "--playlist": ("--lista",),
    "--media": ("--contenido",),
    "--limit": ("--limite", "--límite"),
    "--browser": ("--navegador",),
    "--no-resume": ("--no-reanudar", "--sin-reanudar"),
    "--page-size": ("--tamano-pagina", "--tamaño-pagina"),
    "--no-libreoffice": ("--sin-libreoffice",),
    "--exact": ("--exacto",),
    "--op": ("--operation", "--operacion", "--operación"),
    "--max-size": ("--max-size-px", "--tamano-maximo", "--tamaño-maximo"),
    "--scale": ("--escala",),
    "--position": ("--posicion", "--posición"),
    "--opacity": ("--opacidad",),
    "--pattern": ("--patron", "--patrón"),
    "--date-format": ("--formato-fecha",),
    "--keep-name": ("--conservar-nombre",),
    "--old-text": ("--texto-antiguo",),
    "--new-text": ("--texto-nuevo",),
    "--continue-sequence": ("--continuar-secuencia",),
    "--restart-sequence": ("--reiniciar-secuencia",),
    "--no-md5": ("--sin-md5",),
    "--seconds": ("--segundos",),
    "--all": ("--todos",),
    "--text": ("--texto",),
    "--no-images": ("--sin-imagenes", "--sin-imágenes"),
    "--save": ("--guardar",),
    "--no-junk": ("--sin-basura",),
    "--no-large": ("--sin-grandes",),
    "--no-old": ("--sin-antiguos",),
    "--large": ("--grandes",),
    "--old": ("--antiguos",),
    "--threshold": ("--umbral",),
    "--algorithm": ("--algoritmo",),
    "--ext": ("--extension", "--extensión"),
    "--clean-exif": ("--limpiar-exif",),
    "--count": ("--cantidad",),
    "--example": ("--ejemplo",),
    "--extra": ("--extras",),
    "--length": ("--longitud",),
    "--manifest": ("--manifiesto",),
    "--markdown": ("--marcado",),
    "--pages": ("--paginas", "--páginas"),
    "--remove-originals": ("--eliminar-originales",),
    "--shred": ("--triturar",),
    "--special": ("--especial",),
    "--spectrograms": ("--espectrogramas",),
    "--words": ("--palabras",),
    "--no-upper": ("--sin-mayusculas", "--sin-mayúsculas"),
    "--no-digits": ("--sin-digitos", "--sin-dígitos"),
    "--no-special": ("--sin-especiales",),
    "--no-ambiguous": ("--sin-ambiguos",),
    "--no-capitalize": ("--sin-mayuscula-inicial",),
    "--no-number": ("--sin-numero", "--sin-número"),
    "--separator": ("--separador",),
    "--offline": ("--sin-conexion", "--sin-conexión"),
    "--aplicar": ("--apply",),
    "--historial": ("--history",),
    "--now": ("--ahora",),
    "--yes": ("--si", "--sí"),
    "--dir": ("--directory", "--directorio"),
    "--undo": ("--deshacer",),
    "--base-url": ("--url-base",),
    "--workers": ("--hilos", "--trabajadores"),
    "--config": ("--configuracion", "--configuración"),
    "--preview": ("--vista-previa", "--previsualizar"),
}


def _with_aliases(option_strings: Iterable[str]) -> List[str]:
    """The given spellings of an option plus every alias they have."""
    expanded = list(option_strings)
    known = set(expanded)
    for option in list(expanded):
        aliases = list(_OPTION_ALIASES.get(option, ()))
        # The table is keyed by the English spelling, so a tool that declares
        # the Spanish one (renamer's --aplicar) is matched by value instead.
        aliases.extend(
            canonical
            for canonical, names in _OPTION_ALIASES.items()
            if option in names
        )
        for alias in aliases:
            if alias not in known:
                expanded.append(alias)
                known.add(alias)
    return expanded


class ArgumentParser(argparse.ArgumentParser):
    """Argument parser that registers compatible bilingual option aliases."""

    def add_argument(self, *option_strings: str, **kwargs: Any) -> argparse.Action:
        """Registers the option under the given spellings and all their aliases."""
        return super().add_argument(*_with_aliases(option_strings), **kwargs)

    def add_mutually_exclusive_group(self, **kwargs: Any) -> Any:
        # A group has its own add_argument, which never passes through the
        # override above, so options declared on one would lose their aliases.
        """A mutually exclusive group whose options also get their aliases."""
        group = super().add_mutually_exclusive_group(**kwargs)
        add_argument = group.add_argument

        def add_with_aliases(*option_strings: str, **options: Any) -> argparse.Action:
            """Adds an option to the group with its aliases."""
            return add_argument(*_with_aliases(option_strings), **options)

        group.add_argument = add_with_aliases  # type: ignore[method-assign,assignment]
        return group

    def add_argument_group(self, *args: Any, **kwargs: Any) -> Any:
        """An argument group whose options also get bilingual aliases."""
        group = super().add_argument_group(*args, **kwargs)
        add_argument = group.add_argument

        def add_with_aliases(*option_strings: str, **options: Any) -> argparse.Action:
            """Adds an option to the group with its aliases."""
            return add_argument(*_with_aliases(option_strings), **options)

        group.add_argument = add_with_aliases  # type: ignore[method-assign,assignment]
        return group


def int_range(
    minimum: Optional[int] = None,
    maximum: Optional[int] = None,
) -> Callable[[str], int]:
    """An argparse `type=` for a whole number within bounds.

    An out-of-range value is a usage error, exit code 2, instead of something
    each tool has to survive further down: without the check, `--interval -1`
    would run one full round of the monitor before failing in time.sleep.
    """
    def parse(text: str) -> int:
        """Parses a whole number and checks that it is within the range."""
        try:
            value = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"'{text}' is not a whole number") from None
        if minimum is not None and value < minimum:
            raise argparse.ArgumentTypeError(f"must be at least {minimum}, got {value}")
        if maximum is not None and value > maximum:
            raise argparse.ArgumentTypeError(f"must be at most {maximum}, got {value}")
        return value
    return parse


def exit_code(result: Any) -> int:
    """Convert a tool operation result to the common success/error contract."""
    from automation_tools.core.result import ToolResult, record_result

    if isinstance(result, ToolResult):
        record_result(result)
        return result.exit_code
    if isinstance(result, int) and not isinstance(result, bool):
        return result
    return 0 if result is not False else 1


def run_cli(fn: Callable[[], Any]) -> None:
    """Executes a tool's CLI body with uniform .env loading and Ctrl+C handling."""
    from automation_tools.core.config import load_environment

    load_environment()
    try:
        result = fn()
    except KeyboardInterrupt:
        raise SystemExit(130) from None
    raise SystemExit(exit_code(result))


__all__ = ["ArgumentParser", "exit_code", "int_range", "run_cli"]
