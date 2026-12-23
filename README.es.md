# iGame Database Tool

*by @mmoroca 2026*

Reimplementación multisistema en Python puro (GUI + CLI) de **I-Game Tool** para mejorar los títulos, asignar géneros y rellenar metadatos extendidos (`Year`, `Players`, `Chipset`) en las listas de juegos CSV (`gameslist.csv`) de **iGame v2.x en Commodore Amiga**.

*Read this in English: [README.md](README.md).*

<img width="1250" height="818" alt="Interfaz de iGame Database Tool" src="https://github.com/user-attachments/assets/5ae8c663-24be-453f-9521-6f220a366040" >
<img width="1280" height="720" alt="iGame en el TheA1200" src="https://github.com/user-attachments/assets/3c816dae-168a-4bf4-b278-8263d8bc2b80" />

## Créditos

- **Idea original y bases de datos:** Inspirado en **IG_Tool** de **Paul Vince (MrV2K)** ([MrV2K/IG_Tool](https://github.com/MrV2K/IG_Tool)). Los ficheros principales (`IG_Data.dat` y `genres`) se descargan bajo demanda desde la carpeta de MrV2K en Turran, y los metadatos extendidos (`Year`, `Players`, `Chipset`) provienen de [MrV2K/WHDLoad-Database](https://github.com/MrV2K/WHDLoad-Database) (`WHDLoad_Database.json`).
- **Formato CSV de iGame:** Verificado directamente sobre el código fuente de **iGame** de **Emmanuel Vasilakis (MrZammler)** ([MrZammler/iGame](https://github.com/MrZammler/iGame)).

## Características principales

- **100% biblioteca estándar de Python** — sin dependencias de `pip`; funciona en Linux, macOS y Windows (Python 3.9+).
- **Interfaz gráfica (`tkinter`/`ttk`) y CLI (`argparse`)** compartiendo exactamente el mismo motor.
- **Metadatos extendidos de Amiga (`Year`, `Players`, `Chipset`):** Enriquece las entradas desde `MrV2K/WHDLoad-Database` (`WHDLoad_Database.json`, conservando `ECS-OCS` / `AGA` tal cual y resolviendo también lanzamientos recientes que aún no están en `IG_Data.dat`). Se puede desactivar con `--no-extended` (CLI) o desmarcando *Extended Metadata* (GUI).
- **Compatibilidad estricta con el formato Amiga / iGame v2.4.x:**
  - Escribe siempre en **ISO-8859-1** (codificación nativa de AmigaOS) y fin de línea **LF (`\n`)**.
  - Respeta las rutas de volumen/carpeta de Amiga (`DH1:Games/A/1943/1943.slave`, `DH1:1943/1943.slave`, `Games:1943.slave`).
  - Sanea `;`, `"` y saltos de línea en campos de texto y normaliza los campos numéricos a enteros decimales para no romper el parser `strtok(";")` de iGame en C.
  - Compatible con CSV antiguos de iGame 2.0–2.3 (9–10 columnas), completándolos a las 13 columnas de iGame 2.4.x.
  - Escritura atómica (`.tmp` + `os.replace`) para no dejar nunca un `gameslist.csv` corrupto si se interrumpe el guardado.
- **Fallos corregidos respecto a IG_Tool 0.9a:**
  - El cambio de mayúsculas/minúsculas (`lower` / `UPPER`) afecta **solo al título**, nunca al género.
  - La detección de duplicados comprueba todas las filas (incluidas las posiciones 0 y 1) sin depender del orden.
  - Al editar una entrada se refrescan todas las columnas y la barra de estado correctamente.
  - Pila de **Undo** multinivel (`Ctrl+Z`).
  - Descarga de `IG_Data.dat` y `genres` en segundo plano con escritura atómica y respaldo automático en caché local si no hay conexión.

## Requisitos

- Python 3.9 o superior.
- Para la interfaz gráfica en Linux, hace falta tener instalado el paquete de sistema de Tk:
  - Arch / CachyOS: `sudo pacman -S tk`
  - Debian / Ubuntu: `sudo apt install python3-tk`
  - Fedora: `sudo dnf install python3-tkinter`
- El modo CLI funciona sin necesidad de Tk.

## Uso

Se puede ejecutar directamente con `python3 igame-db-tool.py` (o `python3 -m ig_tool`), o instalar en modo editable con `pip install --no-build-isolation -e .` para disponer de los comandos `igame-db-tool` e `igame-db-tool-gui`.

### Interfaz gráfica (GUI)

```bash
python3 igame-db-tool.py
# O abrir un CSV directamente (usa --no-splash para omitir la pantalla de bienvenida):
python3 igame-db-tool.py gui ruta/a/gameslist.csv
```

### Línea de comandos (CLI)

```bash
# Descargar o actualizar IG_Data.dat, genres y WHDLoad_Database.json en la caché local
python3 igame-db-tool.py update-db
# O solo IG_Data.dat y genres (omitir la BBDD extendida de 7,9 MB):
python3 igame-db-tool.py update-db --basic-only

# Corregir títulos, géneros, año, jugadores y chipset y exportar CSV + genres en formato Amiga
python3 igame-db-tool.py fix gameslist.csv -o gameslist_fixed.csv --export-genres genres

# Modo clásico de IG_Tool (sin metadatos extendidos):
python3 igame-db-tool.py fix gameslist.csv -o gameslist_fixed.csv --no-extended

# Usar nombres cortos (26 caracteres), títulos en MAYÚSCULAS y reiniciar estadísticas
python3 igame-db-tool.py fix gameslist.csv -o gameslist_fixed.csv --short-names --case upper --reset-data

# Trabajar sin red usando la caché local o ficheros explícitos
python3 igame-db-tool.py fix gameslist.csv -o out.csv --offline
python3 igame-db-tool.py fix gameslist.csv -o out.csv --db /ruta/IG_Data.dat --genres /ruta/genres --extended-db /ruta/WHDLoad_Database.json

# Ver estadísticas de la lista (opcionalmente cruzada en memoria con IG_Data.dat)
python3 igame-db-tool.py info gameslist.csv --match

# Listar duplicados o desconocidos en terminal
python3 igame-db-tool.py list gameslist.csv --match --dupes
python3 igame-db-tool.py list gameslist.csv --match --unknown

# Etiquetar en lote entradas que coincidan con un patrón glob
python3 igame-db-tool.py tag gameslist.csv -o tagged.csv --pattern "*AGA*" --tag AGA
```

## Licencia

GNU General Public License v3.0 o posterior ([LICENSE](LICENSE)). Las bases de datos de terceros (`IG_Data.dat`, `genres`, `WHDLoad_Database.json`) se descargan bajo demanda por el usuario y no se redistribuyen en este repositorio.
