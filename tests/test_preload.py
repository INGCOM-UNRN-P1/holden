"""Ola 22: fallos en un binario ya compilado con LD_PRELOAD (`holden run`), sin recompilar."""

import json
import shutil
import subprocess
import sys

import pytest
from typer.testing import CliRunner

from holden.cli import app
from holden.core.preload import codigo_preload, entorno_de_fallos, leer_informe

runner = CliRunner()
linux_con_gcc = pytest.mark.skipif(not (sys.platform.startswith("linux") and shutil.which("gcc")),
                                   reason="LD_PRELOAD con glibc y gcc")

PROGRAMA = r"""
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
int main(int argc, char **argv) {
    char *a = malloc(16);
    char *b = malloc(16);
    strcpy(b, "ok");   /* no verifica la segunda reserva */
    FILE *f = fopen(argc > 1 ? argv[1] : "/dev/null", "r");
    if (f == NULL) { printf("fopen: %d\n", errno); free(a); free(b); return 2; }
    fclose(f);
    srand(1); int r1 = rand(); srand(2); int r2 = rand();
    printf("%s %d\n", b, r1 == r2);
    free(a); free(b);
    return 0;
}
"""


@pytest.fixture
def binario(tmp_path):
    fuente = tmp_path / "p.c"
    fuente.write_text(PROGRAMA, encoding="utf-8")
    subprocess.run(["gcc", str(fuente), "-o", str(tmp_path / "p")], check=True)
    return tmp_path / "p"


def test_variables_y_validacion():
    assert entorno_de_fallos({"malloc": 2}, {"fopen": "eacces"}, 7) == {
        "HOLDEN_FALLAR_EN_MALLOC": "2", "HOLDEN_ERRNO_FOPEN": "EACCES", "HOLDEN_SEMILLA": "7"}
    with pytest.raises(ValueError, match="no se puede hacer fallar"):
        entorno_de_fallos({"printf": 1}, {}, None)
    with pytest.raises(ValueError, match="no deja errno"):
        entorno_de_fallos({}, {"malloc": "ENOMEM"}, None)
    with pytest.raises(ValueError, match="no soportado"):
        entorno_de_fallos({}, {"fopen": "EPERM"}, None)


def test_el_codigo_cubre_las_funciones_de_los_mocks():
    codigo = codigo_preload()
    for simbolo in ("void *malloc(size_t size)", "FILE *fopen(", "size_t fread(", "size_t fwrite(", "int fclose(",
                    "int rand(void)", "void srand(", "HOLDEN_FALLAR_EN_", "HOLDEN_SEMILLA", "__attribute__((destructor))"):
        assert simbolo in codigo


def test_leer_informe(tmp_path):
    informe = tmp_path / "i.txt"
    informe.write_text("fallo malloc 2\nfallo malloc 3\nmalloc 3 2\nfopen 1 0\n", encoding="utf-8")
    fallos, totales = leer_informe(informe)
    assert fallos == [{"funcion": "malloc", "llamada": 2}, {"funcion": "malloc", "llamada": 3}]
    assert totales == {"malloc": {"llamadas": 3, "fallos": 2}, "fopen": {"llamadas": 1, "fallos": 0}}
    assert leer_informe(tmp_path / "no-existe") == ([], {})


@linux_con_gcc
def test_sin_fallos_el_programa_resiste(binario):
    res = runner.invoke(app, ["run", str(binario), "--json"])
    datos = json.loads(res.stdout)
    assert res.exit_code == 0 and datos["resistio"] and datos["codigo_salida"] == 0
    assert datos["salida"] == "ok 0\n" and datos["fallos_inyectados"] == []
    assert datos["llamadas"]["fopen"] == {"llamadas": 1, "fallos": 0}


@linux_con_gcc
def test_malloc_que_no_se_verifica_lo_hace_caer(binario):
    res = runner.invoke(app, ["run", str(binario), "--fallar", "malloc=2", "--json"])
    datos = json.loads(res.stdout)
    assert res.exit_code == 1 and not datos["resistio"] and datos["senal"] == "SIGSEGV"
    assert datos["fallos_inyectados"][0] == {"funcion": "malloc", "llamada": 2}


@linux_con_gcc
def test_fopen_con_errno_y_semilla_y_argumentos(binario):
    res = runner.invoke(app, ["run", str(binario), "-f", "fopen=1", "-e", "fopen=EACCES", "--json"])
    datos = json.loads(res.stdout)
    assert res.exit_code == 0 and datos["codigo_salida"] == 2 and datos["salida"] == "fopen: 13\n"
    res = runner.invoke(app, ["run", str(binario), "--semilla", "7", "--json", "--", "/etc/hostname"])
    assert json.loads(res.stdout)["salida"] == "ok 1\n"  # srand() ignorado: misma secuencia


@linux_con_gcc
def test_errores_de_uso(binario):
    assert runner.invoke(app, ["run", str(binario), "--fallar", "malloc"]).exit_code == 2
    assert runner.invoke(app, ["run", str(binario), "--fallar", "printf=1"]).exit_code == 2
