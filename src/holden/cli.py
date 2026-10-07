"""CLI de HOLDEN — Generador de mocks e inyección de fallos en C."""

from __future__ import annotations

import json
from pathlib import Path
from typing import List, Optional

import typer
from yutani.cli import crear_app
from rich.console import Console
from rich.panel import Panel
from rich.syntax import Syntax
from rich.table import Table

from holden import __version__
from holden.core.generator import PLANTILLAS_MOCKS, FuncionNoSoportada, generar_conjunto, generar_mock

console = Console()
err_console = Console(stderr=True)

# Contrato de línea de comandos del ecosistema (-h/--help, --version/-v, errores de datos como
# mensajes) y textos de Typer en español, desde yutani (N-ECO-14).
app = crear_app(
    "holden",
    __version__,
    "💉 HOLDEN — Generador de mocks e inyección controlada de fallos en funciones C (malloc, fopen, etc.).",
    add_completion=True,
)


@app.command("generate")
def generate_cmd(
    funciones: List[str] = typer.Argument(..., help="Funciones a mockear (ej: 'malloc', 'fopen fwrite', 'rand'). Varias van en un solo archivo con holden_reset()."),
    output: Optional[Path] = typer.Option(None, "--output", "-o", help="Archivo de destino donde escribir el código C del mock."),
    fail_at: int = typer.Option(1, "--fail-at", "-n", help="Número de invocación en la que inyectar el fallo (retornar NULL, 0 o EOF)."),
    seed: int = typer.Option(42, "--seed", "-s", help="Semilla fija de rand(): srand() del programa se ignora."),
    errno_simulado: Optional[str] = typer.Option(None, "--errno", "-e", help="Causa del fallo de archivos: ENOENT, EACCES, ENOSPC (disco lleno), EIO…"),
    json_output: bool = typer.Option(False, "--json", help="Salida estructurada en JSON."),
) -> None:
    """Genera un archivo C con la implementación del mock y wrapper de la función."""
    try:
        if len(funciones) == 1:
            mock = generar_mock(funciones[0], fail_at=fail_at, seed=seed, errno=errno_simulado)
        else:
            mock = generar_conjunto(funciones, fail_at=fail_at, seed=seed, errno=errno_simulado)
    except FuncionNoSoportada as exc:
        if json_output:
            print(json.dumps({"ok": False, "error": str(exc), "soportadas": sorted(PLANTILLAS_MOCKS)}, ensure_ascii=False))
        else:
            err_console.print(f"[bold red]{exc}[/bold red]")
        raise typer.Exit(code=2) from exc

    if output:
        output.write_text(mock.codigo_c, encoding="utf-8")

    if json_output:
        print(json.dumps(mock.to_dict(), indent=2, ensure_ascii=False))
        raise typer.Exit(code=0)

    flags = " ".join(mock.flags_enlace)
    if output:
        console.print(f"[green]✓ Mock generado exitosamente en {output}[/green]")
        console.print(f"[dim]Para compilar con GCC, agregá: '{flags}' y vinculá '{output.name}'.[/dim]")
    else:
        console.print(Panel(
            Syntax(mock.codigo_c, "c", theme="monokai", line_numbers=True),
            title=f"Mock para {mock.funcion_objetivo} · enlazar con {flags}",
            border_style="cyan",
        ))
    console.print("[dim]Entre tests: holden_reset_<función>() vuelve el contador a cero (holden_reset() si "
                  "generaste varias) y holden_fallar_en_<función>(n) cambia en qué llamada falla.[/dim]")


@app.command("list")
def list_cmd(
    json_output: bool = typer.Option(False, "--json", help="Salida estructurada en JSON."),
) -> None:
    """Lista las funciones con soporte de mocks preconfigurados."""
    inventario = [
        ("malloc", "Fallo forzado NULL", "Verifica si el alumno chequea retornos de memoria"),
        ("fopen", "Fallo forzado NULL + errno", "Verifica chequeo de existencia y permisos de archivos"),
        ("fread", "Fallo forzado 0 + errno", "Verifica que se controle el valor de retorno de cada lectura"),
        ("fwrite", "Fallo forzado 0 + errno (ENOSPC)", "Simula disco lleno al escribir"),
        ("fclose", "Fallo forzado EOF + errno", "Verifica que se controle el cierre (vaciado del búfer)"),
        ("rand", "Semilla fija determinista (rand y srand)", "Reproducibilidad exacta en tests de azar"),
    ]
    if json_output:
        print(json.dumps(
            {"funciones": [{"funcion": f, "estrategia": e, "uso": u} for f, e, u in inventario]},
            indent=2, ensure_ascii=False,
        ))
        return

    tabla = Table(title="Funciones Disponibles para Mocks en HOLDEN")
    tabla.add_column("Función", style="bold cyan")
    tabla.add_column("Estrategia")
    tabla.add_column("Uso Pedagógico")
    for fila in inventario:
        tabla.add_row(*fila)

    console.print(tabla)


@app.command("doctor")
def doctor_cmd(
    json_output: bool = typer.Option(False, "--json", help="Emitir diagnóstico en formato JSON estructurado."),
) -> None:
    """Verifica el estado del entorno de HOLDEN (Python, GCC)."""
    import shutil
    import sys
    diagnostico = []

    py_ok = sys.version_info >= (3, 10)
    diagnostico.append({
        "componente": "Python Runtime",
        "estado": "OK" if py_ok else "ERROR",
        "requerido": True,
        "detalle": f"Python {sys.version.split()[0]}",
    })

    gcc_path = shutil.which("gcc")
    diagnostico.append({
        "componente": "Compilador GCC",
        "estado": "OK" if gcc_path else "ERROR",
        "requerido": True,
        "detalle": gcc_path or "No encontrado (requerido para vincular con -Wl,--wrap)",
    })

    todo_ok = py_ok and bool(gcc_path)

    if json_output:
        payload = {
            "schema_version": "1.0.0",
            "herramienta": "holden",
            "ok": todo_ok,
            "componentes": diagnostico,
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        raise typer.Exit(code=0 if todo_ok else 1)

    tabla = Table(title="🏥 Diagnóstico del Entorno HOLDEN (doctor)", border_style="cyan")
    tabla.add_column("Componente", style="bold white")
    tabla.add_column("Estado", justify="center")
    tabla.add_column("Detalle")

    for c in diagnostico:
        color = "bold green" if c["estado"] == "OK" else "bold red"
        simbolo = "✓" if c["estado"] == "OK" else "✗"
        tabla.add_row(str(c["componente"]), f"[{color}]{simbolo} {c['estado']}[/{color}]", str(c["detalle"]))

    console.print(tabla)
    if not todo_ok:
        console.print("\n[bold red]Instalá gcc (`sudo apt install gcc` o equivalente).[/bold red]")
        raise typer.Exit(code=1)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
