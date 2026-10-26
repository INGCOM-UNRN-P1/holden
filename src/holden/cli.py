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
from holden.core.generator import PLANTILLAS_MOCKS, FuncionNoSoportada, generar_conjunto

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
    funciones: List[str] = typer.Argument(..., help="Funciones a mockear (ej: 'malloc', 'fopen fwrite', 'rand'). Van en un solo archivo con holden_reset()."),
    output: Optional[Path] = typer.Option(None, "--output", "-o", help="Archivo de destino donde escribir el código C del mock."),
    fail_at: int = typer.Option(1, "--fail-at", "-n", help="Número de invocación en la que inyectar el fallo (retornar NULL, 0 o EOF)."),
    seed: int = typer.Option(42, "--seed", "-s", help="Semilla fija de rand(): srand() del programa se ignora."),
    errno_simulado: Optional[str] = typer.Option(None, "--errno", "-e", help="Causa del fallo de archivos: ENOENT, EACCES, ENOSPC (disco lleno), EIO…"),
    json_output: bool = typer.Option(False, "--json", help="Salida estructurada en JSON."),
) -> None:
    """Genera un archivo C con la implementación del mock y wrapper de la función."""
    try:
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
    console.print("[dim]Entre tests: holden_reset() vuelve todos los mocks al estado del archivo (contadores, "
                  "fallos programados y semilla); holden_fallar_en_<función>(n) cambia en qué llamada falla.[/dim]")


def _pares(valores: Optional[List[str]], opcion: str) -> dict:
    pares = {}
    for valor in valores or []:
        clave, igual, dato = valor.partition("=")
        if not igual or not clave or not dato:
            raise typer.BadParameter(f"se escribe función=valor (por ejemplo malloc=2), no «{valor}»", param_hint=opcion)
        pares[clave.strip().lower()] = dato.strip()
    return pares


@app.command("run")
def run_cmd(
    binario: Path = typer.Argument(..., exists=True, dir_okay=False, help="Programa ya compilado (por ejemplo, el de una entrega)."),
    argumentos: Optional[List[str]] = typer.Argument(None, help="Argumentos del programa (después de --)."),
    fallar: Optional[List[str]] = typer.Option(None, "--fallar", "-f", help="función=n: la llamada n a la función (y las siguientes) falla. malloc, fopen, fread, fwrite o fclose; se repite."),
    errno_simulado: Optional[List[str]] = typer.Option(None, "--errno", "-e", help="función=ERRNO: la causa que queda en errno (fopen=EACCES, fwrite=ENOSPC…)."),
    semilla: Optional[int] = typer.Option(None, "--semilla", "--seed", "-s", help="rand() con semilla fija (srand del programa se ignora)."),
    entrada: Optional[Path] = typer.Option(None, "--stdin", "-i", exists=True, dir_okay=False, help="Archivo para la entrada estándar del programa."),
    timeout: float = typer.Option(10.0, "--timeout", "-t", help="Segundos antes de cortar el programa."),
    json_output: bool = typer.Option(False, "--json", help="Resultado estructurado en JSON (para dredd)."),
) -> None:
    """Corre un binario con fallos inyectados por LD_PRELOAD, sin recompilarlo ni tocar sus fuentes.

    La misma semántica que los mocks de `generate` y que P1_FALLAR_EN: falla desde la llamada n, con
    la causa en errno. Sale con 0 si el programa terminó sin caerse (cualquier código de salida), 1 si
    se cayó por una señal o no terminó a tiempo, y 2 si no se pudo correr. Sólo Linux.
    """
    import os
    import signal
    import subprocess
    import tempfile

    from holden.core.preload import PreloadNoDisponible, biblioteca_preload, entorno_de_fallos, leer_informe

    try:
        fallos = {f: int(n) for f, n in _pares(fallar, "--fallar").items()}
    except ValueError as exc:
        raise typer.BadParameter("la llamada tiene que ser un número entero", param_hint="--fallar") from exc
    try:
        variables = entorno_de_fallos(fallos, _pares(errno_simulado, "--errno"), semilla)
        biblioteca = biblioteca_preload()
    except (ValueError, PreloadNoDisponible) as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=2) from exc

    with tempfile.TemporaryDirectory(prefix="holden-") as tmp:
        informe = Path(tmp) / "informe.txt"
        entorno = {**os.environ, **variables, "LD_PRELOAD": str(biblioteca), "HOLDEN_INFORME": str(informe)}
        comando = [str(binario.resolve()), *(argumentos or [])]
        try:
            with (entrada.open("rb") if entrada else open(os.devnull, "rb")) as stdin:
                res = subprocess.run(comando, stdin=stdin, capture_output=True, timeout=timeout, env=entorno)
            codigo, sin_terminar = res.returncode, False
            salida, error = res.stdout, res.stderr
        except subprocess.TimeoutExpired as exc:
            codigo, sin_terminar = None, True
            salida, error = exc.stdout or b"", exc.stderr or b""
        except OSError as exc:
            err_console.print(f"[bold red]Error:[/bold red] no se pudo ejecutar {binario}: {exc}")
            raise typer.Exit(code=2) from exc
        inyectados, totales = leer_informe(informe)
        inyectados = inyectados[:50]  # «desde la llamada n» falla todas las siguientes: alcanza con las primeras

    senal = signal.Signals(-codigo).name if codigo is not None and codigo < 0 else None
    resistio = not sin_terminar and senal is None
    resultado = {
        "schema_version": "1.0.0",
        "binario": str(binario),
        "fallos_pedidos": fallos,
        "fallos_inyectados": inyectados,
        "llamadas": totales,
        "codigo_salida": codigo if codigo is None or codigo >= 0 else None,
        "senal": senal,
        "sin_terminar": sin_terminar,
        "resistio": resistio,
        "salida": salida.decode("utf-8", "replace")[-4000:],
        "error": error.decode("utf-8", "replace")[-4000:],
    }
    if json_output:
        print(json.dumps(resultado, indent=2, ensure_ascii=False))
        raise typer.Exit(code=0 if resistio else 1)

    if not inyectados and fallos:
        console.print("[yellow]· El programa no llegó a la llamada pedida: no se inyectó ningún fallo.[/yellow]")
    for f in inyectados:
        console.print(f"[cyan]· Falló {f['funcion']} (llamada {f['llamada']}).[/cyan]")
    if sin_terminar:
        console.print(f"[bold red]✗ El programa no terminó en {timeout:g} s.[/bold red]")
    elif senal:
        console.print(f"[bold red]✗ El programa se cayó ({senal}) con el fallo inyectado: no maneja el error.[/bold red]")
    else:
        console.print(f"[bold green]✓ El programa terminó sin caerse (código {codigo}).[/bold green]")
    raise typer.Exit(code=0 if resistio else 1)


@app.command("preload")
def preload_cmd(
    output: Optional[Path] = typer.Option(None, "--output", "-o", help="Dónde dejar la biblioteca (por defecto, la caché de holden)."),
) -> None:
    """Compila la biblioteca de interposición y muestra cómo usarla a mano con LD_PRELOAD."""
    from holden.core.preload import PreloadNoDisponible, biblioteca_preload

    try:
        biblioteca = biblioteca_preload(output)
    except PreloadNoDisponible as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(code=2) from exc
    print(biblioteca)
    err_console.print(f"[dim]Uso: HOLDEN_FALLAR_EN_MALLOC=2 HOLDEN_ERRNO_FOPEN=EACCES HOLDEN_SEMILLA=7 "
                      f"HOLDEN_INFORME=informe.txt LD_PRELOAD={biblioteca} ./programa[/dim]")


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
