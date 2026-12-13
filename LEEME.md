# Bot de chollos iPhone en GitHub (gratis y sin tarjeta)

El bot funciona en GitHub, así que no hace falta que tu ordenador esté encendido.

Cada 5 minutos (en la práctica, cada 5–20, porque GitHub a veces se retrasa) busca **iPhone 14 o más nuevos** anunciados por **120–450 €** en Vinted y Wallapop. Les pone una nota del 1 al 10:

- **Precio frente al mercado:** cada 12 horas mira cuánto se pide en Wallapop por cada modelo y capacidad, y calcula tu beneficio con un precio de venta realista. Si un anuncio cuesta menos del 55 % de lo normal, lo descarta por sospechoso (estafa, robado, imitación o pieza).
- **Dónde está:** suma puntos si está en **Zaragoza** (menos de 30 km) o si es de Wallapop **con envío activado**. Resta mucho si es de Wallapop, está lejos y no acepta envíos.
- **Regateo:** suma si pone "negociable" o "acepto ofertas" (y en Vinted, porque siempre se pueden hacer ofertas). Resta si pone "precio fijo".
- **Batería y estado:** lee la batería del texto, suma por "factura" o "garantía" y resta por "arañazos", "pantalla cambiada"...
- **Fotos, con la IA gratuita de Gemini:** solo en los que sacan buena nota. Busca desperfectos, capturas de la batería y señales de estafa.
- **Filtros:** descarta piezas sueltas, imitaciones Android, anuncios rotos y anuncios reservados.

Te avisa por Telegram de los que tienen nota de 6 o más, y a partir de las 21:00 te manda el top 10 del día.

Necesitas unos 20 minutos, una sola vez.

---

## Antes de empezar, ten a mano

- El **token** de tu bot de Telegram (de @BotFather).
- Tu **Id** de Telegram (de @userinfobot).
- Tu **clave de Gemini** (de aistudio.google.com). Que sea una nueva, no la que pegaste en el chat.

**No escribas estas claves en ningún archivo.** El repositorio será público. Las claves van en "Secrets" (paso 4), donde nadie puede verlas.

## Paso 1. Crear la cuenta de GitHub

Entra en **github.com** y pulsa **Sign up**. Es gratis y no pide tarjeta.

## Paso 2. Crear el repositorio

1. Arriba a la derecha, pulsa **+** y luego **New repository**.
2. En Repository name, escribe `bot-chollos`.
3. Marca **Public**. Tiene que ser público para que sea gratis sin límite.
4. Pulsa **Create repository**.

## Paso 3. Subir los archivos

1. En la página del repositorio vacío, pulsa el enlace **uploading an existing file**.
2. Descomprime `bot-chollos.zip` en tu ordenador. Arrastra a la web **bot.py**, **requirements.txt**, **LEEME.md** y **.gitignore**. **No subas claves.env.**
3. Abajo, pulsa **Commit changes**.
4. Ahora crea el archivo que lo pone en marcha cada 5 minutos:
   - Pulsa **Add file** y luego **Create new file**.
   - En el nombre, escribe exactamente: `.github/workflows/bot.yml`. Al escribir las barras `/`, GitHub crea las carpetas solo.
   - En tu ordenador, abre con el Bloc de notas el archivo `bot.yml`, que está en la carpeta `.github/workflows` del zip. Copia todo su contenido y pégalo en la web.
   - Pulsa **Commit changes**.

## Paso 4. Guardar tus claves en secreto

1. En el repositorio, ve a **Settings** (arriba).
2. En el menú de la izquierda: **Secrets and variables** y luego **Actions**.
3. Pulsa **New repository secret** y crea estos tres, uno a uno:

| Name (escríbelo exactamente así) | Secret |
| --- | --- |
| `TELEGRAM_TOKEN` | el token de @BotFather |
| `TELEGRAM_CHAT_ID` | tu Id de @userinfobot |
| `GEMINI_API_KEY` | tu clave de Gemini |

## Paso 5. Dejar que el bot guarde su memoria

1. Sigue en **Settings**. En la izquierda: **Actions** y luego **General**.
2. Baja hasta **Workflow permissions** y marca **Read and write permissions**.
3. Pulsa **Save**.

## Paso 6. Encenderlo

1. Arriba, entra en la pestaña **Actions**. Si te pregunta, pulsa el botón verde para activar los workflows.
2. A la izquierda, pulsa **Bot de chollos** y luego **Run workflow** (y otra vez **Run workflow**).
3. En 1–2 minutos te llegará a Telegram **"🤖 Bot de chollos en marcha en GitHub"**.

Desde ese momento funciona solo, cada 5 minutos aproximadamente. La primera ejecución solo memoriza los anuncios que ya existen; los avisos empiezan con los anuncios nuevos.

---

## Cambiar ajustes

En GitHub, abre **bot.py**, pulsa el **lápiz** (Edit), cambia lo que quieras y pulsa **Commit changes**. Se aplica en la siguiente ronda. Lo que se suele cambiar:

- `PRECIO_MIN` y `PRECIO_MAX`: el rango de precio anunciado (120–450 €).
- `GENERACIONES`: qué iPhone buscar (`["14", "15", "16", "17"]`).
- `MODELOS_EXCLUIDOS`: modelos que no quieres, por ejemplo `["14 plus"]`.
- `CIUDAD`, `LATITUD`, `LONGITUD` y `RADIO_LOCAL_KM`: tu ciudad y cuántos km cuentan como "cerca".
- `PUNTOS_...`: cuánto suma o resta cada cosa (envío, ciudad, negociable...).
- `NOTA_MINIMA_AVISO`: la nota mínima para avisarte (6 por defecto). Súbela a 7 si te llegan demasiados avisos.

## Si algo falla

- **No llega nada:** en **Actions**, pulsa la última ejecución y mira el paso "Buscar iPhones". Ahí verás los mensajes del bot.
- **Errores de Telegram:** revisa que los nombres de los secretos estén escritos exactamente igual que en la tabla.
- **"Permission denied" al guardar la memoria:** repasa el paso 5.
- **Las ejecuciones automáticas tardan en empezar:** en repositorios nuevos, GitHub a veces tarda horas en lanzar las primeras. Mientras tanto, puedes lanzarlo a mano con Run workflow.
- **Gemini da error 404:** Google ha cambiado el nombre del modelo. Crea un secreto `GEMINI_MODELO` con otro nombre, por ejemplo `gemini-flash-lite-latest`.

## Avisos importantes

- **GitHub puede retrasar las ejecuciones** cuando va cargado. Un chollo muy bueno puede venderse antes de que te llegue el aviso.
- **GitHub desactiva las ejecuciones programadas de los repositorios sin actividad durante 60 días.** El bot guarda su memoria en el repositorio y eso cuenta como actividad. Aun así, si un día se para, actívalo de nuevo en Actions.
- **GitHub no está pensado para este uso.** El bot hace una ronda corta y se apaga, en lugar de estar siempre encendido, para usar pocos recursos. Aun así, GitHub podría limitar el repositorio si lo considera un mal uso.
- **Vinted y Wallapop no permiten en sus condiciones la consulta automática de anuncios.** El bot va despacio, pero pueden bloquearlo temporalmente.
- **La nota es una ayuda, no una garantía.** Antes de pagar, comprueba siempre iCloud, IMEI, batería y piezas originales, y paga solo dentro de la app.

## Otras formas de usarlo

- **En tu ordenador:** pon tus claves en `claves.env`, ejecuta `pip install -r requirements.txt` y luego `python bot.py`. Revisa cada 4 minutos mientras el ordenador esté encendido.
- **En un servidor Linux:** `bash instalar_servidor.sh` lo deja funcionando siempre.
