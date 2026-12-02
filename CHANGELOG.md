# Changelog

Todos los cambios notables de este proyecto se documentan en este archivo.
Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/);
versiones según [SemVer](https://semver.org/lang/es/).

## [2027-A.0] - 2026-12-02

### Agregado

- **run**: fallos en un binario ya compilado con LD_PRELOAD, sin recompilar (Ola 22, QoL #488) (`7bad664`)
- **reset**: holden_reset() restaura también el fallo programado y siempre se genera (Ola 22, QoL #488) (`286ca3e`)
- **mocks**: fread, fwrite y fclose con errno, srand determinista y reset entre tests (QoL #488, #495, #496) (`67f0cc0`)

### Cambiado

- **cli**: tomar el contrato de línea de comandos y los textos en español de yutani (N-ECO-14) (`185c879`)

### Corregido

- **plugin**: informar a ripley la versión real de holden (`c54758b`)

### Documentación

- **readme**: actualizar información de contacto (`ef5f079`)
- **readme**: regenerar la referencia de comandos (run y preload) (`07e0123`)
- **readme**: códigos de salida y salida JSON en la referencia generada (N-ECO-09) (`be7c8c5`)
- **manual**: instalar desde git y no desde la ruta local del docente (N-ECO-21) (`ca3d25f`)
- **readme**: referencia generada de requisitos por sistema y comandos (N-ECO-09) (`8ab3a4d`)

### Mantenimiento

- **workflows**: actualizar actions a versiones con Node.js 24 (`4a1ba6d`)
- **deps**: actualizar pin de yutani a 6e42d7ab (`338e1bb`)
- **deps**: apuntar yutani a INGCOM-UNRN (`f4d6860`)
- **mypy**: tipos del paquete sin errores y exigidos en el CI (`dcda417`)
- **ruff**: reglas B (bugbear, sin B008) corregidas y exigidas en el CI (`da7e38d`)
- **deps**: sube yutani a cf49348 (problemas de YAML en español) y alinea fijaciones (`9553404`)
- **deps**: subir yutani a 31f79c9 (taxonomía común de hallazgos) (`cdac5c5`)
- **deps**: subir yutani a 4b99a42 (N-ECO-14) (`97f1c10`)

## [0.2.0] - 2026-09-28

Primera versión con registro de cambios; lo anterior está en el historial de git.

### Agregado

- **cli**: cumplir el contrato de línea de comandos de LINEAMIENTOS §3.2 (N-ECO-04) (`8962268`)

### Documentación

- agregar el texto de la licencia GPL-3.0-or-later que declara pyproject (N-ECO-06) (`83cdf4a`)
- incorporar manual de uso integral y referencia tecnica (holden) (`bdddfab`)

### Mantenimiento

- **calidad**: verificar errores de Python y dependencias vulnerables (N-ECO-08, N-ECO-13) (`b906d69`)
