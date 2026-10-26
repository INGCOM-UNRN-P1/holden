"""Fallos en un binario ya compilado, sin recompilar: interposición por LD_PRELOAD (Ola 22, QoL #488).

Los mocks de `holden generate` se enlazan con `-Wl,--wrap`, así que hace falta el fuente y recompilar.
Para un binario entregado (lo que corrige dredd), `holden run` precarga una biblioteca con las mismas
funciones y la misma semántica que esos mocks —falla desde la llamada n, deja en errno la causa
elegida, rand() con semilla fija— configurada por variables de entorno:

    HOLDEN_FALLAR_EN_MALLOC=2   la segunda llamada a malloc (y las siguientes) devuelve NULL
    HOLDEN_ERRNO_FOPEN=EACCES   causa que queda en errno cuando falla fopen
    HOLDEN_SEMILLA=7            rand() siempre con la misma secuencia; srand() se ignora
    HOLDEN_INFORME=ruta         al terminar, cuántas llamadas y cuántos fallos hubo de cada función

Diferencia con vasquez: vasquez corre campañas de escenarios y evalúa la robustez con su informe;
holden ofrece el mecanismo mínimo y determinista que reproduce, sobre un binario, lo mismo que
`P1_FALLAR_EN` en una prueba. Sólo Linux (glibc): en Windows y macOS quedan los mocks con --wrap.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

from holden.core.generator import ERRNO_POR_DEFECTO, ERRNOS_VALIDOS

FUNCIONES_PRELOAD = ("malloc", "fopen", "fread", "fwrite", "fclose", "rand")

_CABECERA = r"""#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

/* Biblioteca de interposición generada por HOLDEN (holden run). */
extern void *__libc_malloc(size_t size); /* dlsym puede reservar memoria: malloc va directo a glibc */

static int holden_entero(const char *nombre, int defecto) {
    const char *valor = getenv(nombre);
    return valor && *valor ? atoi(valor) : defecto;
}

static int holden_errno(const char *nombre, int defecto) {
    const char *valor = getenv(nombre);
    if (!valor) return defecto;
    if (!strcmp(valor, "ENOENT")) return ENOENT;
    if (!strcmp(valor, "EACCES")) return EACCES;
    if (!strcmp(valor, "ENOSPC")) return ENOSPC;
    if (!strcmp(valor, "EIO")) return EIO;
    if (!strcmp(valor, "EMFILE")) return EMFILE;
    if (!strcmp(valor, "EROFS")) return EROFS;
    if (!strcmp(valor, "EISDIR")) return EISDIR;
    return defecto;
}

/* Cada fallo inyectado se anota al momento («fallo malloc 2»): si el programa se cae después, el
 * destructor con los totales no llega a correr, pero queda qué falló y en qué llamada. */
static void holden_anotar(const char *texto) {
    const char *ruta = getenv("HOLDEN_INFORME");
    if (!ruta) return;
    int fd = open(ruta, O_WRONLY | O_CREAT | O_APPEND, 0644);
    if (fd < 0) return;
    if (write(fd, texto, strlen(texto)) < 0) { /* sin informe: el fallo igual se inyectó */ }
    close(fd);
}

#define HOLDEN_ESTADO(f, F) \
    static int holden_##f##_llamadas = 0, holden_##f##_fallos = 0, holden_##f##_fallar_en = -1; \
    static int holden_##f##_falla(void) { \
        if (holden_##f##_fallar_en < 0) holden_##f##_fallar_en = holden_entero("HOLDEN_FALLAR_EN_" #F, 0); \
        holden_##f##_llamadas++; \
        if (holden_##f##_fallar_en > 0 && holden_##f##_llamadas >= holden_##f##_fallar_en) { \
            char texto[64]; \
            holden_##f##_fallos++; \
            snprintf(texto, sizeof texto, "fallo %s %d\n", #f, holden_##f##_llamadas); \
            holden_anotar(texto); \
            return 1; \
        } \
        return 0; \
    }
"""

_FUNCIONES = {
    "malloc": r"""
HOLDEN_ESTADO(malloc, MALLOC)
void *malloc(size_t size) {
    if (holden_malloc_falla()) {
        errno = ENOMEM;
        return NULL;
    }
    return __libc_malloc(size);
}
""",
    "fopen": r"""
HOLDEN_ESTADO(fopen, FOPEN)
FILE *fopen(const char *ruta, const char *modo) {
    static FILE *(*real)(const char *, const char *) = NULL;
    if (!real) real = (FILE *(*)(const char *, const char *))dlsym(RTLD_NEXT, "fopen");
    if (holden_fopen_falla()) {
        errno = holden_errno("HOLDEN_ERRNO_FOPEN", {errno_fopen});
        return NULL;
    }
    return real(ruta, modo);
}
""",
    "fread": r"""
HOLDEN_ESTADO(fread, FREAD)
size_t fread(void *ptr, size_t tam, size_t n, FILE *f) {
    static size_t (*real)(void *, size_t, size_t, FILE *) = NULL;
    if (!real) real = (size_t (*)(void *, size_t, size_t, FILE *))dlsym(RTLD_NEXT, "fread");
    if (holden_fread_falla()) {
        errno = holden_errno("HOLDEN_ERRNO_FREAD", {errno_fread});
        return 0;
    }
    return real(ptr, tam, n, f);
}
""",
    "fwrite": r"""
HOLDEN_ESTADO(fwrite, FWRITE)
size_t fwrite(const void *ptr, size_t tam, size_t n, FILE *f) {
    static size_t (*real)(const void *, size_t, size_t, FILE *) = NULL;
    if (!real) real = (size_t (*)(const void *, size_t, size_t, FILE *))dlsym(RTLD_NEXT, "fwrite");
    if (holden_fwrite_falla()) {
        errno = holden_errno("HOLDEN_ERRNO_FWRITE", {errno_fwrite});
        return 0;
    }
    return real(ptr, tam, n, f);
}
""",
    "fclose": r"""
HOLDEN_ESTADO(fclose, FCLOSE)
int fclose(FILE *f) {
    static int (*real)(FILE *) = NULL;
    if (!real) real = (int (*)(FILE *))dlsym(RTLD_NEXT, "fclose");
    int resultado = real(f); /* se cierra igual: el FILE no queda abierto */
    if (holden_fclose_falla()) {
        errno = holden_errno("HOLDEN_ERRNO_FCLOSE", {errno_fclose});
        return EOF;
    }
    return resultado;
}
""",
    "rand": r"""
static int holden_rand_llamadas = 0, holden_rand_fallos = 0;
static int holden_semilla_lista = 0, holden_con_semilla = 0;
static unsigned int holden_semilla_inicial = 0, holden_semilla = 0;
static void holden_leer_semilla(void) {
    if (holden_semilla_lista) return;
    holden_semilla_lista = 1;
    const char *valor = getenv("HOLDEN_SEMILLA");
    if (valor && *valor) {
        holden_con_semilla = 1;
        holden_semilla = holden_semilla_inicial = (unsigned int)strtoul(valor, NULL, 10);
    }
}
int rand(void) {
    static int (*real)(void) = NULL;
    holden_leer_semilla();
    holden_rand_llamadas++;
    if (!holden_con_semilla) {
        if (!real) real = (int (*)(void))dlsym(RTLD_NEXT, "rand");
        return real();
    }
    holden_semilla = holden_semilla * 1103515245 + 12345;
    return (unsigned int)(holden_semilla / 65536) % 32768;
}
void srand(unsigned int semilla) {
    static void (*real)(unsigned int) = NULL;
    holden_leer_semilla();
    if (!holden_con_semilla) {
        if (!real) real = (void (*)(unsigned int))dlsym(RTLD_NEXT, "srand");
        real(semilla);
        return;
    }
    holden_semilla = holden_semilla_inicial; /* la semilla del programa se ignora */
}
""",
}

_INFORME = r"""
/* Al terminar: «funcion llamadas fallos» por línea en HOLDEN_INFORME (con write, sin stdio ni malloc). */
__attribute__((destructor)) static void holden_informe(void) {
    const char *ruta = getenv("HOLDEN_INFORME");
    if (!ruta) return;
    int fd = open(ruta, O_WRONLY | O_CREAT | O_APPEND, 0644);
    if (fd < 0) return;
    char linea[96];
    int n;
{lineas}
    close(fd);
}
"""


def codigo_preload() -> str:
    errnos = {f"errno_{f}": ERRNO_POR_DEFECTO[f] for f in ("fopen", "fread", "fwrite", "fclose")}
    cuerpo = "".join(_FUNCIONES[f].replace("{errno_" + f + "}", errnos.get(f"errno_{f}", "EIO"))
                     for f in FUNCIONES_PRELOAD)
    lineas = "\n".join(
        f'    n = snprintf(linea, sizeof linea, "{f} %d %d\\n", holden_{f}_llamadas, holden_{f}_fallos);\n'
        f"    if (n > 0 && write(fd, linea, (size_t)n) < 0) {{ close(fd); return; }}"
        for f in FUNCIONES_PRELOAD)
    return _CABECERA + cuerpo + _INFORME.replace("{lineas}", lineas)


class PreloadNoDisponible(RuntimeError):
    """No se puede interponer por LD_PRELOAD en esta plataforma, o no compila."""


def biblioteca_preload(destino: Path | None = None) -> Path:
    """Compila la biblioteca (una vez por versión del código, en ~/.cache/holden) y devuelve su ruta."""
    if not sys.platform.startswith("linux"):
        raise PreloadNoDisponible("la interposición con LD_PRELOAD de holden es para Linux; en Windows y macOS "
                                  "usá los mocks con --wrap (holden generate) y recompilá")
    gcc = shutil.which("gcc")
    if gcc is None:
        raise PreloadNoDisponible("hace falta gcc para compilar la biblioteca de interposición")
    codigo = codigo_preload()
    if destino is None:
        cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "holden"
        destino = cache / f"libholden-{hashlib.sha256(codigo.encode()).hexdigest()[:16]}.so"
        if destino.is_file():
            return destino
    destino.parent.mkdir(parents=True, exist_ok=True)
    fuente = destino.with_suffix(".c")
    fuente.write_text(codigo, encoding="utf-8")
    res = subprocess.run([gcc, "-shared", "-fPIC", "-O2", "-o", str(destino), str(fuente), "-ldl"],
                         capture_output=True, text=True)
    fuente.unlink(missing_ok=True)
    if res.returncode != 0:
        raise PreloadNoDisponible("no compiló la biblioteca de interposición:\n" + res.stderr[-1500:])
    return destino


def entorno_de_fallos(fallar: dict[str, int], errnos: dict[str, str], semilla: int | None) -> dict[str, str]:
    """Las variables HOLDEN_* para `fallar` ({función: llamada}), `errnos` y la semilla de rand."""
    entorno = {}
    for funcion, llamada in fallar.items():
        if funcion not in FUNCIONES_PRELOAD or funcion == "rand":
            raise ValueError(f"'{funcion}' no se puede hacer fallar: usá {', '.join(FUNCIONES_PRELOAD[:-1])}")
        entorno[f"HOLDEN_FALLAR_EN_{funcion.upper()}"] = str(llamada)
    for funcion, nombre in errnos.items():
        if funcion not in ERRNO_POR_DEFECTO:
            raise ValueError(f"'{funcion}' no deja errno: sólo {', '.join(ERRNO_POR_DEFECTO)}")
        if nombre.upper() not in ERRNOS_VALIDOS:
            raise ValueError(f"errno '{nombre}' no soportado: usá {', '.join(ERRNOS_VALIDOS)}")
        entorno[f"HOLDEN_ERRNO_{funcion.upper()}"] = nombre.upper()
    if semilla is not None:
        entorno["HOLDEN_SEMILLA"] = str(semilla)
    return entorno


def leer_informe(ruta: Path) -> tuple[list[dict[str, object]], dict[str, dict[str, int]]]:
    """(fallos inyectados en orden, totales por función); sin totales si el programa no terminó normalmente."""
    fallos: list[dict[str, object]] = []
    totales: dict[str, dict[str, int]] = {}
    if not ruta.is_file():
        return fallos, totales
    for linea in ruta.read_text(encoding="utf-8", errors="replace").splitlines():
        partes = linea.split()
        if len(partes) == 3 and partes[0] == "fallo" and partes[2].isdigit():
            fallos.append({"funcion": partes[1], "llamada": int(partes[2])})
        elif len(partes) == 3 and partes[1].isdigit() and partes[2].isdigit():
            totales[partes[0]] = {"llamadas": int(partes[1]), "fallos": int(partes[2])}
    return fallos, totales
