# <img src="src/frontend/icons/icon.svg" width="32" alt=""> FinanceTracker

*[English](README.md)*

Mira en qué se va tu dinero cada mes con los extractos de tu banco, sin dárselos a nadie. Es para quien quiere entender sus gastos y no quiere entregar a una app las claves del banco ni sus movimientos.

**[Abrir la app](https://financetracker-app.pages.dev/)** · gratis, sin cuenta y con los datos en tu dispositivo

<p>
  <img src="src/web/pictures/month.webp" width="230" alt="Un mes: lo gastado hasta hoy frente al mes anterior, y el gasto por categorías">
  <img src="src/web/pictures/year.webp" width="230" alt="Un año: lo ahorrado cada mes y a dónde fue el dinero">
  <img src="src/web/pictures/import.webp" width="230" alt="Lo que ves tras el primer extracto: tu dinero en cada cuenta">
</p>

*Todos los datos de las capturas son inventados.*

## Qué hace

- **Lee los extractos en CSV de tus bancos**, varios a la vez. Añades el primero y ves tu dinero, sin revisarlo movimiento a movimiento.
- **Empareja los traspasos entre tus propias cuentas**, para que no cuenten como gasto ni ingreso.
- **No añade dos veces** lo que ya tenías, y puede deshacer una importación entera.
- **Pone categoría a los comercios conocidos**, con una lista que va dentro de la app. Lo que tú elijas cuenta más, y puedes escribir tus reglas.
- **Enseña** cada mes frente al anterior, el año, tu patrimonio y una previsión.

## Instalarla

Funciona en el navegador, pero instalada se abre con su propio icono y sin conexión, y es más difícil que el sistema borre sus datos.

- **iPhone y iPad:** instálala *antes* de añadir nada. Abre [la app](https://financetracker-app.pages.dev/app/) en Safari, pulsa *Compartir*, después *Añadir a pantalla de inicio*, y usa el icono nuevo.
- **Android:** abre [la app](https://financetracker-app.pages.dev/app/) en Chrome y elige *Instalar aplicación* en su menú. Después podrás compartir un extracto desde la app de tu banco y elegir FinanceTracker.
- **Ordenador:** Chrome y Edge enseñan un botón para instalarla en la barra de direcciones.

### App para Android, sin permiso de internet

También hay una app para Android 10 o posterior con todo dentro. No tiene permiso para usar internet, así que el propio Android no la deja enviar nada. [Cómo comprobarlo](android/README.md#check-the-one-that-is-published) (en inglés).

1. Descarga `FinanceTracker.apk` de [las versiones publicadas](https://github.com/ribes14/financetracker-app/releases). Si no hay ninguna, todavía no está publicada: usa el navegador.
2. Ábrelo. Android te pide que permitas a tu navegador instalar apps, y Play Protect puede ofrecerte analizarla.
3. Para actualizar, descarga la nueva y ábrela. Se instala encima y tus datos se conservan: **no la desinstales antes**. La app no puede buscar versiones nuevas, pero [Obtainium](https://github.com/ImranR98/Obtainium) puede vigilar esa página por ti.

Durante 2027, y cada vez en más países, Android pedirá además que los autores se registren en Google. Las notas de cada versión dicen qué hacer si tu móvil la frena. De qué está hecha, cómo construirla y cómo comprobarla: [android/](android/README.md) (en inglés).

Necesita Chrome, Edge o Firefox de 2023 o posterior, o iOS 16.4 o posterior. La primera vez descarga unos 17 MB.

## Bancos

| | |
|---|---|
| Revolut, ImaginBank, Trade Republic, MyInvestor | Los reconoce sin hacer nada. De Revolut, también los ahorros y los fondos, cada uno en su cuenta |
| Cualquier otro que dé un CSV en euros | La primera vez le dices qué es cada columna, y lo recuerda |

No lee PDF ni entiende otras monedas. Este proyecto no tiene relación con ningún banco.

## Privacidad, y cómo comprobarla

La página descarga el programa entero y lo ejecuta dentro de tu navegador. No hay servidor con tus datos, ni cuenta, ni cookies, ni estadísticas.

No te fíes de nuestra palabra:

1. **Modo avión.** Instala la app, ábrela una vez, corta la conexión e importa un extracto.
2. **Panel de red.** En un ordenador, pulsa F12, abre *Red* e importa un archivo. Solo verás archivos de la app.
3. **La política.** La página de la app lleva `connect-src 'none'` en su [política de seguridad](src/backend/device/build.py). El propio navegador no la deja conectar con nada, tampoco al proceso que tiene tus datos.
4. **Las pruebas.** [Importan extractos inventados](src/backend/tests/device) en un navegador real, miran cada petición e intentan enviar algo de muchas formas.
5. **La versión.** [Constrúyela tú y compárala](#construir-y-verificar-una-versión) con lo que sirve la web, archivo a archivo.

## Límites

- **La web podría cambiar.** Quien la publica podría poner otra versión mañana, como en cualquier página. Por eso se puede comparar.
- **La barrera tiene huecos.** El navegador no impide que una página pida archivos a su propio sitio ni que abra otra dirección. La app no lo usa para enviar nada, pero ahí la garantía es el código y sus pruebas.
- **Los datos no van cifrados en el dispositivo.** Los protege su bloqueo. Una extensión del navegador podría leerlos.
- **El navegador puede borrarlos**, por ejemplo si le falta espacio. Guarda una copia.
- **No hay sincronización** entre dispositivos.
- **La app está solo en inglés** por ahora.
- Las cifras son orientativas. No son asesoramiento financiero ni fiscal.

## Copias

Tus datos solo están en tu dispositivo: si lo pierdes, una copia es la única forma de recuperarlos. *Settings → Save a copy* te da un archivo con todo, y puedes protegerlo con contraseña. *Settings → Restore a copy* lo abre, ahí o en otro dispositivo. La app te avisa cuando hace tiempo que no guardas una.

Si olvidas la contraseña, nadie puede recuperar la copia. El formato está [documentado](docs/COPIAS.md), y [un pequeño programa](src/frontend/device/open-copy.mjs) la abre sin la app.

## Preguntas frecuentes

<details><summary>¿De verdad es gratis? ¿Dónde está el truco?</summary>

No lo hay. Son archivos estáticos, así que publicarla no cuesta casi nada. No hay publicidad ni versión de pago.
</details>
<details><summary>¿Puedo ver lo mismo en el móvil y en el ordenador?</summary>

Puedes llevar una copia de uno a otro, pero sustituye a lo que haya.
</details>
<details><summary>Ha desaparecido todo. ¿Qué ha pasado?</summary>

Cada navegador, ventana privada e icono instalado guarda lo suyo, así que mira primero en los demás. Si no está en ninguno, restaura tu última copia.
</details>
<details><summary>¿Cómo aviso de un problema con un archivo de mi banco?</summary>

Envía solo la fila de los títulos y una fila inventada con la misma forma. Los avisos son públicos: nunca adjuntes un extracto real, una copia ni una captura con tus movimientos.
</details>

Hay más en [la ayuda](https://financetracker-app.pages.dev/ayuda/).

---

## Cómo funciona

```mermaid
flowchart LR
  S[Archivos estáticos] -->|solo la app| L[Página oculta<br>que los trae]
  L --> P[Pantallas]
  P <-->|mensajes| W[Worker: Python y SQLite<br>en WebAssembly]
  W <--> D[(Almacenamiento<br>de tu navegador)]
```

La app está escrita en Python (Flask y SQLite), con pantallas en JavaScript sin dependencias. [Pyodide](https://pyodide.org) ejecuta ese mismo Python dentro del navegador, y lo que las pantallas pedirían a un servidor lo responde un worker en tu dispositivo. Solo la página que trae los archivos puede hablar con el sitio, y nunca recibe datos.

| Dónde | Qué |
|---|---|
| `src/backend/ft/` | Leer extractos, clasificar, emparejar y guardar |
| `src/backend/app.py` | Las rutas que usan las pantallas |
| `src/frontend/` | Las pantallas |
| `src/frontend/device/` | Lo que solo tiene la versión del navegador |
| `src/web/` | Las páginas del sitio |
| `android/` | La app para Android, con el sitio dentro |
| `src/backend/device/build.py` | Lo construye todo |

## Ejecutarla en tu ordenador

Hace falta Python 3.11 o posterior y Node 22 o posterior. No hay que instalar nada más.

```bash
python3 src/backend/device/build.py --out build/site
python3 -m http.server 8000 --bind 127.0.0.1 --directory build/site      # y abre http://localhost:8000
```

Mientras trabajas en las pantallas, añade `--cache build/cache` para saltarte la parte lenta.

La misma app también funciona **en tu propio servidor**, con los datos allí en vez de en el navegador: [docs/SERVER.md](docs/SERVER.md) (en inglés).

## Pruebas

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r src/backend/requirements.txt -r src/backend/requirements-dev.txt
(cd src/backend && python -m pytest)
node --test --test-concurrency=1 src/backend/tests/device/*.test.mjs      # con un Chrome real; CHROME dice dónde está
```

## Construir y verificar una versión

El mismo código da siempre los mismos archivos. Para comparar un sitio con este código:

```bash
git checkout <la versión del sitio>
python3 src/backend/device/build.py --compare https://financetracker-app.pages.dev/
```

Construye el sitio, descarga el publicado y dice qué archivos son distintos. Cada sitio lleva además su `SHA256SUMS.txt`, y las ejecuciones del flujo *Publish* enseñan la suma de cada construcción. Todo lo que se descarga para construirlo (Pyodide y sus paquetes) tiene versión y suma fijas en [runtime.py](src/backend/device/runtime.py).

## Contribuir

Se agradecen avisos, formatos de otros bancos (¡inventados!) y código: mira [CONTRIBUTING.md](CONTRIBUTING.md). Para un problema de seguridad, [SECURITY.md](SECURITY.md).

## Licencia

[MIT](LICENSE). La app incluye otro software libre, que figura con sus licencias en el sitio y en `LICENSES.txt` al construirla. La letra es Plus Jakarta Sans, con la [SIL Open Font License](src/frontend/fonts/OFL.txt).
