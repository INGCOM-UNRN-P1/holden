"""Generador de código C para mocks y wrappers de inyección de fallos en HOLDEN."""

from __future__ import annotations

from typing import Dict, List, Optional

from holden.core.models import MockSpec

# Cada mock lleva, además del wrapper, `holden_reset_<f>()` y `holden_fallar_en_<f>(n)` (reprograma en
# qué llamada falla). El reset vuelve el contador a cero **y** la llamada que falla a la del archivo
# generado (QoL #488, Ola 22): si sólo ponía el contador en cero, un `holden_fallar_en_malloc(1)` de un
# test seguía armado en el siguiente y el resultado dependía del orden.
_CONTADOR = """static int __holden_{f}_calls = 0;
static const int __holden_{f}_fail_at_inicial = {fail_at};
static int __holden_{f}_fail_at = {fail_at};

void holden_reset_{f}(void) {{
    __holden_{f}_calls = 0;
    __holden_{f}_fail_at = __holden_{f}_fail_at_inicial;
}}

void holden_fallar_en_{f}(int n) {{
    __holden_{f}_fail_at = n;
    __holden_{f}_calls = 0;
}}

static int __holden_{f}_falla(void) {{
    __holden_{f}_calls++;
    return __holden_{f}_fail_at > 0 && __holden_{f}_calls >= __holden_{f}_fail_at;
}}
"""

PLANTILLAS_MOCKS: Dict[str, str] = {
    "malloc": """// Mock para malloc() generado por HOLDEN
#include <stddef.h>
#include <stdlib.h>

""" + _CONTADOR + """
void* __real_malloc(size_t size);

void* __wrap_malloc(size_t size) {{
    if (__holden_{f}_falla()) {{
        return NULL; // Inyección de fallo de memoria
    }}
    return __real_malloc(size);
}}
""",
    # QoL #495: archivos. Cada uno deja en errno la causa que se simula (`--errno`): un archivo
    # inexistente (ENOENT), permisos (EACCES), disco lleno (ENOSPC), error de E/S (EIO).
    "fopen": """// Mock para fopen() generado por HOLDEN
#include <errno.h>
#include <stdio.h>

""" + _CONTADOR + """
FILE* __real_fopen(const char* pathname, const char* mode);

FILE* __wrap_fopen(const char* pathname, const char* mode) {{
    if (__holden_{f}_falla()) {{
        errno = {errno}; // Inyección de fallo de apertura de archivo
        return NULL;
    }}
    return __real_fopen(pathname, mode);
}}
""",
    "fread": """// Mock para fread() generado por HOLDEN
#include <errno.h>
#include <stdio.h>

""" + _CONTADOR + """
size_t __real_fread(void* ptr, size_t size, size_t nmemb, FILE* stream);

size_t __wrap_fread(void* ptr, size_t size, size_t nmemb, FILE* stream) {{
    if (__holden_{f}_falla()) {{
        errno = {errno}; // Lectura fallida: no se lee ningún elemento
        return 0;
    }}
    return __real_fread(ptr, size, nmemb, stream);
}}
""",
    "fwrite": """// Mock para fwrite() generado por HOLDEN
#include <errno.h>
#include <stdio.h>

""" + _CONTADOR + """
size_t __real_fwrite(const void* ptr, size_t size, size_t nmemb, FILE* stream);

size_t __wrap_fwrite(const void* ptr, size_t size, size_t nmemb, FILE* stream) {{
    if (__holden_{f}_falla()) {{
        errno = {errno}; // Escritura fallida (por ejemplo, disco lleno): no se escribe nada
        return 0;
    }}
    return __real_fwrite(ptr, size, nmemb, stream);
}}
""",
    "fclose": """// Mock para fclose() generado por HOLDEN
#include <errno.h>
#include <stdio.h>

""" + _CONTADOR + """
int __real_fclose(FILE* stream);

int __wrap_fclose(FILE* stream) {{
    int resultado = __real_fclose(stream); // se cierra igual: el FILE no queda abierto
    if (__holden_{f}_falla()) {{
        errno = {errno}; // El vaciado del búfer al cerrar falló
        return EOF;
    }}
    return resultado;
}}
""",
    # QoL #496: rand() y srand() deterministas. srand() ignora la semilla del programa (srand(time(NULL)))
    # y vuelve a la de HOLDEN: la misma secuencia en cada corrida.
    "rand": """// Mock para rand() y srand() deterministas generado por HOLDEN
#include <stdlib.h>

static const unsigned int __holden_seed_inicial = {seed};
static unsigned int __holden_seed = {seed};

int __wrap_rand(void) {{
    __holden_seed = __holden_seed * 1103515245 + 12345;
    return (unsigned int)(__holden_seed / 65536) % 32768;
}}

void __wrap_srand(unsigned int semilla) {{
    (void)semilla; // la semilla del programa se ignora: la secuencia es siempre la misma
    __holden_seed = __holden_seed_inicial;
}}

void holden_reset_rand(void) {{
    __holden_seed = __holden_seed_inicial;
}}
""",
}

ERRNO_POR_DEFECTO = {"fopen": "ENOENT", "fread": "EIO", "fwrite": "ENOSPC", "fclose": "ENOSPC"}
ERRNOS_VALIDOS = ("ENOENT", "EACCES", "ENOSPC", "EIO", "EMFILE", "EROFS", "EISDIR")
# Funciones que reemplaza cada mock (`-Wl,--wrap=` de cada una).
ENVUELVE = {"rand": ("rand", "srand")}

# Prototipo real de cada función soportada. La cabecera genérica anterior
# (`void* __wrap_x();`) era inválida para casi todas: fopen devuelve FILE* y
# rand devuelve int.
_CONTROL = "void holden_reset_{f}(void);\nvoid holden_fallar_en_{f}(int n);\n"
CABECERAS_MOCKS: Dict[str, str] = {
    "malloc": "void* __wrap_malloc(size_t size);\nvoid* __real_malloc(size_t size);\n" + _CONTROL,
    "fopen": "FILE* __wrap_fopen(const char* pathname, const char* mode);\nFILE* __real_fopen(const char* pathname, const char* mode);\n" + _CONTROL,
    "fread": "size_t __wrap_fread(void* ptr, size_t size, size_t nmemb, FILE* stream);\n" + _CONTROL,
    "fwrite": "size_t __wrap_fwrite(const void* ptr, size_t size, size_t nmemb, FILE* stream);\n" + _CONTROL,
    "fclose": "int __wrap_fclose(FILE* stream);\n" + _CONTROL,
    "rand": "int __wrap_rand(void);\nvoid __wrap_srand(unsigned int semilla);\nvoid holden_reset_rand(void);\n",
}


class FuncionNoSoportada(ValueError):
    """Se pidió un mock para una función que HOLDEN no sabe generar."""


def flags_de_enlace(funcion: str) -> List[str]:
    return [f"-Wl,--wrap={f}" for f in ENVUELVE.get(funcion, (funcion,))]


def generar_mock(funcion: str, estrategia: str = "fail_after_n", **params) -> MockSpec:
    """Genera la especificación y código C del mock para la función solicitada."""
    fn = funcion.lower()
    fail_at = params.get("fail_at", 1)
    seed = params.get("seed", 42)
    errno = (params.get("errno") or ERRNO_POR_DEFECTO.get(fn, "EIO")).upper()

    plantilla = PLANTILLAS_MOCKS.get(fn)
    if not plantilla:
        # Antes se devolvía un "mock genérico" que era solo un comentario, con
        # exit 0 y una cabecera `void* __wrap_x();` de firma inválida: el
        # usuario no se enteraba de que no había wrapper y recién fallaba el
        # linker. No hay forma de inventar el comportamiento de una función
        # arbitraria, así que se dice.
        soportadas = ", ".join(sorted(PLANTILLAS_MOCKS))
        raise FuncionNoSoportada(
            f"HOLDEN no genera mocks para '{fn}'. Funciones soportadas: {soportadas}."
        )
    if errno not in ERRNOS_VALIDOS:
        raise FuncionNoSoportada(f"errno '{errno}' no soportado: usá {', '.join(ERRNOS_VALIDOS)}.")
    codigo = plantilla.format(f=fn, fail_at=fail_at, seed=seed, errno=errno)

    cabecera = f"// Declaraciones para mock de {fn}\n{CABECERAS_MOCKS[fn].format(f=fn)}"
    parametros = {"seed": seed} if fn == "rand" else {"fail_at": fail_at}
    if fn in ERRNO_POR_DEFECTO:
        parametros["errno"] = errno

    return MockSpec(
        funcion_objetivo=fn,
        estrategia="semilla_fija" if fn == "rand" else estrategia,
        parametros=parametros,
        cabecera_c=cabecera,
        codigo_c=codigo,
        flags_enlace=flags_de_enlace(fn),
    )


def generar_conjunto(funciones: List[str], fail_at: int = 1, seed: int = 42,
                     errno: Optional[str] = None) -> MockSpec:
    """Uno o varios mocks en un solo archivo, con `holden_reset()` que los vuelve a todos al estado
    inicial (contadores, fallos programados y semilla): lo que p1_test llama entre tests (QoL #488)."""
    mocks = [generar_mock(f, fail_at=fail_at, seed=seed, errno=errno if f.lower() in ERRNO_POR_DEFECTO else None)
             for f in dict.fromkeys(f.lower() for f in funciones)]
    resets = "\n".join(f"    holden_reset_{m.funcion_objetivo}();" for m in mocks)
    codigo = "\n".join(m.codigo_c for m in mocks) + (
        "\n// Vuelve todos los mocks al estado inicial: llamalo al principio de cada test.\n"
        f"void holden_reset(void) {{\n{resets}\n}}\n")
    unico = mocks[0] if len(mocks) == 1 else None
    return MockSpec(
        funcion_objetivo=",".join(m.funcion_objetivo for m in mocks),
        estrategia=unico.estrategia if unico else "conjunto",
        parametros=unico.parametros if unico else {m.funcion_objetivo: m.parametros for m in mocks},
        cabecera_c="".join(m.cabecera_c for m in mocks) + "void holden_reset(void);\n",
        codigo_c=codigo,
        flags_enlace=[f for m in mocks for f in m.flags_enlace],
    )
