# Guía de usuario de Automation Tools

Esta guía explica cómo instalar, configurar y usar cada parte de Automation
Tools. Está pensada para usuarios finales: no hace falta saber Python, solo
ejecutar comandos en una terminal.

Versión en inglés: [User Guide](USER_GUIDE.md)

## Contenido

1. [Introducción](#1-introducción)
2. [Instalación](#2-instalación)
3. [Configuración](#3-configuración)
4. [El panel interactivo](#4-el-panel-interactivo)
5. [La línea de comandos](#5-la-línea-de-comandos)
6. [Herramientas de archivos](#6-herramientas-de-archivos)
7. [Herramientas de conversión](#7-herramientas-de-conversión)
8. [Herramientas de IA](#8-herramientas-de-ia)
9. [Herramientas web y multimedia](#9-herramientas-web-y-multimedia)
10. [Utilidades](#10-utilidades)
11. [Flujos de trabajo](#11-flujos-de-trabajo)
12. [Solución de problemas](#12-solución-de-problemas)
13. [Referencia](#13-referencia)

---

## 1. Introducción

Automation Tools reúne 27 utilidades independientes detrás de dos puntos de
entrada:

| Comando | Uso |
|---|---|
| `automation-tools` | Abre un panel interactivo en la terminal. Cada herramienta tiene un formulario: lo rellenas y pulsas Run. |
| `atools` | Ejecuta una herramienta directamente desde la línea de comandos. Adecuado para scripts, tareas programadas y trabajos repetitivos. |

Ambos ejecutan el mismo código, así que una herramienta se comporta igual sin
importar cómo la inicies.

### Modelo de seguridad

El conjunto está diseñado para que un comando equivocado no destruya datos:

- **Simulación por defecto (dry run).** Las herramientas que borran,
  renombran, archivan o extraen archivos solo muestran lo que *harían* hasta
  que añades `--apply` (o el interruptor equivalente de esa herramienta).
- **Los originales se conservan.** El procesado y la conversión de imágenes,
  las herramientas de PDF, la limpieza de metadatos y el cifrado escriben
  archivos nuevos junto al original.
- **Confirmaciones.** Antes de un paso irreversible, la herramienta pide
  confirmación. Cuando nadie puede responder (una tarea de cron, una tubería o
  cualquier ejecución con `--json`), la respuesta se toma como "no" y el paso
  se omite.
- **Deshacer cuando es posible.** El organizador de Descargas registra cada
  movimiento y puede devolver los archivos a su sitio (salvo los que sustituyó
  con `--policy overwrite`).

Los borrados que realiza la herramienta son definitivos: los archivos no van a
la papelera del sistema. Revisa siempre primero el resultado de la simulación.

---

## 2. Instalación

### 2.1 Requisitos

| Requisito | Notas |
|---|---|
| Python 3.11 o superior | Compruébalo con `python3 --version`. |
| Git | Lo necesita el instalador rápido para descargar el proyecto. |
| Módulo `venv` de Python | Viene con Python en la mayoría de sistemas. En Debian y Ubuntu instala `python3-venv`. |
| Acceso a Internet | Necesario para la instalación, las herramientas de IA, las descargas, el monitor de precios y la comprobación de filtraciones de contraseñas. |

### 2.2 Instalador rápido (Linux, macOS, Termux)

```bash
curl -fsSL https://raw.githubusercontent.com/kahz12/Automation-Tools/main/install.sh -o install.sh
less install.sh
bash install.sh
```

El instalador:

1. Comprueba que Git, Python 3 y el módulo `venv` estén presentes.
2. Indica qué programas opcionales (LibreOffice, ffmpeg, Poppler) faltan y cómo
   instalarlos. La falta de programas opcionales no detiene la instalación.
3. Clona el repositorio en `~/Automation-Tools`. Define antes la variable de
   entorno `AUTOMATION_TOOLS_DIR` si quieres otra carpeta.
4. Crea un entorno virtual dentro de esa carpeta e instala el paquete.
5. Escribe los lanzadores `automation-tools` y `atools` en `~/.local/bin`
   (`$PREFIX/bin` en Termux).

Si `~/.local/bin` no está en tu `PATH`, el instalador muestra la línea que debes
añadir a `~/.bashrc` o `~/.zshrc`:

```bash
export PATH="$HOME/.local/bin:$PATH"
```

Abre una terminal nueva (o ejecuta `source ~/.bashrc`) después de editar el
archivo.

### 2.3 Instalación manual (todas las plataformas, incluido Windows)

```bash
git clone https://github.com/kahz12/Automation-Tools.git
cd Automation-Tools
python3 -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -e ".[all]"          # o `pip install -e .` para solo el núcleo CLI
```

Los comandos `automation-tools` y `atools` quedan disponibles mientras el
entorno virtual esté activo. Para abrir el panel desde la carpeta del código
sin instalar, usa `python3 run.py`.

### 2.4 Programas opcionales del sistema

Algunas funciones dependen de programas externos. Todo lo demás funciona sin
ellos.

| Programa | Habilita | Sin él |
|---|---|---|
| `ffmpeg` | El análisis de audio en `flac_check`; la unión de pistas de audio y vídeo en los descargadores de YouTube e Instagram; la extracción a MP3. | Los FLAC solo se revisan a nivel de cabecera; algunas descargas quedan como pistas separadas. |
| LibreOffice | La conversión con diseño completo de `.docx`, `.odt` y `.pptx` en `pdf_builder`. | Un motor integrado convierte el texto, sin imágenes ni maquetación compleja. |
| Poppler (`pdftoppm` o `pdftocairo`) | Convertir páginas de PDF en imágenes con `converter --from-pdf`. | Esa opción no está disponible. |
| `xclip`, `xsel`, `wl-copy`, `pbcopy`, `clip` o Termux API | Copiar contraseñas al portapapeles. | Las contraseñas se muestran pero no se copian. |

Comandos de instalación por plataforma:

```bash
sudo apt-get install ffmpeg libreoffice poppler-utils xclip   # Debian, Ubuntu
sudo dnf install ffmpeg libreoffice poppler-utils xclip       # Fedora
sudo pacman -S ffmpeg libreoffice poppler xclip               # Arch
pkg install ffmpeg                                            # Termux
```

### 2.5 Verificar la instalación

```bash
atools --list
```

El comando muestra las 27 herramientas disponibles. Después ejecuta
`automation-tools` para abrir el panel.

### 2.6 Actualizar

Vuelve a ejecutar el instalador. Detecta la copia existente, descarga los
últimos cambios y reinstala el paquete. Para una instalación manual:

```bash
cd Automation-Tools
git pull
source venv/bin/activate
pip install -e ".[all]"          # o `pip install -e .` para solo el núcleo CLI
```

### 2.7 Desinstalar

1. Borra los lanzadores: `rm ~/.local/bin/automation-tools ~/.local/bin/atools`
   (en Termux: `rm $PREFIX/bin/automation-tools $PREFIX/bin/atools`).
2. Borra la carpeta del proyecto: `rm -rf ~/Automation-Tools` (o la carpeta
   que indicaste en `AUTOMATION_TOOLS_DIR`).
3. Si quieres, borra los datos guardados (historial de precios, registros,
   historial para deshacer); consulta
   [Ubicación de los datos](#131-ubicación-de-los-datos).

---

## 3. Configuración

La mayoría de herramientas no necesitan configuración. Tres áreas sí: los
proveedores de IA, el descargador de Instagram para contenido privado y el
monitor de precios.

### 3.1 Dónde se leen los archivos de configuración

Los archivos de configuración (`.env` y `productos_a_monitorear.json`) se
buscan en tres lugares, en este orden:

1. La carpeta desde la que ejecutas el comando.
2. El directorio de datos (consulta
   [Ubicación de los datos](#131-ubicación-de-los-datos)), por ejemplo
   `~/.local/share/automation-tools/` en Linux.
3. La carpeta del proyecto.

Los dos archivos se tratan de forma distinta:

- **`productos_a_monitorear.json`**: se usa el primero que se encuentre.
- **`.env`**: se leen todos los que se encuentren y se combinan variable a
  variable. Si una variable aparece en más de un archivo, gana el primero según
  el orden anterior. Una línea sin valor (`OPENAI_API_KEY=`) se ignora, así que
  una copia de la plantilla sin rellenar nunca oculta una clave definida en
  otro archivo.

En una copia instalada, el directorio de datos es el lugar recomendado: así los
archivos se encuentran sin importar la carpeta en la que trabajes.

Las variables de entorno ya definidas en tu terminal siempre tienen prioridad
sobre los valores de los archivos `.env`.

### 3.2 Proveedores de IA

Las herramientas de IA (resumidor, traductor, generador de README, OCR y
transcriptor) necesitan una clave de API de al menos un proveedor. Copia la
plantilla y rellena solo las claves que tengas; las que queden vacías se
ignoran:

```bash
mkdir -p ~/.local/share/automation-tools
cp ~/Automation-Tools/.env.example ~/.local/share/automation-tools/.env
```

Estos comandos suponen Linux o Termux y la carpeta por defecto del instalador.
Cambia `~/Automation-Tools` si clonaste el proyecto en otro lugar, y en macOS o
Windows usa el directorio de datos indicado en
[Ubicación de los datos](#131-ubicación-de-los-datos).

Ejemplo de `.env`:

```bash
AI_PROVIDER=anthropic
ANTHROPIC_API_KEY=sk-ant-...
GOOGLE_API_KEY=AIza...
```

| Proveedor | Valor de `--provider` | Variable de la clave | Texto | Visión | Audio | Modelo de texto por defecto |
|---|---|---|---|---|---|---|
| Gemini | `gemini` | `GOOGLE_API_KEY` | Sí | Sí | Sí | `gemini-2.5-flash` |
| OpenAI | `openai` | `OPENAI_API_KEY` | Sí | Sí | Sí | `gpt-4o-mini` |
| Groq | `groq` | `GROQ_API_KEY` | Sí | Sí | Sí | `openai/gpt-oss-120b` |
| Anthropic | `anthropic` | `ANTHROPIC_API_KEY` | Sí | Sí | No | `claude-sonnet-4-5` |
| Grok (xAI) | `grok` | `XAI_API_KEY` | Sí | Sí | No | `grok-4.5` |
| Qwen (Alibaba DashScope) | `qwen` | `DASHSCOPE_API_KEY` | Sí | Sí | No | `qwen-plus` |
| MiniMax | `minimax` | `MINIMAX_API_KEY` | Sí | Sí | No | `MiniMax-Text-01` |
| DeepSeek | `deepseek` | `DEEPSEEK_API_KEY` | Sí | No | No | `deepseek-v4-flash` |

Para qué se usa cada capacidad:

- **Texto:** resumidor, traductor, generador de README.
- **Visión:** OCR.
- **Audio:** transcriptor.

Elegir proveedor:

- `AI_PROVIDER` define el proveedor por defecto. Si no está definida, se usa
  Gemini.
- `--provider <nombre>` cambia el proveedor para una sola ejecución.
- `--model <nombre>` sustituye el modelo por defecto del proveedor para una
  sola ejecución.
- `--key <valor>` pasa una clave directamente, sin `.env`. Es preferible usar
  `.env`: una clave escrita en la línea de comandos puede verla cualquier otro
  usuario en la lista de procesos.

Cada herramienta solo acepta proveedores que tengan la capacidad que necesita.
Por ejemplo, `atools ocr scan.png --provider deepseek` se detiene de inmediato
con un mensaje que enumera los proveedores capaces de hacer OCR.

Los errores temporales de un proveedor (límites de uso, servicio no
disponible) se reintentan automáticamente con esperas crecientes antes de que
la herramienta desista.

### 3.3 Sesión de Instagram (opcional)

Las publicaciones, reels y perfiles públicos se descargan sin iniciar sesión.
Las historias, las historias destacadas y las cuentas privadas que sigues
requieren una sesión iniciada. Hay dos métodos:

- **Archivo de cookies.** Instala una extensión de navegador de tipo
  "cookies.txt", inicia sesión en instagram.com, exporta las cookies en formato
  Netscape y guarda el archivo en un lugar privado. Pásalo con
  `--cookies /ruta/a/cookies.txt`, o defínelo una sola vez en `.env`:

  ```bash
  INSTAGRAM_COOKIES=/home/tu_usuario/privado/instagram_cookies.txt
  ```

- **Navegador.** En un ordenador, `--browser firefox` (o `chrome`, `brave`,
  `chromium`, `edge`, `opera`, `safari`, `vivaldi`) lee las cookies
  directamente del perfil de ese navegador.

Trata el archivo de cookies como una contraseña: quien lo tenga puede actuar
como tu cuenta.

### 3.4 Monitor de precios

El monitor lee la lista de productos y la configuración de notificaciones de
`productos_a_monitorear.json`. Créalo a partir de la plantilla:

```bash
mkdir -p ~/.local/share/automation-tools
cp ~/Automation-Tools/productos_a_monitorear.example.json ~/.local/share/automation-tools/productos_a_monitorear.json
```

El archivo tiene dos secciones:

```json
{
    "settings": {
        "currency_code": "COP",
        "decimal_separator": ",",
        "thousands_separator": ".",
        "telegram_token": "",
        "telegram_chat_id": "",
        "ml_access_token": ""
    },
    "products": [
        {
            "name": "Teclado mecánico",
            "url": "https://articulo.mercadolibre.com.co/MCO-000000000-ejemplo",
            "target_price": 150000,
            "alert_drop_percent": 10
        }
    ]
}
```

**`settings`**

| Campo | Significado |
|---|---|
| `currency_code` | Etiqueta de moneda que aparece en la terminal y en las notificaciones, por ejemplo `"COP"`, `"USD"`, `"EUR"`. |
| `decimal_separator` | El carácter que separa los decimales en el precio que muestra la tienda: `"."` o `","`. MercadoLibre Colombia muestra `$ 446.900`, así que para COP es `","`. Solo un carácter, nunca un precio. |
| `thousands_separator` | El carácter que separa los miles en el precio mostrado: `","` o `"."`. Para COP en MercadoLibre es `"."`. |
| `telegram_token` | Token de tu bot de Telegram. Déjalo vacío para desactivar las notificaciones por Telegram. |
| `telegram_chat_id` | Tu identificador de chat de Telegram. |
| `ml_access_token` | Token de la API de MercadoLibre. Recomendado: desde muchas conexiones MercadoLibre responde a las peticiones automáticas con una página de verificación de cuenta, y sin token no se puede leer ningún precio. Si está presente, los precios se consultan primero en la API oficial. |

**`products`**

| Campo | Obligatorio | Significado |
|---|---|---|
| `name` | Sí | Nombre que aparece en la terminal y en las notificaciones. |
| `url` | Sí | Página del producto en MercadoLibre o Amazon. Quita los parámetros de seguimiento (todo lo que va después de `?` o `#`). En Amazon funciona la forma corta `/dp/XXXXXXXXXX`. |
| `target_price` | No | Número entero sin separadores. Se envía una alerta cuando el precio es igual o inferior a este valor. |
| `alert_drop_percent` | No | Se envía una alerta cuando el precio baja al menos este porcentaje respecto a la comprobación anterior. |

El monitor también detecta cambios de existencias y avisa cuando un producto
se agota o vuelve a estar disponible. Si no se puede leer el precio y la página
no dice que el producto esté agotado, el estado de existencias guardado no
cambia, de modo que una lectura fallida nunca genera una alerta falsa.

**Configurar las notificaciones de Telegram**

1. En Telegram, abre `@BotFather`, envía `/newbot` y sigue los pasos. El nombre
   de usuario debe terminar en `bot`. Copia el token que te devuelve en
   `telegram_token`.
2. Abre `@userinfobot` y envía `/start`. Copia el identificador que te devuelve
   en `telegram_chat_id`.
3. Busca tu nuevo bot por su nombre de usuario y envíale `/start` una vez. Un
   bot no puede escribirte hasta que hayas hecho esto.

**Obtener un token de MercadoLibre (recomendado)**

1. Inicia sesión en
   [developers.mercadolibre.com](https://developers.mercadolibre.com).
2. Crea una aplicación (el nombre es libre).
3. Copia el access token de la sección Credentials en `ml_access_token`.

El archivo contiene tokens privados. Está excluido del control de versiones;
no lo compartas.

---

## 4. El panel interactivo

Ábrelo con:

```bash
automation-tools
```

### 4.1 Distribución

- **Cabecera.** Muestra el número de herramientas, si la clave del proveedor
  de IA actual está configurada, y la fecha y hora.
- **Cuadro de búsqueda.** Filtra las tarjetas de herramientas mientras
  escribes.
- **Línea de detalle.** Describe la tarjeta que tiene el foco.
- **Recent.** Las cinco últimas herramientas que abriste, para acceder
  rápidamente.
- **Categorías.** Files, Conversion, AI, Web & Multimedia y Utilities, cada una
  con sus tarjetas.

### 4.2 Teclas en la pantalla principal

| Tecla | Acción |
|---|---|
| Flechas | Moverse entre las tarjetas. |
| `Enter` | Abrir la herramienta seleccionada. Hacer clic en una tarjeta también la abre. |
| `/` | Ir al cuadro de búsqueda. |
| `Abajo` o `Enter` en el cuadro de búsqueda | Ir a la primera tarjeta que coincida. |
| `Esc` | Borrar la búsqueda; si ya está vacía, salir del cuadro de búsqueda; en otro caso, cerrar el panel. |
| `q` | Salir. |

### 4.3 Ejecutar una herramienta

1. Abre la herramienta. Aparece un formulario con sus opciones.
2. Rellena los campos. Las rutas pueden ser absolutas
   (`/home/tu_usuario/Imágenes`) o relativas a la carpeta desde la que abriste
   el panel. Se admite `~`.
3. Pulsa **RUN** o `Ctrl+R`. Si un campo no es válido, aparece un mensaje de
   error bajo el formulario y no se ejecuta nada.
4. La pantalla de ejecución muestra la salida en directo y una barra de
   progreso.
5. Cuando la herramienta pide confirmación, aparece un diálogo. Pulsa `y` para
   aceptar, `n` o `Esc` para rechazar.
6. Al terminar, pulsa **BACK** o `Esc` para volver al formulario.

| Tecla | Pantalla del formulario | Pantalla de ejecución |
|---|---|---|
| `Ctrl+R` | Ejecutar la herramienta | |
| `Esc` | Volver a la pantalla principal | Cancelar la ejecución, o volver cuando ya terminó |
| `Ctrl+C` | | Cancelar la ejecución |

Cancelar detiene la herramienta en el siguiente punto seguro. Los archivos ya
escritos se conservan, y el organizador registra los movimientos hechos antes
de la cancelación para que puedan deshacerse.

Cada formulario ofrece las mismas opciones que la versión de línea de comandos
de la herramienta, descritas en las secciones 6 a 10. La única excepción es
`--password-file` de la bóveda, pensada para scripts; en el panel la contraseña
se escribe en campos ocultos.

Los formularios de las herramientas de IA incluyen un selector de proveedor, un
campo de clave de API y un campo opcional de modelo. El campo de clave se
rellena con tu configuración; una clave o un modelo escritos ahí se usan para
esa ejecución. Al elegir otro proveedor el campo de modelo se vacía, porque los
nombres de modelo cambian de un proveedor a otro.

---

## 5. La línea de comandos

### 5.1 Uso básico

```bash
atools --list                 # lista todas las herramientas
atools <herramienta> --help   # muestra las opciones de una herramienta
atools <herramienta> [args]   # ejecuta una herramienta
```

Pon entre comillas las rutas que contengan espacios:

```bash
atools metadata "/home/tu_usuario/Mis Fotos/playa.jpg"
```

### 5.2 Nombres de opción en español

Casi todas las opciones tienen también un alias en español. Estos pares son
equivalentes:

```bash
atools archiver create ./proyecto --apply --exclude "*.log"
atools archiver create ./proyecto --aplicar --excluir "*.log"
```

`atools <herramienta> --help` muestra ambas formas. Esta guía usa los nombres
en inglés, salvo los modos del renombrador (`patron`, `fecha`, `reemplazo`),
que solo existen en español.

### 5.3 Salida JSON

Añade `--json` para recibir un único objeto JSON en la salida estándar, cómodo
para scripts:

```bash
atools --json file_type ./descargas
```

```json
{"tool": "file_type", "ok": true, "exit_code": 0, "output": "..."}
```

| Campo | Significado |
|---|---|
| `tool` | Nombre de la herramienta. |
| `ok` | `true` si la ejecución tuvo éxito. |
| `exit_code` | El mismo valor que el código de salida del proceso. |
| `output` | Todo lo que imprimió la herramienta, como texto plano. |
| `error` | Presente en algunos fallos, con el mensaje de error. |

En modo JSON no se puede responder ninguna pregunta, así que toda confirmación
cuenta como "no".

### 5.4 Códigos de salida

| Código | Significado |
|---|---|
| `0` | Éxito. |
| `1` | La herramienta se ejecutó pero una comprobación falló o el trabajo no pudo completarse (por ejemplo, `integrity verify` encontró archivos modificados). |
| `2` | Argumentos no válidos o nombre de herramienta desconocido. |
| `130` | Cancelado con `Ctrl+C`. |

### 5.5 Ejecuciones programadas y desatendidas

Las confirmaciones no pueden responderse en cron, en temporizadores de systemd
o cuando la entrada estándar no es una terminal; cuentan como "no". Las
herramientas que necesitan consentimiento explícito, como `duplicate_finder`
sin `--delete`, informan de lo que omitieron y terminan con normalidad.

Ejemplo de entrada de crontab que verifica una carpeta de copias de seguridad
cada noche a las 03:00 y añade el resultado a un registro:

```
0 3 * * * $HOME/.local/bin/atools integrity verify $HOME/backups >> $HOME/integrity.log 2>&1
```

---

## 6. Herramientas de archivos

### 6.1 Renombrador masivo (`renamer`)

Panel: Files > Massive Renamer

Renombra todos los archivos que están directamente dentro de una carpeta (no
entra en subcarpetas). Funciona en modo simulación hasta que añades `--apply`.

```bash
atools renamer <carpeta> --mode {patron,fecha,reemplazo} [opciones]
```

| Opción | Descripción |
|---|---|
| `--mode` | `patron`: numeración secuencial. `fecha`: nombre según la fecha. `reemplazo`: buscar y reemplazar texto. Obligatoria. |
| `--apply` | Realiza el renombrado. Sin ella solo se muestra el plan. |
| `--ext EXT` | Procesa solo archivos con esta extensión, por ejemplo `.jpg`. |
| `--pattern TEXTO` | Modo patrón: nombre nuevo con un marcador para el número, sin extensión. |
| `--continue-sequence` | Modo patrón: conserva los archivos ya numerados y continúa tras el número más alto (por defecto). |
| `--restart-sequence` | Modo patrón: vuelve a numerar todos los archivos desde 1. |
| `--date-format FORMATO` | Modo fecha: formato de la fecha, por defecto `%Y-%m-%d`. |
| `--keep-name` | Modo fecha: conserva el nombre original después de la fecha. |
| `--old-text TEXTO` | Modo reemplazo: texto a buscar. Obligatoria en este modo. |
| `--new-text TEXTO` | Modo reemplazo: texto de sustitución. Vacío por defecto, lo que elimina el texto encontrado. |

**Modo patrón.** El patrón usa un marcador de Python para el número. `{:03d}`
significa "tres dígitos, rellenando con ceros". Se conserva la extensión
original.

```bash
atools renamer ./fotos --mode patron --pattern "viaje_{:03d}"          # vista previa
atools renamer ./fotos --mode patron --pattern "viaje_{:03d}" --apply  # renombrar
# IMG_4821.jpg -> viaje_001.jpg, IMG_4822.jpg -> viaje_002.jpg, ...
```

Los archivos se procesan en orden alfabético. Si algunos ya siguen el patrón
(por ejemplo `viaje_001` a `viaje_040`), los nuevos continúan en `viaje_041`.
Usa `--restart-sequence` para renumerarlo todo. Si omites `--pattern`, la
herramienta detecta el patrón existente más común en la carpeta y lo continúa.

**Modo fecha.** Usa la fecha en que se tomó la foto (EXIF) si existe, o la
fecha de modificación del archivo en caso contrario.

```bash
atools renamer ./fotos --mode fecha --apply
# IMG_4821.jpg -> 2024-07-14_001.jpg
atools renamer ./fotos --mode fecha --keep-name --date-format "%Y%m%d" --apply
# IMG_4821.jpg -> 20240714_IMG_4821.jpg
```

Códigos de fecha habituales: `%Y` año, `%m` mes, `%d` día, `%H` hora, `%M`
minuto, `%S` segundo.

**Modo reemplazo.** Cambia texto dentro del nombre (la extensión no se toca).

```bash
atools renamer ./documentos --mode reemplazo --old-text "copia de " --apply
atools renamer ./documentos --mode reemplazo --old-text "borrador" --new-text "final" --apply
```

Si dos archivos fueran a quedar con el mismo nombre, se añade un sufijo (`_1`,
`_2`) en lugar de sobrescribir.

### 6.2 Organizador de Descargas (`organizer`)

Panel: Files > Organize Downloads

Mueve los archivos del primer nivel de tu carpeta de Descargas a subcarpetas
por categoría. A diferencia de la mayoría de herramientas, actúa de inmediato,
porque cada movimiento queda registrado y puede deshacerse.

```bash
atools organizer [--policy {rename,skip,overwrite}] [--undo]
```

| Opción | Descripción |
|---|---|
| `--policy rename` | Si ya existe un archivo con el mismo nombre en la carpeta de destino, añade `_1`, `_2` al nuevo (por defecto). |
| `--policy skip` | Deja el archivo donde está. |
| `--policy overwrite` | Sustituye el archivo existente. El archivo sustituido se pierde; `--undo` no puede recuperarlo. |
| `--undo` | Devuelve a su sitio los archivos de la ejecución más reciente. |

La carpeta de Descargas se detecta automáticamente: la carpeta compartida
`Download` en Android, la carpeta de descargas del sistema en Windows, y
`~/Descargas` o `~/Downloads` en los demás casos.

| Carpeta creada | Extensiones |
|---|---|
| `Imágenes` | jpg, jpeg, png, gif, bmp, tiff, webp |
| `Documentos` | pdf, doc, docx, txt, xls, xlsx, ppt, pptx, odt, ods, odp |
| `Videos` | mp4, mov, avi, mkv, flv, wmv |
| `Audio` | mp3, wav, aac, flac, ogg |
| `Comprimidos` | zip, rar, 7z, tar, gz |
| `Ejecutables` | exe, dmg, app, deb, rpm, AppImage, apk |
| `Programación` | py, js, html, css, json, xml, java, c, cpp, ts, go, rs, md |
| `Otros` | Todo lo demás |

Cada ejecución guarda un registro en `.organizer_history/`, dentro del
directorio de datos. `--undo` revierte la ejecución más reciente y, cuando
todos los archivos han vuelto a su sitio, borra su registro, de modo que al
ejecutarlo de nuevo se revierte la anterior.

Si algunos archivos no pueden devolverse (se borraron o movieron después, o ya
hay un archivo con el mismo nombre en Descargas), el registro se conserva para
que un `--undo` posterior pueda reintentarlos, y cada nuevo `--undo` sigue
apuntando a esa misma ejecución. Para llegar a ejecuciones anteriores, resuelve
los archivos que aparecen como no encontrados u omitidos, o borra ese registro
de `.organizer_history/`. En el panel también puedes listar el historial
guardado.

### 6.3 Buscador de duplicados (`duplicate_finder`)

Panel: Files > Duplicate Detector

Encuentra archivos con contenido idéntico byte a byte en cualquier parte de una
carpeta, sin importar su nombre.

```bash
atools duplicate_finder <carpeta> [--exclude PATRONES] [--export ARCHIVO.csv] [--delete]
```

| Opción | Descripción |
|---|---|
| `--exclude` | Patrones de nombre a omitir, separados por comas, por ejemplo `"*.tmp,backup_*"`. |
| `--export ARCHIVO` | Guarda un informe CSV con cada grupo de duplicados. |
| `--delete` | Borra las copias sin preguntar. |

En cada grupo, el archivo más antiguo (por fecha de modificación) se considera
el original y se conserva. Sin `--delete`, la herramienta muestra los grupos y
pregunta si debe borrar las copias; en ejecuciones desatendidas la respuesta
es "no". Se omiten carpetas como `.git`, `node_modules`, `venv` y
`__pycache__`.

```bash
atools duplicate_finder ~/Imágenes --export duplicados.csv
```

### 6.4 Fotos similares (`similar_images`)

Panel: Files > Similar Photos

Agrupa imágenes que se ven iguales aunque los archivos sean distintos: copias
redimensionadas, imágenes recomprimidas, fotos reenviadas por aplicaciones de
mensajería. Compara una huella visual de cada imagen, no sus bytes. Admite
PNG, JPG, WebP, BMP, TIFF y GIF.

```bash
atools similar_images <carpeta> [opciones]
```

| Opción | Descripción |
|---|---|
| `-t`, `--threshold N` | Cuánto pueden diferir dos huellas y seguir contando como la misma imagen. `0` es estricto; por defecto `5`. Valores más altos encuentran más coincidencias y más falsos positivos. |
| `--no-recursive` | No buscar en subcarpetas. |
| `-x`, `--exclude PATRONES` | Patrones de nombre a omitir, separados por espacios, por ejemplo `-x "*_thumb.jpg" ".thumbnails"`. |
| `--export ARCHIVO` | Guarda un informe CSV. |
| `--apply` | Borra las copias sobrantes tras confirmar. Sin ella solo se muestra el informe. |

En cada grupo se conserva la copia con más píxeles; en caso de empate, el
archivo más grande (menos compresión). El informe muestra cuánto espacio se
liberaría.

```bash
atools similar_images ~/Imágenes --threshold 8 --export similares.csv
atools similar_images ~/Imágenes --apply
```

Revisa los grupos antes de borrar: las ráfagas de fotos y las escenas muy
parecidas pueden agruparse juntas con umbrales altos.

### 6.5 Limpiador de espacio (`space_cleaner`)

Panel: Files > Space Cleaner

Analiza una carpeta en busca de tres tipos de archivos: basura regenerable,
archivos grandes y archivos antiguos. Funciona en modo simulación salvo que
uses `--apply`, e incluso entonces pide confirmación.

```bash
atools space_cleaner <carpeta> [opciones]
```

| Opción | Descripción |
|---|---|
| `--large MB` | Tamaño a partir del cual un archivo se considera grande. Por defecto `100`. |
| `--old DÍAS` | Antigüedad a partir de la cual un archivo se considera antiguo. Por defecto `365`. |
| `--no-junk` | Omite la búsqueda de basura. |
| `--no-large` | Omite la búsqueda de archivos grandes. |
| `--no-old` | Omite la búsqueda de archivos antiguos. |
| `--apply` | Borra la basura encontrada, tras confirmar. |
| `--all` | Con `--apply`, borra también los archivos grandes y antiguos, no solo la basura. |
| `--export ARCHIVO` | Guarda el informe como JSON o CSV, según la extensión. |

La basura incluye carpetas de caché y de compilación (`__pycache__`,
`node_modules`, `.mypy_cache`, `.pytest_cache`, `.cache`, `.gradle`, `build`,
`dist`, `target`, `.next` y similares), archivos de sistema (`.DS_Store`,
`Thumbs.db`, `desktop.ini`) y archivos terminados en `.pyc`, `.pyo`, `.log`,
`.tmp`, `.bak` o `.swp`. Elementos como `.git`, `.env`, `venv`, `config`,
`.ssh` y `.gnupg` están siempre protegidos.

```bash
atools space_cleaner ~/proyectos --export limpieza.json    # inspeccionar
atools space_cleaner ~/proyectos --apply                   # borrar solo basura
```

Ten en cuenta que las carpetas `build`, `dist` y `target` se consideran
basura. Si alguna contiene algo que quieras conservar, omite esa búsqueda con
`--no-junk` o muévela antes.

### 6.6 Archivador (`archiver`)

Panel: Files > Archiver

Crea, lista y extrae copias de seguridad en formato zip o tar, sin programas
externos. Crear y extraer funcionan en modo simulación salvo que uses
`--apply`.

**Crear**

```bash
atools archiver create <orígenes...> [opciones]
```

| Opción | Descripción |
|---|---|
| `-o`, `--output RUTA` | Nombre del archivo comprimido. Por defecto: `<primer origen>_<AAAAMMDD_HHMMSS>.<ext>` en la carpeta actual. |
| `-f`, `--format` | `zip` (por defecto), `tar`, `tar.gz` o `tar.bz2`. |
| `-x`, `--exclude PATRONES` | Patrones de nombre a excluir, separados por espacios. |
| `--hidden` | Incluye archivos ocultos (los que empiezan por punto). |
| `--apply` | Escribe el archivo comprimido. |

```bash
atools archiver create ./proyecto -x "*.log" "__pycache__" --apply
atools archiver create ./documentos ./notas.txt -f tar.gz -o copia.tar.gz --apply
```

**Listar**

```bash
atools archiver list copia.zip
```

**Extraer**

```bash
atools archiver extract <archivo> [-d CARPETA] [--overwrite] [--apply]
```

| Opción | Descripción |
|---|---|
| `-d`, `--dest CARPETA` | Destino. Por defecto: una carpeta con el nombre del archivo comprimido. |
| `--overwrite` | Sustituye los archivos existentes. Por defecto se conservan. |
| `--apply` | Realiza la extracción. |

La extracción rechaza las entradas que acabarían fuera de la carpeta de
destino y no sigue los enlaces guardados en el archivo, de modo que un archivo
malicioso no puede escribir en otras partes del sistema.

### 6.7 Analizador de registros (`log_analyzer`)

Panel: Files > Log Analyzer

Busca palabras clave o una expresión regular en un archivo de registro, o en
todos los archivos `.log` de una carpeta.

```bash
atools log_analyzer <archivo-o-carpeta> --keywords TEXTO [opciones]
```

| Opción | Descripción |
|---|---|
| `--keywords TEXTO` | Palabras separadas por comas, o una expresión regular si se usa `--regex`. Obligatoria. |
| `--regex` | Trata `--keywords` como una única expresión regular. |
| `--case-sensitive` | Distingue mayúsculas y minúsculas. Desactivado por defecto. |
| `--out ARCHIVO` | Guarda el informe completo en un archivo. |

```bash
atools log_analyzer /var/log/miapp --keywords "ERROR,CRITICAL" --out informe.txt
atools log_analyzer app.log --keywords "timeout after [0-9]+ ms" --regex
```

---

## 7. Herramientas de conversión

### 7.1 Conversor de imágenes (`converter`)

Panel: Conversion > Image Converter

Convierte una imagen, o todas las imágenes que están directamente dentro de una
carpeta, a otro formato. También puede convertir páginas de PDF en imágenes.

```bash
atools converter <archivo-o-carpeta> <formato> [opciones]
```

| Opción | Descripción |
|---|---|
| `<formato>` | `png`, `jpg`, `jpeg`, `webp`, `bmp`, `tiff` o `gif`. |
| `--quality N` | Calidad JPEG y WebP de 1 a 100. Por defecto `85`. |
| `--from-pdf` | Trata la entrada como un PDF y exporta cada página como imagen. Requiere Poppler. |
| `--dpi N` | Resolución al convertir un PDF. Por defecto `200`. |

Los archivos nuevos se guardan junto a los originales. Si el nombre ya existe,
se añade un sufijo. JPG no admite transparencia, así que esta se descarta al
convertir a JPG; las zonas transparentes pueden mostrar colores inesperados.
Las páginas de un PDF se
escriben en `<nombre>_pages/` como `page_001.png`, `page_002.png`, etc.

```bash
atools converter ./fotos webp --quality 80
atools converter manual.pdf png --from-pdf --dpi 150
```

### 7.2 Procesador de imágenes (`image_processor`)

Panel: Conversion > Image Processor

Redimensiona, comprime o pone marca de agua a imágenes en lote. Los resultados
van a una carpeta aparte; los originales nunca se modifican.

```bash
atools image_processor <archivo-o-carpeta> [opciones]
```

| Opción | Descripción |
|---|---|
| `--op` | `resize` (por defecto), `compress` o `watermark`. |
| `--out-dir CARPETA` | Carpeta de salida. Por defecto: una carpeta `processed` dentro de la carpeta de entrada (o junto al archivo de entrada). |
| `--recursive` | Incluye subcarpetas. |
| `--max-size PX` | Redimensionar: longitud máxima del lado más largo. Por defecto `1920`. |
| `--scale PORCENTAJE` | Redimensionar: escala en porcentaje en lugar de `--max-size`. |
| `--quality N` | Calidad JPEG y WebP de 1 a 100. Por defecto `80`. |
| `--text TEXTO` | Marca de agua: texto a imprimir. |
| `--position` | Marca de agua: `top-left`, `top-right`, `bottom-left`, `bottom-right` (por defecto) o `center`. |
| `--opacity N` | Marca de agua: opacidad de 0 a 100. Por defecto `50`. |

```bash
atools image_processor ./fotos --op resize --max-size 1024
atools image_processor ./fotos --op resize --scale 50
atools image_processor ./fotos --op compress --quality 70
atools image_processor ./fotos --op watermark --text "(c) 2026 Estudio" --position center --opacity 30
```

### 7.3 Creador de PDF (`pdf_builder`)

Panel: Conversion > Convert to PDF

Crea PDF a partir de documentos e imágenes.

| Subcomando | Uso |
|---|---|
| `document` | Convierte un documento a PDF. |
| `images` | Reúne imágenes en un PDF, una por página. |
| `merge` | Convierte varios archivos de distintos tipos y los une en orden. |

Entradas admitidas: `.docx`, `.odt`, `.pptx`, `.txt`, `.md`, `.markdown`,
`.csv`, imágenes (`.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp`, `.tiff`, `.tif`,
`.gif`) y, en `merge`, archivos `.pdf` existentes.

| Opción | Se aplica a | Descripción |
|---|---|---|
| `-o`, `--output RUTA` | todos | PDF de salida. |
| `--page-size` | todos | `a4` (por defecto) o `letter`. |
| `--no-libreoffice` | `document`, `merge` | Usa siempre el motor integrado. |
| `--exact` | `images` | Ajusta cada página al tamaño de su imagen en lugar de encajarla en una hoja. |

Nombres de salida por defecto: `document` escribe `<nombre>.pdf` junto al
original; `images` escribe `<primera entrada>_images.pdf`; `merge` escribe
`<primera entrada>_merged.pdf`. Si el archivo de salida ya existe, la
herramienta pregunta antes de reemplazarlo (en ejecuciones desatendidas se
conserva el existente) y nunca escribe sobre uno de sus propios archivos de
entrada.

Con LibreOffice instalado, los documentos de oficina conservan su diseño,
imágenes y tablas. Sin él, un motor integrado genera un PDF limpio con el
texto.

```bash
atools pdf_builder document informe.docx
atools pdf_builder images ./escaneos -o escaneos.pdf
atools pdf_builder merge portada.docx ./fotos anexo.pdf -o dossier.pdf
```

### 7.4 Kit de herramientas PDF (`pdf_toolkit`)

Panel: Conversion > PDF Toolkit

Edita PDF existentes sin programas externos.

| Subcomando | Uso | Salida por defecto |
|---|---|---|
| `merge` | `atools pdf_toolkit merge <carpeta o "a.pdf,b.pdf"> <salida.pdf>` | La ruta que indiques |
| `split` | `atools pdf_toolkit split <archivo.pdf> [--out-dir CARPETA]` | `<nombre>_pages/` |
| `extract` | `atools pdf_toolkit extract <archivo.pdf> <páginas> [--out ARCHIVO]` | `<nombre>_extract.pdf` |
| `rotate` | `atools pdf_toolkit rotate <archivo.pdf> <90/180/270> [--pages SEL] [--out ARCHIVO]` | `<nombre>_rotated.pdf` |
| `encrypt` | `atools pdf_toolkit encrypt <archivo.pdf> [contraseña] [--out ARCHIVO]` | `<nombre>_encrypted.pdf` |
| `decrypt` | `atools pdf_toolkit decrypt <archivo.pdf> [contraseña] [--out ARCHIVO]` | `<nombre>_decrypted.pdf` |

Las selecciones de páginas empiezan en 1 y combinan rangos y páginas sueltas:
`"1-3,5,8-10"`. La rotación es en sentido horario y se aplica a todas las
páginas salvo que se indique `--pages`. Si omites la contraseña en `encrypt` o
`decrypt`, se pide sin mostrarla en pantalla, lo que es más seguro que
escribirla en el comando. Todos los subcomandos salvo `split` preguntan antes
de sobrescribir un archivo de salida existente.

```bash
atools pdf_toolkit merge "intro.pdf,cuerpo.pdf,anexo.pdf" libro.pdf
atools pdf_toolkit extract libro.pdf "1-3,10" --out extracto.pdf
atools pdf_toolkit rotate escaneo.pdf 90 --pages "2,4"
atools pdf_toolkit encrypt contrato.pdf
```

---

## 8. Herramientas de IA

Todas las herramientas de IA comparten estas opciones:

| Opción | Descripción |
|---|---|
| `--provider NOMBRE` | Proveedor para esta ejecución. Consulta [Proveedores de IA](#32-proveedores-de-ia). |
| `--model NOMBRE` | Modelo para esta ejecución, en lugar del predeterminado del proveedor. |
| `--key VALOR` | Clave de API para esta ejecución, si no está configurada en `.env`. |

El contenido de los archivos que procesas se envía al proveedor seleccionado.
No uses estas herramientas con material confidencial salvo que las condiciones
del proveedor te resulten aceptables.

### 8.1 Resumidor con IA (`summarizer`)

Panel: AI > Document Summarizer

Genera un resumen ejecutivo con los puntos clave de un documento. Los
documentos largos se dividen en partes y se resumen por etapas.

```bash
atools summarizer <archivo> [--out ARCHIVO] [--provider NOMBRE] [--model NOMBRE]
```

Entradas admitidas: `.pdf`, `.txt`, `.md`, `.py`, `.json`. Los PDF escaneados
sin capa de texto no pueden leerse; pásalos antes por OCR (consulta
[Flujos de trabajo](#11-flujos-de-trabajo)). El resumen se muestra en pantalla
y, con `--out`, se guarda en un archivo.

```bash
atools summarizer informe.pdf --out resumen.txt
atools summarizer notas.md --provider groq
```

### 8.2 Traductor de archivos (`translator`)

Panel: AI > File Translator

Traduce un archivo conservando su estructura: en el código fuente solo se
traducen los comentarios y las cadenas, en los subtítulos se mantienen los
tiempos y la numeración, en JSON solo se traducen los valores (nunca las
claves) y en Markdown se respeta el formato.

```bash
atools translator <archivo> --lang IDIOMA [--out ARCHIVO] [--provider NOMBRE] [--model NOMBRE]
```

Entradas admitidas: `.txt`, `.md`, `.srt`, `.py`, `.json`, `.csv`, `.xml`,
`.html`, `.css`, `.js`. El idioma de destino se escribe con palabras normales
(`Spanish`, `English`, `Portuguese`, `español`, `inglés`...). La terminal
muestra una vista previa de los primeros 4.000 caracteres; usa `--out` para
guardar la traducción completa.

```bash
atools translator subtitulos.srt --lang Spanish --out subtitulos.es.srt
atools translator README.md --lang English --out README.en.md
```

### 8.3 Generador de README (`readme_generator`)

Panel: AI > README Generator

Analiza la estructura de carpetas de un proyecto y sus archivos más
representativos, y redacta un `README.md`. El README generado se escribe en
español.

```bash
atools readme_generator <carpeta-del-proyecto> [--out ARCHIVO]
```

La salida por defecto es `README_generado.md` en la carpeta actual, de modo que
nunca se sobrescribe un `README.md` existente. Se leen hasta diez archivos
clave, y los archivos que suelen contener secretos (`.env`, credenciales,
claves privadas, tokens, `productos_a_monitorear.json`) nunca se envían al
proveedor.

```bash
atools readme_generator ~/proyectos/mi-app --out ~/proyectos/mi-app/README_borrador.md
```

### 8.4 OCR de imágenes (`ocr`)

Panel: AI > Image OCR

Extrae el texto de fotos, capturas de pantalla y escaneos mediante un
proveedor con capacidad de visión.

```bash
atools ocr <imagen-o-carpeta> [opciones]
```

| Opción | Descripción |
|---|---|
| `--out RUTA` | Para una imagen: archivo de salida. Para una carpeta: carpeta de salida. |
| `--markdown` | Reconstruye títulos, listas y tablas como Markdown en lugar de texto plano. |
| `--language IDIOMA` | Indica el idioma principal del texto. |
| `--recursive` | Con una carpeta, incluye subcarpetas. |

Entradas admitidas: `.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp`, `.gif`, `.tif`,
`.tiff`. Con una sola imagen, el texto se muestra en pantalla y solo se guarda
con `--out`. Con una carpeta, se escribe un archivo `.txt` (o `.md`) por
imagen, junto a cada imagen o en `--out`; los archivos existentes nunca se
sobrescriben.

```bash
atools ocr recibo.jpg --out recibo.txt
atools ocr ./escaneos --markdown --language Spanish --out ./escaneos_texto
```

### 8.5 Transcriptor de audio y vídeo (`transcriber`)

Panel: AI > A/V Transcriber

Transcribe el habla de un archivo de audio o vídeo a subtítulos SRT o a texto
plano. Solo Gemini, OpenAI y Groq admiten audio.

```bash
atools transcriber <archivo> [--mode {srt,txt}] [--out ARCHIVO] [--provider NOMBRE]
```

| Opción | Descripción |
|---|---|
| `--mode` | `srt`, subtítulos con tiempos (por defecto), o `txt`, transcripción en texto plano. |
| `--out ARCHIVO` | Archivo de salida. Por defecto: el nombre del original con `.srt` o `.txt`. |

Notas sobre los proveedores:

- **OpenAI y Groq** usan modelos de voz específicos y devuelven tiempos
  precisos, pero aceptan archivos de hasta 25 MB.
- **Gemini** acepta archivos más grandes. Sus tiempos los genera el modelo y
  pueden ser menos precisos.

```bash
atools transcriber entrevista.mp3 --mode txt
atools transcriber clase.mp4 --mode srt --provider gemini --out clase.srt
```

Para grabaciones largas con OpenAI o Groq, comprime antes el audio, por
ejemplo `ffmpeg -i clase.mp4 -vn -ac 1 -b:a 48k clase.mp3`.

---

## 9. Herramientas web y multimedia

### 9.1 Monitor de precios (`monitor`)

Panel: Web & Multimedia > Price Monitor

Sigue precios en MercadoLibre y Amazon, guarda un historial y envía alertas
cuando un precio alcanza tu objetivo, baja un porcentaje determinado o cambian
las existencias. Configúralo antes como se describe en
[Monitor de precios](#34-monitor-de-precios).

```bash
atools monitor [--now] [--history] [--interval MINUTOS]
```

| Opción | Descripción |
|---|---|
| `--now` | Hace una comprobación y termina. |
| `--history` | Muestra el historial de precios guardado. |
| `--interval N` | Comprueba de forma continua cada N minutos. Por defecto `60`. |
| (sin opciones) | Comprueba cada 60 minutos hasta que lo detengas con `Ctrl+C`. |

Las alertas aparecen en la terminal y, si Telegram está configurado, en tu
teléfono. El historial de precios se guarda en una base de datos dentro del
directorio de datos.

```bash
atools monitor --now
atools monitor --interval 30
```

Para comprobaciones desatendidas, es preferible programar `atools monitor
--now` (cron, temporizador de systemd, tarea de Termux:API) que dejar una
terminal abierta.

### 9.2 Descargador de YouTube (`youtube_downloader`)

Panel: Web & Multimedia > YouTube Downloader

Descarga vídeos o audio de YouTube mediante `yt-dlp`.

```bash
atools youtube_downloader <url> [--mode {video,audio}] [--playlist] [--no-resume]
```

| Opción | Descripción |
|---|---|
| `--mode video` | La mejor calidad disponible en MP4 (por defecto). |
| `--mode audio` | Solo audio, convertido a MP3 con la mejor calidad. Requiere `ffmpeg`. |
| `--playlist` | Descarga la lista completa. Los enlaces a la página de una lista (`/playlist?list=...`) se detectan automáticamente. Un enlace a un vídeo que se reproduce dentro de una lista o un Mix (`watch?v=...&list=...`) descarga solo ese vídeo, salvo que se use esta opción. |
| `--no-resume` | No reanuda descargas parciales ni omite elementos ya descargados. |

Los archivos se guardan en tu carpeta de Descargas. Una lista de reproducción
va a una subcarpeta con su nombre, con cada archivo numerado
(`001 - Título.mp4`). Los registros de descargas terminadas, en la carpeta de
Descargas (`.yt_archive.txt` para vídeo y `.yt_archive_audio.txt` para audio),
permiten volver a ejecutar la misma lista para obtener solo lo nuevo. Vídeo y
audio se registran por separado, así que puedes descargar el MP3 de un vídeo
que ya tienes.

```bash
atools youtube_downloader "https://youtu.be/ID_DEL_VIDEO"
atools youtube_downloader "https://www.youtube.com/playlist?list=ID_DE_LISTA" --mode audio
```

Descarga solo contenido que tengas derecho a guardar.

### 9.3 Descargador de Instagram (`instagram_downloader`)

Panel: Web & Multimedia > Instagram Downloader

Descarga fotos, vídeos, reels y carruseles de una publicación, o el contenido
de un perfil completo, sus historias y sus historias destacadas.

```bash
atools instagram_downloader <url-o-@usuario> [opciones]
```

| Opción | Descripción |
|---|---|
| `--media` | `all` (por defecto), `images` o `videos`. |
| `--limit N` | Solo perfiles: descarga las N publicaciones más recientes. |
| `--cookies ARCHIVO` | Archivo de cookies de la sesión. Por defecto: la variable `INSTAGRAM_COOKIES`. |
| `--browser NOMBRE` | Lee la sesión desde un navegador. |
| `--out-dir CARPETA` | Destino. Por defecto: `Descargas/Instagram`. |

Entrada aceptada: un enlace a una publicación o reel, un enlace a un perfil,
un `@usuario`, o un enlace a historias o destacadas. Los archivos se guardan
como `<carpeta>/<cuenta>/<publicación>_<n>.<ext>`; al repetir el mismo comando
se omiten los archivos ya descargados. Las historias, las destacadas y las
cuentas privadas requieren sesión (consulta
[Sesión de Instagram](#33-sesión-de-instagram-opcional)).

```bash
atools instagram_downloader "https://www.instagram.com/p/ID_PUBLICACION/"
atools instagram_downloader @cuenta --limit 20 --media images
atools instagram_downloader "https://www.instagram.com/stories/cuenta/" --cookies ~/privado/ig.txt
```

### 9.4 Recortador web (`web_clipper`)

Panel: Web & Multimedia > Web Clipper

Extrae el artículo principal de una página web, sin menús, anuncios ni barras
laterales, como Markdown o texto plano.

```bash
atools web_clipper <url> [opciones]
```

| Opción | Descripción |
|---|---|
| `--text` | Texto plano en lugar de Markdown. |
| `--no-images` | Elimina las referencias a imágenes (solo Markdown). |
| `--out ARCHIVO` | Guarda en este archivo. |
| `--save` | Guarda con un nombre generado a partir del título de la página, en la carpeta actual. |
| `--timeout N` | Tiempo de espera de red en segundos. Por defecto `20`. |

Sin `--out` ni `--save`, el resultado se muestra en pantalla. Si la URL no
lleva esquema, se asume `https://`.

```bash
atools web_clipper https://example.com/articulo --out articulo.md
atools web_clipper example.com/noticias/nota --text --save
```

---

## 10. Utilidades

### 10.1 Extractor de metadatos (`metadata`)

Panel: Utilities > Metadata Extractor

Muestra los metadatos de una imagen (cámara, fechas, ubicación GPS y otros
campos EXIF) o de un PDF (propiedades del documento, número de páginas, estado
de cifrado), además de información básica del archivo. Imágenes admitidas:
`.jpg`, `.jpeg`, `.png`, `.tiff`, `.webp`, `.bmp`. También puede generar una
copia de una imagen sin datos EXIF.

```bash
atools metadata <archivo> [--export ARCHIVO] [--clean-exif]
```

| Opción | Descripción |
|---|---|
| `--export ARCHIVO` | Guarda los metadatos como JSON o CSV, según la extensión. |
| `--clean-exif` | Solo imágenes: escribe `<nombre>_clean.<ext>` sin EXIF. El original se conserva. |

```bash
atools metadata foto.jpg
atools metadata foto.jpg --clean-exif      # antes de compartir una foto públicamente
```

Las fotos de los teléfonos suelen incluir la ubicación exacta donde se
tomaron. Límpialas antes de publicarlas.

### 10.2 Gestor de contraseñas (`password_generator`)

Panel: Utilities > Password Manager

Genera contraseñas y frases de contraseña, evalúa su fortaleza y comprueba si
una contraseña aparece en filtraciones de datos conocidas.

| Subcomando | Uso |
|---|---|
| `generate` | Contraseñas de caracteres aleatorios. |
| `passphrase` | Contraseñas formadas por palabras, más fáciles de recordar. |
| `check` | Evalúa una contraseña y la busca en HaveIBeenPwned. |
| `copy` | Copia una contraseña al portapapeles. |

**generate**

| Opción | Descripción |
|---|---|
| `-l`, `--length N` | Longitud. Por defecto `16`, mínimo `4`. |
| `-n`, `--count N` | Cuántas generar. Por defecto `5`. |
| `--no-upper` | Excluye mayúsculas. |
| `--no-digits` | Excluye dígitos. |
| `--no-special` | Excluye símbolos. |
| `--no-ambiguous` | Excluye caracteres que se confunden entre sí (`l`, `1`, `O`, `0`). |

**passphrase**

| Opción | Descripción |
|---|---|
| `-w`, `--words N` | Número de palabras. Por defecto `4`. |
| `-n`, `--count N` | Cuántas generar. Por defecto `5`. |
| `-s`, `--separator S` | Separador entre palabras. Por defecto `-`. |
| `--no-capitalize` | No pone en mayúscula la inicial de cada palabra. |
| `--no-number` | No añade un número. |
| `--special` | Añade un símbolo. |

**check** y **copy** aceptan la contraseña como argumento opcional. Si la
omites, la herramienta la pide sin mostrarla, lo que evita que quede en el
historial de la terminal. `check --offline` omite la consulta de filtraciones.

La consulta de filtraciones usa k-anonimato: solo se envían los cinco primeros
caracteres del hash SHA-1 de la contraseña, así que ni la contraseña ni su
hash completo salen de tu equipo. La fortaleza se indica como Very Weak, Weak,
Moderate, Strong o Very Strong, junto con la entropía estimada en bits.

```bash
atools password_generator generate --length 24 --count 3 --no-ambiguous
atools password_generator passphrase --words 5 --separator "."
atools password_generator check
```

### 10.3 Bóveda de cifrado (`vault`)

Panel: Utilities > Encryption Vault

Cifra y descifra archivos o carpetas completas con una contraseña.

```bash
atools vault <archivo-o-carpeta> {encrypt,decrypt} [opciones]
```

| Opción | Descripción |
|---|---|
| `--password-file ARCHIVO` | Lee la contraseña de la primera línea de un archivo. Útil en scripts. |
| `--password TEXTO` | Pasa la contraseña directamente. No recomendado: otros usuarios pueden verla en la lista de procesos. |
| `--out-dir CARPETA` | Escribe los resultados en esta carpeta en lugar de junto a cada archivo. |
| `--remove-originals` | Borra cada archivo original después de procesarlo con éxito. Pide confirmación. |
| `--shred` | Sobrescribe cada original con datos aleatorios antes de borrarlo. Implica `--remove-originals`. |
| `--no-recursive` | No procesa subcarpetas. |

Comportamiento:

- Sin opción de contraseña, esta se pide dos veces al cifrar y una al
  descifrar, sin mostrarla.
- Una contraseña de menos de 12 caracteres, o que combine menos de tres tipos
  entre minúsculas, mayúsculas, dígitos y símbolos, provoca un aviso y una
  confirmación.
- Cifrar `informe.pdf` produce `informe.pdf.enc`. Descifrar quita el sufijo
  `.enc`.
- Cifrar una carpeta procesa todos sus archivos; descifrar una carpeta procesa
  todos los archivos `.enc`.
- Cualquier modificación de un archivo cifrado, o una contraseña incorrecta,
  se detecta; no se genera ninguna salida corrupta.
- Los archivos cifrados con versiones anteriores de la herramienta se siguen
  pudiendo descifrar.

Detalles técnicos: la clave se deriva con scrypt (que exige mucha memoria y
encarece los intentos de adivinar la contraseña), y los datos se cifran con
AES-256-GCM en bloques autenticados de 1 MiB, así que se procesan archivos de
cualquier tamaño con poca memoria.

```bash
atools vault ./privado encrypt
atools vault ./privado decrypt
atools vault impuestos.pdf encrypt --remove-originals
atools vault ./copias encrypt --password-file ~/.config/atools/password
```

Importante:

- **No hay recuperación de contraseña.** Si pierdes la contraseña, nadie puede
  recuperar los datos.
- En discos SSD, tarjetas de memoria y teléfonos, `--shred` no puede
  garantizar que los datos antiguos se borren físicamente, porque el
  controlador del almacenamiento puede conservar copias. Dificulta la
  recuperación casual, nada más.
- Protege el archivo de contraseña con permisos restrictivos:
  `chmod 600 ARCHIVO`.

### 10.4 Verificador de integridad (`integrity`)

Panel: Utilities > Integrity Checker

Registra una suma de comprobación de cada archivo de una carpeta y más tarde
verifica que nada se haya modificado, dañado o borrado. Útil para copias de
seguridad, discos externos y transferencias de archivos.

**create**

```bash
atools integrity create <carpeta> [opciones]
```

| Opción | Descripción |
|---|---|
| `-o`, `--output ARCHIVO` | Ruta del manifiesto. Por defecto: `<carpeta>/checksums.<algoritmo>`. |
| `-a`, `--algorithm` | `md5`, `sha1`, `sha256` (por defecto) o `sha512`. |
| `-x`, `--exclude PATRONES` | Patrones de nombre a excluir. |
| `--hidden` | Incluye archivos ocultos. |

**verify** (solo lectura)

```bash
atools integrity verify <carpeta> [opciones]
```

| Opción | Descripción |
|---|---|
| `-m`, `--manifest ARCHIVO` | Manifiesto a usar. Por defecto: el archivo `checksums.*` de la carpeta. |
| `--extra` | Informa también de los archivos que están en el disco pero no en el manifiesto. |
| `-x`, `--exclude PATRONES` | Patrones a ignorar en la búsqueda de `--extra`. |
| `--hidden` | Incluye archivos ocultos en la búsqueda de `--extra`. |

El resultado enumera los archivos correctos, modificados, ausentes o
ilegibles. El código de salida es `1` si algún archivo está modificado, ausente
o ilegible. El formato del manifiesto es compatible con `sha256sum -c` y
herramientas similares del sistema.

```bash
atools integrity create /media/usb/fotos
atools integrity verify /media/usb/fotos --extra
```

### 10.5 Gestor de archivos .env (`env_manager`)

Panel: Utilities > Dotenv Manager

Ayuda a gestionar los archivos `.env`, que suelen contener secretos.

| Acción | Uso | Resultado |
|---|---|---|
| `generate` | `atools env_manager generate .env [--out ARCHIVO]` | Escribe una plantilla con las mismas claves y los valores vacíos. Por defecto: `.env.example`. Los comentarios se conservan, pero las asignaciones comentadas (`# CLAVE=valor`) también pierden su valor. |
| `scan` | `atools env_manager scan <carpeta>` | Enumera los archivos `.env`, `*.env.local` y `*.env.development`, omitiendo `node_modules`, `venv`, `.venv`, `env`, `.git` y `__pycache__`. |
| `validate` | `atools env_manager validate .env --example .env.example` | Informa de las claves que faltan en `.env` y de las que no están en la plantilla. Código de salida `1` si difieren. |

```bash
atools env_manager scan ~/proyectos
atools env_manager validate .env --example .env.example
```

Asegúrate de que cada archivo que informe `scan` esté incluido en el
`.gitignore` del proyecto.

### 10.6 Verificador de tipo de archivo (`file_type`)

Panel: Utilities > File Type Check

Lee los primeros bytes de cada archivo (su firma) para confirmar que el
archivo es realmente lo que indica su extensión. Detecta, por ejemplo, un
ejecutable disfrazado de `.jpg` o un archivo comprimido renombrado.

```bash
atools file_type <archivo-o-carpeta> [opciones]
```

| Opción | Descripción |
|---|---|
| `--no-recursive` | No busca en subcarpetas. |
| `-x`, `--exclude PATRONES` | Patrones de nombre a omitir. |
| `--export ARCHIVO` | Guarda un informe CSV. |
| `--show-unknown` | Enumera también los archivos sin firma reconocida. |

| Veredicto | Significado |
|---|---|
| ok | La firma coincide con la extensión. |
| mismatch | El contenido es de un tipo distinto al de la extensión. El código de salida es `1`. |
| unnamed | Un formato reconocido bajo una extensión sin regla (por ejemplo, un PNG llamado `.dat`). Merece un vistazo. |
| unknown | No se reconoció ninguna firma. Es normal en formatos de texto (`.txt`, `.csv`, `.md`, `.py`). |

No abras un archivo marcado como mismatch hasta saber por qué su extensión es
incorrecta.

```bash
atools file_type ~/Descargas --export tipos.csv
```

### 10.7 Autenticidad FLAC (`flac_check`)

Panel: Utilities > FLAC Authenticity

Determina si los archivos `.flac` contienen realmente audio sin pérdida o si
son archivos con pérdida (como MP3) recodificados como FLAC. Requiere `ffmpeg`
para el análisis de audio.

```bash
atools flac_check <archivo-o-carpeta> [opciones]
```

| Opción | Descripción |
|---|---|
| `--no-recursive` | No busca en subcarpetas. |
| `-x`, `--exclude PATRONES` | Patrones a omitir, por ejemplo `"demos/*"`. |
| `--export ARCHIVO` | Guarda un informe CSV. |
| `--spectrograms CARPETA` | Guarda una imagen del espectro por archivo, para revisarla visualmente. |
| `--no-md5` | Omite la decodificación completa de cada archivo. Mucho más rápido, pero se pierden dos comprobaciones: la corrupción y los archivos de 24 bits que en realidad son de 16 bits rellenados con ceros. |
| `--seconds N` | Segundos de audio analizados por archivo. Por defecto `30`. |
| `--all` | Enumera también los archivos que superaron la prueba. |

| Veredicto | Significado |
|---|---|
| authentic | Audio de rango completo y la suma de comprobación interna del archivo coincide. Con `--no-md5` solo significa audio de rango completo: no se comprobaron ni la suma ni la profundidad de bits. |
| transcoded | Corte brusco de frecuencias típico de un codificador con pérdida. Fue un MP3 o similar. |
| upscaled | La frecuencia de muestreo o la profundidad de bits declaradas son mayores que el contenido real (por ejemplo, "24 bits/96 kHz" que en realidad es 16 bits/44,1 kHz). La profundidad de bits solo se comprueba sin `--no-md5`. |
| corrupt | La suma de comprobación guardada en el archivo no coincide con su audio. Es una prueba, no una estimación. |
| inconclusive | No hay suficiente contenido de alta frecuencia para decidir. Es habitual en grabaciones suaves, antiguas o con poca instrumentación. No es una acusación. |
| unreadable | No es un FLAC válido o no pudo decodificarse. |

El código de salida es `1` cuando algún archivo es transcoded, upscaled,
corrupt o unreadable. Un MP3 a 320 kbps y un máster de CD con un filtro
pronunciado cerca de 20 kHz pueden ser indistinguibles; en ese caso el
veredicto es inconclusive en lugar de una suposición. Usa `--spectrograms`
para revisar los casos dudosos.

```bash
atools flac_check ~/Música --no-md5 --export informe_flac.csv    # primera pasada rápida
atools flac_check ~/Música/Album --spectrograms ./espectros --all  # comprobación completa
```

Sin `ffmpeg`, solo se revisan las cabeceras y el análisis de audio se indica
como omitido, nunca como superado.

---

## 11. Flujos de trabajo

Las herramientas pueden encadenarse. Algunas combinaciones habituales:

**Resumir un documento escaneado.** El OCR produce texto que el resumidor puede
leer.

```bash
atools converter escaneo.pdf png --from-pdf    # escribe escaneo_pages/page_001.png, ...
atools ocr escaneo_pages --out escaneo_texto
cat escaneo_texto/*.txt > escaneo.txt
atools summarizer escaneo.txt --out resumen.txt
```

**Guardar y traducir un artículo.**

```bash
atools web_clipper https://example.com/articulo --out articulo.md
atools translator articulo.md --lang Spanish --out articulo.es.md
```

**Subtitular un vídeo en otro idioma.**

```bash
atools transcriber charla.mp4 --mode srt --out charla.srt
atools translator charla.srt --lang Spanish --out charla.es.srt
```

**Preparar fotos para publicar.**

```bash
atools image_processor ./evento --op resize --max-size 1600 --out-dir ./web
atools image_processor ./web --op watermark --text "(c) Estudio" --out-dir ./final
for f in ./final/*.jpg; do atools metadata "$f" --clean-exif; done
```

**Copia de seguridad protegida.**

```bash
atools archiver create ~/Documentos -x "*.tmp" --apply -o documentos.zip
atools vault documentos.zip encrypt --remove-originals     # produce documentos.zip.enc
cp documentos.zip.enc /media/usb/copias/
atools integrity create /media/usb/copias
# más adelante, para confirmar que la copia está intacta:
atools integrity verify /media/usb/copias
```

**Limpiar una biblioteca de fotos.**

```bash
atools duplicate_finder ~/Imágenes --export duplicados.csv
atools similar_images ~/Imágenes --export similares.csv
# revisa ambos informes y después:
atools duplicate_finder ~/Imágenes --delete
atools similar_images ~/Imágenes --apply
```

---

## 12. Solución de problemas

| Problema | Solución |
|---|---|
| `atools: command not found` | `~/.local/bin` no está en tu `PATH`. Añade `export PATH="$HOME/.local/bin:$PATH"` a `~/.bashrc` o `~/.zshrc` y abre una terminal nueva. En una instalación manual, activa el entorno virtual. |
| El instalador indica que falta el módulo `venv` | Instálalo: `sudo apt-get install python3-venv` (Debian, Ubuntu). |
| La cabecera del panel muestra la clave como "not set" | Falta la clave del proveedor activo. Revisa `AI_PROVIDER` y la variable correspondiente en `.env`, y confirma que el archivo `.env` está en una de las ubicaciones de la [sección 3.1](#31-dónde-se-leen-los-archivos-de-configuración). |
| "unknown $AI_PROVIDER" | `AI_PROVIDER` contiene un nombre no válido. Usa uno de los valores de la tabla de proveedores. |
| Una herramienta de IA rechaza el proveedor | El proveedor no tiene la capacidad necesaria (por ejemplo, DeepSeek no tiene visión). El mensaje enumera los proveedores válidos. |
| La transcripción falla por tamaño | OpenAI y Groq aceptan hasta 25 MB. Comprime el audio o usa `--provider gemini`. |
| Una herramienta en simulación no hizo nada | Es lo esperado. Añade `--apply` cuando la vista previa te parezca correcta. |
| Una confirmación se omitió en un script | Las ejecuciones desatendidas responden "no". Usa el interruptor explícito (`--delete`, `--apply`) cuando la herramienta lo ofrezca. |
| Falla la conversión de PDF a imagen | Instala Poppler (`poppler-utils`). Si el mensaje menciona `pdf2image`, tu instalación es anterior a esa dependencia: actualiza como se indica en la [sección 2.6](#26-actualizar). |
| Un documento de oficina se convirtió sin imágenes | LibreOffice no está instalado; instálalo para conservar el diseño completo. |
| Todos los resultados FLAC son inconclusive u omitidos | Instala `ffmpeg`. |
| Una descarga de YouTube deja el audio y el vídeo por separado | Instala `ffmpeg`, que une las pistas. |
| Fallan las historias o los perfiles privados de Instagram | Proporciona una sesión con `--cookies` o `--browser`. Vuelve a exportar las cookies si la sesión caducó. |
| "MercadoLibre asked for an account verification" | MercadoLibre bloquea las peticiones automáticas desde tu conexión. Configura `ml_access_token` ([sección 3.4](#34-monitor-de-precios)). Si ya está configurado, comprueba que sea válido y no haya caducado. |
| No se detecta el precio | Usa una URL de producto limpia, sin parámetros de seguimiento. Para MercadoLibre, configura `ml_access_token`. Los cambios en la página de la tienda pueden romper la extracción. |
| No llegan mensajes de Telegram | Confirma el token y el identificador de chat, y que enviaste `/start` a tu bot. |
| El texto se ve desalineado o los colores son incorrectos | Usa una terminal con soporte de Unicode y 256 colores y amplía la ventana. Por debajo de 72 columnas el panel usa una cabecera compacta. |

El archivo de registro (`automation_tools.log` en el directorio de datos)
guarda los detalles de cada ejecución y es el primer lugar donde mirar cuando
algo falla.

---

## 13. Referencia

### 13.1 Ubicación de los datos

La herramienta guarda su propio estado en un directorio de datos por usuario,
nunca en la carpeta del proyecto:

| Sistema | Directorio de datos |
|---|---|
| Linux, Termux | `~/.local/share/automation-tools/` (o `$XDG_DATA_HOME/automation-tools/`) |
| macOS | `~/Library/Application Support/automation-tools/` |
| Windows | `%LOCALAPPDATA%\automation-tools\` |

| Archivo | Contenido |
|---|---|
| `automation_tools.log` | Registro de actividad. |
| `historial_precios.db` | Historial del monitor de precios. |
| `.organizer_history/` | Registros para deshacer del organizador de Descargas. |
| `.menu_history.json` | Herramientas usadas recientemente en el panel. |
| `.env`, `productos_a_monitorear.json` | Tu configuración, si la guardas aquí. |

### 13.2 Índice de herramientas

| Herramienta | Comando | Sección del panel | Modifica archivos |
|---|---|---|---|
| Renombrador masivo | `renamer` | Files | Con `--apply` |
| Organizador de Descargas | `organizer` | Files | Sí (se puede deshacer) |
| Buscador de duplicados | `duplicate_finder` | Files | Tras confirmar o con `--delete` |
| Fotos similares | `similar_images` | Files | Con `--apply` y confirmación |
| Limpiador de espacio | `space_cleaner` | Files | Con `--apply` y confirmación |
| Archivador | `archiver` | Files | Escribe archivos nuevos con `--apply` |
| Analizador de registros | `log_analyzer` | Files | No |
| Conversor de imágenes | `converter` | Conversion | Escribe archivos nuevos |
| Procesador de imágenes | `image_processor` | Conversion | Escribe archivos nuevos |
| Creador de PDF | `pdf_builder` | Conversion | Escribe archivos nuevos |
| Kit de herramientas PDF | `pdf_toolkit` | Conversion | Escribe archivos nuevos |
| Resumidor con IA | `summarizer` | AI | Solo con `--out` |
| Traductor de archivos | `translator` | AI | Solo con `--out` |
| Generador de README | `readme_generator` | AI | Escribe un archivo nuevo |
| OCR de imágenes | `ocr` | AI | Escribe archivos nuevos |
| Transcriptor de audio y vídeo | `transcriber` | AI | Escribe un archivo nuevo |
| Monitor de precios | `monitor` | Web & Multimedia | Solo su propia base de datos |
| Descargador de YouTube | `youtube_downloader` | Web & Multimedia | Escribe archivos nuevos |
| Descargador de Instagram | `instagram_downloader` | Web & Multimedia | Escribe archivos nuevos |
| Recortador web | `web_clipper` | Web & Multimedia | Solo con `--out` o `--save` |
| Extractor de metadatos | `metadata` | Utilities | Escribe un archivo nuevo con `--clean-exif` |
| Gestor de contraseñas | `password_generator` | Utilities | No |
| Bóveda de cifrado | `vault` | Utilities | Escribe archivos nuevos; borra originales solo si se pide |
| Verificador de integridad | `integrity` | Utilities | `create` escribe un manifiesto; `verify` es de solo lectura |
| Gestor de archivos .env | `env_manager` | Utilities | `generate` escribe una plantilla |
| Verificador de tipo de archivo | `file_type` | Utilities | No |
| Autenticidad FLAC | `flac_check` | Utilities | No |

### 13.3 Acceso a la red

| Herramienta | Se conecta a |
|---|---|
| Herramientas de IA | El proveedor de IA seleccionado. Se le envía el contenido de los archivos. |
| `monitor` | MercadoLibre, Amazon y, si está configurado, Telegram. |
| `youtube_downloader` | YouTube. |
| `instagram_downloader` | Instagram. |
| `web_clipper` | La página solicitada. |
| `password_generator check` | HaveIBeenPwned, con solo un prefijo de 5 caracteres del hash. |

Todas las demás herramientas funcionan completamente sin conexión.

### 13.4 Más información

- [CLI cookbook](CLI.md): un ejemplo ejecutable por herramienta.
- [Dependencias](DEPENDENCIES.md): programas opcionales y notas por plataforma.
