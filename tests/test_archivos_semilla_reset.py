"""Mocks de archivos (QoL #495), semilla de rand/srand (#496) y reset entre tests (#488), compilados
y ejecutados de verdad con gcc -Wl,--wrap."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from holden.cli import app
from holden.core.generator import generar_conjunto, generar_mock

necesita_gcc = pytest.mark.skipif(not shutil.which("gcc"), reason="requiere gcc")

PROGRAMA = r"""
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
void holden_reset(void);
void holden_fallar_en_fwrite(int n);

static int escribir(const char *ruta) {
    FILE *f = fopen(ruta, "w");
    if (f == NULL) return -1;
    int ok = fwrite("hola", 1, 4, f) == 4 ? 0 : errno;
    fclose(f);
    return ok;
}

int main(int argc, char **argv) {
    (void)argc;
    srand(1234);
    int a = rand();
    srand(999);
    int b = rand();
    printf("%d %d\n", a == b, escribir(argv[1]) == ENOSPC);  // falla la primera escritura
    holden_reset();
    printf("%d\n", escribir(argv[1]) == ENOSPC);              // con el reset vuelve a fallar
    holden_fallar_en_fwrite(0);
    printf("%d\n", escribir(argv[1]) == 0);                   // sin fallos programados
    return 0;
}
"""


@necesita_gcc
def test_compilado_con_wrap(tmp_path):
    mock = generar_conjunto(["fwrite", "rand"], fail_at=1, errno="ENOSPC")
    (tmp_path / "mock.c").write_text(mock.codigo_c, encoding="utf-8")
    (tmp_path / "p.c").write_text(PROGRAMA, encoding="utf-8")
    binario = tmp_path / "p"
    subprocess.run(["gcc", str(tmp_path / "p.c"), str(tmp_path / "mock.c"), *mock.flags_enlace, "-o", str(binario)],
                   check=True)
    salida = subprocess.run([str(binario), str(tmp_path / "x.txt")], capture_output=True, text=True).stdout.split()
    assert salida == ["1", "1", "1", "1"]  # misma secuencia de rand pese a srand distinto; ENOSPC; reset; sin fallo


def test_errno_y_flags():
    fopen = generar_mock("fopen", errno="EACCES")
    assert "errno = EACCES;" in fopen.codigo_c and fopen.flags_enlace == ["-Wl,--wrap=fopen"]
    assert generar_mock("rand").flags_enlace == ["-Wl,--wrap=rand", "-Wl,--wrap=srand"]
    assert "holden_reset_fclose" in generar_mock("fclose").codigo_c


def test_cli_varias_funciones_en_json():
    res = CliRunner().invoke(app, ["generate", "fopen", "fread", "--errno", "eio", "--json"])
    datos = json.loads(res.stdout)
    assert res.exit_code == 0 and datos["funcion"] == "fopen,fread"
    assert "void holden_reset(void)" in datos["codigo_c"] and datos["parametros"]["fread"]["errno"] == "EIO"
    assert CliRunner().invoke(app, ["generate", "fopen", "--errno", "EPERRO"]).exit_code == 2
