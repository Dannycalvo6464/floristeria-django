# Despliegue de Flores Cali en Render con Supabase

Render ejecuta el backend Django; Supabase aloja PostgreSQL. Este proyecto usa `DATABASE_URL` cuando existe y `db.sqlite3` en desarrollo local cuando está ausente. `.env` es solo local y está excluido de Git.

## Configuración de Render

Actualiza el servicio web existente conectado al repositorio actual; no hace falta crear otro servicio ni otra base. Configura en **Render → servicio → Environment**:

| Variable | Valor |
| --- | --- |
| `DATABASE_URL` | URI PostgreSQL de Supabase, con `sslmode=require`. No la guardes en Git. |
| `DJANGO_SECRET_KEY` | Secreto aleatorio largo y exclusivo de producción. |
| `DJANGO_DEBUG` | `false` |
| `DJANGO_ALLOWED_HOSTS` | `floristeria-django.onrender.com` (dominio actual del proyecto; añade dominios personalizados si los usas). |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | `https://floristeria-django.onrender.com` (y cada origen HTTPS personalizado que uses). |

La configuración de seguridad activa cookies Secure/HttpOnly, redirección HTTPS, proxy HTTPS y HSTS cuando `DJANGO_DEBUG=false`. No pongas `https://` en `DJANGO_ALLOWED_HOSTS`; sí se necesita en `DJANGO_CSRF_TRUSTED_ORIGINS`.

La recuperación envía un código de seis dígitos a las cuentas activas. El código se guarda como hash en la sesión, vence en 10 minutos y se invalida tras cinco intentos fallidos. Las cuentas de esta aplicación viven en la tabla Django `usuarios`; no son usuarios de Supabase Auth. Por eso, el correo de recuperación de Supabase Auth no puede restablecer estas contraseñas. El SMTP de prueba de Supabase Auth solo envía a direcciones autorizadas del equipo y tiene límites bajos; una Edge Function también necesita un proveedor de correo externo. Consulta [SMTP de Supabase Auth](https://supabase.com/docs/guides/auth/auth-smtp) y [Edge Functions](https://supabase.com/docs/guides/functions).

La integración directa con la API de Resend ya está implementada y no requiere SMTP. Configura `EMAIL_PROVIDER=resend`, `RESEND_API_KEY` y `DEFAULT_FROM_EMAIL` en Render; para desarrollo local, usa `.env`. Verifica el dominio del remitente con el proveedor para enviar a otros destinatarios. No pegues la API key en el chat ni la guardes en Git. También se puede elegir un proveedor SMTP:

| Variable | Uso |
| --- | --- |
| `EMAIL_PROVIDER` | `resend` para API HTTPS o `smtp` para un servidor SMTP (predeterminado: `smtp`). |
| `RESEND_API_KEY` | Clave privada de API de Resend, necesaria cuando `EMAIL_PROVIDER=resend`. |
| `DEFAULT_FROM_EMAIL` | Remitente permitido/verificado por el proveedor. En Resend, verifica el dominio del remitente antes del envío real. |
| `EMAIL_TIMEOUT` | Tiempo máximo en segundos para conectar/enviar (predeterminado: `10`). |
| `EMAIL_HOST`, `EMAIL_PORT` | Servidor SMTP y puerto de tu proveedor. |
| `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` | Credenciales SMTP como variables protegidas de Render. |
| `EMAIL_USE_TLS` | `true` con STARTTLS (habitualmente puerto 587). |
| `EMAIL_USE_SSL` | `true` solo si el proveedor requiere TLS implícito; no combinar con `EMAIL_USE_TLS`. |

En Render agrega `RESEND_API_KEY` como variable privada y define el remitente aprobado por Resend. Los remitentes de prueba pueden tener restricciones de destinatario hasta verificar un dominio. La aplicación maneja fallos del proveedor sin devolver un error 500. El código no se muestra en pantalla ni se escribe en consola.

## Comandos del servicio

- **Build Command:** `pip install -r requirements.txt && python manage.py collectstatic --no-input`
- **Start Command (plan Free):** `python manage.py migrate --noinput && gunicorn Floristeria.wsgi:application`

WhiteNoise sirve los archivos recopilados, incluidos los estáticos del admin de Django y las fotografías locales del catálogo.

## Base de datos y migraciones

Las migraciones de usuarios incluyen `0001_initial` hasta la más reciente del Sprint 5. La cuarta crea `flores`; la quinta y la séptima agregan productos de demostración; la octava registra sus imágenes y atribuciones; la novena oculta esas variedades de demostración del catálogo público; la décima registra los diez arreglos actuales en el inventario con cinco unidades iniciales cada uno, sin reemplazar los demás productos. Las migraciones posteriores registran el flujo de pago manual, los estados de entrega y el control del descuento de inventario. Las fotos de esos arreglos se sirven desde archivos estáticos locales. Las solicitudes conservan una copia del nombre, categoría y precio para mantener el historial aunque un producto se archive.

Antes de aplicar la migración en producción, confirma que `DATABASE_URL` corresponde al proyecto Supabase `Flores-cali-bd` y crea un respaldo. No ejecutes migraciones en el build.

En planes pagos, configura en Render **Pre-Deploy Command** `python manage.py migrate --noinput`. En el plan Free, donde Pre-Deploy Command no está disponible, configura este **Start Command** para aplicar las migraciones antes de iniciar Gunicorn:

```text
python manage.py migrate --noinput && gunicorn Floristeria.wsgi:application
```

Render registra el resultado de las migraciones en los logs de inicio. Tras el despliegue confirma que aparezca `Applying usuarios.0010_seed_flores_cali_inventory... OK` junto con las migraciones pendientes anteriores. `migrate` se ejecuta en cada inicio, pero Django solo aplica las migraciones pendientes.

## Crear un administrador de la aplicación

Ejecuta el comando desde Render Shell o desde una terminal local configurada para conectar con Supabase:

```sh
python manage.py shell -c "from django.db import connection; connection.ensure_connection(); print(connection.vendor)"
python manage.py create_admin
```

La primera línea debe imprimir `postgresql` y confirmar la conexión. Si Render Free no ofrece Shell, copia la URI de PostgreSQL de Supabase a `DATABASE_URL` en tu `.env` local (no en `.env.example`) y ejecuta ambas líneas desde la carpeta del proyecto. No compartas ni subas esa URI a Git. El comando de creación se cancela si detecta SQLite. Solicita el nombre, el correo y la contraseña de forma interactiva; guarda la contraseña hasheada. Si el correo ya pertenece a una cuenta, pregunta antes de promoverla y activarla como administrador. Esta es la cuenta propia de la aplicación (`usuarios.Usuario`); `createsuperuser` de Django no crea este tipo de cuenta.

## Inventario del sprint

Desde **Administración → Inventario de flores**, un administrador puede buscar por nombre o categoría, agregar flores con precio/cantidad/descripción e imagen opcional, editar esos datos y archivar o restaurar productos. Las existencias de varias flores se pueden modificar y guardar juntas desde la página actual del inventario; si un valor no es válido, no se guarda ningún cambio del lote. Archivar es reversible y quita el producto del catálogo público sin borrar los detalles históricos de pedidos. El catálogo, detalle y carrito muestran las existencias registradas y bloquean la solicitud de cantidades superiores al stock disponible.

La opción de checkout requiere una cuenta activa. Al enviarla, la dirección y el consentimiento quedan asociados a esa cuenta; se puede consultar el historial desde **Mis pedidos**. El flujo crea una solicitud pendiente, no procesa pagos ni garantiza inventario. No ejecutes `flush`, no borres tablas y no reemplaces `db.sqlite3`.

## Entregas, cobertura y Google Maps (Sprint 5)

El checkout solo acepta entregas en Cali, Yumbo, Jamundí y Palmira. El pedido pasa por **Pendiente → En gestión → Despachado → Entregado**; solo se puede despachar después de confirmar el pago manualmente. Al confirmarlo, el sistema descuenta de forma transaccional las cantidades del inventario. Si se cancela antes del despacho, las existencias descontadas se reponen; el reembolso de un pago no se procesa en el sitio y debe gestionarse por separado. No se puede confirmar un pago cuando falta stock o un producto no tiene una fila administrable en el inventario.

El seguimiento de ruta es estimado, no usa GPS en vivo. El mapa aparece desde que el pedido se marca como despachado y requiere la dirección real del punto de salida; no se asigna una dirección predeterminada. Añade estas variables a `.env` para probar localmente o al servicio web de Render para habilitarlo allí:

| Variable | Configuración |
| --- | --- |
| `GOOGLE_MAPS_ORIGIN` | Punto de salida de los despachos confirmado por el negocio. Si no hay un punto físico y se usa solo un municipio (por ejemplo, `Cali, Valle del Cauca, Colombia`), la ruta será aproximada desde el área que Google asigne a ese municipio; no representa la ruta exacta desde un lugar real de despacho. |
| `GOOGLE_MAPS_BROWSER_API_KEY` | Clave para Maps JavaScript API; es visible en el navegador y debe restringirse por dominio/referrer. |
| `GOOGLE_MAPS_ROUTES_API_KEY` | Clave usada solo por el servidor para Routes API; restringe las API permitidas y, si la infraestructura lo permite, el origen de las solicitudes. |

No publiques claves en Git ni las compartas por chat. La Demo Key permite prototipar con Maps JavaScript API y Routes API sin registrar facturación, con hasta 100 solicitudes diarias por API; Google indica que no está destinada a producción. Para el prototipo puedes usar la misma Demo Key en las dos variables, pero en producción configura claves propias con restricciones diferentes para navegador y servidor. Routes API en un proyecto de producción exige habilitar facturación; su SKU Essentials cuenta actualmente con una cuota mensual gratuita, y las solicitudes fuera de esa cuota pueden generar cargos. Supervisa las cuotas y alertas de facturación en Google Cloud. El checkout informa que se comparten con Google Maps la dirección, comuna, ciudad y código postal para generar la ruta; los detalles adicionales del domicilio no se transmiten. Si faltan las claves o el origen, el sitio muestra un error explícito en el seguimiento.

Flores Cali trabaja únicamente por encargo y no cuenta con un local abierto al público. No uses una dirección inventada como origen de rutas. Si el negocio autoriza usar únicamente un municipio como origen aproximado, indícalo expresamente en `GOOGLE_MAPS_ORIGIN` (por ejemplo, `Cali, Valle del Cauca, Colombia`) y comunica que el trayecto es una estimación desde el área geográfica que Google asigne al municipio, no desde un punto real de despacho.

Fuentes oficiales: [configurar Maps Demo Key](https://developers.google.com/maps/billing-and-pricing/demo-key-setup), [uso y facturación de Routes API](https://developers.google.com/maps/documentation/routes/usage-and-billing) y [precios de Google Maps Platform](https://mapsplatform.google.com/pricing/).

## Documentos electrónicos DIAN

El checkout crea una solicitud de pedido y un total de referencia; no procesa pagos ni confirma una venta. Un administrador puede marcar el pago como recibido únicamente después de verificarlo fuera del sitio; la acción queda auditada con fecha y usuario y no se puede repetir para alterar la auditoría. La aplicación bloquea el registro de una factura si el pago no está confirmado. El sitio no genera, firma, transmite ni valida documentos tributarios.

Para emitir sin pagar una suscripción a un proveedor, el vendedor puede habilitar y usar el software gratuito oficial de la DIAN. El administrador abre el portal desde el detalle del pedido, emite allí la factura y verifica la validación DIAN; después registra en el sitio el tipo, número, fecha y CUFE/CUDE. El cliente ve esa referencia y un enlace al servicio oficial de consulta. La factura y su entrega al comprador ocurren en el sistema DIAN, no en este sitio. La información oficial de la DIAN indica que el servicio gratuito requiere RUT, registro/habilitación, pruebas, certificado de firma digital y numeración autorizada; también informa que ofrece gratuitamente su software y certificado para sus usuarios. La web no puede verificar la habilitación ni acceder a la cuenta DIAN del negocio.

El artículo 615 del Estatuto Tributario establece la obligación general de expedir factura para operaciones de venta de bienes o servicios, con las excepciones previstas por la ley; el artículo 616-1 y su reglamentación regulan el sistema de facturación. La factura electrónica debe cumplir el anexo técnico aplicable y pasar la validación DIAN previa (salvo contingencias regladas) para tener efectos fiscales. La condición concreta del vendedor, el momento de causación/expedición, los datos del comprador, impuestos y obligaciones de conservación deben confirmarse con el contador y con la DIAN. Este proyecto no los determina.

El flujo implementado es deliberadamente manual: la confirmación de pago no inicia sesión en DIAN ni emite una factura automáticamente. Antes de operar, el negocio debe confirmar la habilitación del software gratuito, la numeración y el momento de expedición con su contador. La aplicación actual no captura identificación tributaria del comprador; los datos requeridos deben confirmarse con el contador antes de recopilar información personal. No guardes identificaciones tributarias ni certificados en el repositorio o en el chat.

Fuentes oficiales consultadas: [Estatuto Tributario (Decreto 624 de 1989), arts. 615 y 616-1](https://www.funcionpublica.gov.co/eva/gestornormativo/norma.php?i=6533), [¿Debes facturar electrónicamente?](https://micrositios.dian.gov.co/sistema-de-facturacion-electronica/debes-facturar-electronicamente/), [validación previa DIAN](https://micrositios.dian.gov.co/sistema-de-facturacion-electronica/validacion-previa/), [facturación gratuita DIAN](https://micrositios.dian.gov.co/sistema-de-facturacion-electronica/facturacion-gratuita-dian/) y [normatividad DIAN](https://micrositios.dian.gov.co/sistema-de-facturacion-electronica/normatividad/). La Resolución 000165 de 2023 y sus modificaciones vigentes deben revisarse antes de habilitar una integración de producción.

Desde **Mi espacio → Mi perfil**, cada cliente consulta su nombre, correo y dirección. El botón **Editar mis datos** abre el formulario para cambiar nombre o dirección, y actualizar su contraseña tras confirmar la contraseña actual. La dirección guardada se propone como valor inicial en el checkout; los datos de cada pedido siguen guardándose como una copia propia de la solicitud.

## Contraseñas existentes

Las cuentas antiguas guardan su contraseña en texto plano. El nuevo registro almacena hashes PBKDF2 de Django. El login comprueba ambos formatos: al primer inicio de sesión válido de una cuenta antigua, convierte su contraseña a hash sin cambiar la clave que escribe la persona. Las cuentas existentes siguen pudiendo iniciar sesión durante el despliegue progresivo.

Para convertir todas las contraseñas antiguas de una vez, después de desplegar este código y **tras hacer un respaldo** de la base Supabase, abre Render Shell, verifica el servicio y ejecuta:

```sh
python manage.py hash_legacy_passwords
```

El comando solo actualiza el campo de contraseña de filas todavía no hasheadas, no imprime credenciales y se puede volver a ejecutar. No lo ejecutes contra SQLite por accidente ni antes de verificar `DATABASE_URL`. No requiere migración de esquema; el hash predeterminado cabe en el campo actual.

El secreto de conexión PostgreSQL fue compartido durante el trabajo en el chat. Rótalo en Supabase antes de producción y actualiza `DATABASE_URL` en Render y en tu `.env` local. Nunca publiques `.env`, claves de SMTP o secretos de Django en GitHub.

## Pruebas locales

Instala dependencias y usa SQLite o una base de pruebas separada:

```powershell
pip install -r requirements.txt
python manage.py check
python manage.py test --settings=Floristeria.test_settings
python manage.py check --deploy
```

La configuración de pruebas fuerza una base SQLite en memoria, aunque el `.env` local tenga `DATABASE_URL`, para evitar que el test runner cree una base de pruebas remota. `check --deploy` necesita que `DJANGO_DEBUG=false`, `DJANGO_SECRET_KEY` y los hosts/orígenes de producción estén configurados; ejecutarlo no despliega nada. Para comprobar estáticos localmente: `python manage.py collectstatic --no-input`.
