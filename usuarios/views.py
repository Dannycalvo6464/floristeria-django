import logging
import json
import secrets
import smtplib
import time
import unicodedata
from functools import wraps
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from django.contrib.auth.hashers import check_password, identify_hasher, make_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.forms import BaseFormSet, formset_factory
from django.core import signing
from django.core.mail import EmailMultiAlternatives
from django.http import Http404, HttpResponse, HttpResponseForbidden, JsonResponse, JsonResponse
from django.shortcuts import get_object_or_404, render, redirect
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.html import format_html
from django.db.models import Q, Sum
from django.db import transaction
from django.conf import settings
from django.contrib import messages
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme

from .catalog import (
    PRODUCTOS_FLORES_CALI,
    PRODUCTOS,
    PRODUCTOS_POR_SLUG,
    RECOMENDACIONES,
    formato_cop,
    producto_para_vista,
)
from .context_processors import get_cart_quantity
from .forms import (
    CantidadFlorForm,
    ConfirmacionPagoForm,
    DireccionEntregaForm,
    DireccionPedidoForm,
    DocumentoDIANForm,
    EstadoSolicitudPedidoForm,
    FlorInventarioForm,
    InventarioStockForm,
    PerfilUsuarioForm,
)
from .maps import (
    MapsDirectionsError,
    build_maps_directions_url,
    format_maps_delivery_destination,
    validate_google_maps_directions_url,
)
from .models import (
    TRANSICIONES_ESTADO_SOLICITUD,
    DetalleSolicitudPedido,
    DocumentoDIAN,
    Flor,
    SolicitudPedido,
    Usuario,
)


logger = logging.getLogger(__name__)
PASSWORD_RESET_SALT = "usuarios.password-reset"
PASSWORD_RESET_MAX_AGE = 10 * 60
RECOVERY_CODE_TTL = 10 * 60
RECOVERY_CODE_MAX_ATTEMPTS = 5


def _create_password_reset_token(usuario):
    return signing.dumps(
        {
            "usuario_id": usuario.pk,
            "correo": usuario.correo,
            "password_state": salted_hmac(PASSWORD_RESET_SALT, usuario.contrasena).hexdigest(),
        },
        salt=PASSWORD_RESET_SALT,
        compress=True,
    )


def _get_password_reset_user(token):
    try:
        payload = signing.loads(
            token,
            salt=PASSWORD_RESET_SALT,
            max_age=PASSWORD_RESET_MAX_AGE,
        )
    except (signing.BadSignature, TypeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None

    usuario_id = payload.get("usuario_id")
    correo = payload.get("correo")
    password_state = payload.get("password_state")
    if (
        type(usuario_id) is not int
        or not isinstance(correo, str)
        or not isinstance(password_state, str)
    ):
        return None

    usuario = Usuario.objects.filter(
        pk=usuario_id,
        correo=correo,
        activo=True,
    ).first()
    if not usuario or not constant_time_compare(
        password_state,
        salted_hmac(PASSWORD_RESET_SALT, usuario.contrasena).hexdigest(),
    ):
        return None
    return usuario


def _recovery_email_content(code):
    subject = "Código para recuperar tu cuenta de Flores Cali"
    body = (
        f"Tu código de recuperación es {code}. Vence en 10 minutos.\n\n"
        "Si no solicitaste el cambio, ignora este correo."
    )
    html_body = format_html(
        "<p>Tu código de recuperación es <strong>{}</strong>. "
        "Vence en 10 minutos.</p>"
        "<p>Si no solicitaste el cambio, ignora este correo.</p>",
        code,
    )
    return subject, body, str(html_body)


def _send_recovery_email(recipient, code):
    subject, body, html_body = _recovery_email_content(code)

    if settings.EMAIL_PROVIDER == "resend":
        if not settings.RESEND_API_KEY:
            logger.error("Falta RESEND_API_KEY para enviar correo de recuperación.")
            return False

        payload = json.dumps({
            "from": settings.DEFAULT_FROM_EMAIL,
            "to": [recipient],
            "subject": subject,
            "text": body,
            "html": html_body,
        }).encode("utf-8")
        request = Request(
            "https://api.resend.com/emails",
            data=payload,
            headers={
                "Authorization": f"Bearer {settings.RESEND_API_KEY}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=settings.EMAIL_TIMEOUT) as response:
                if 200 <= response.status < 300:
                    return True
                logger.error("Resend API respondió con HTTP %s.", response.status)
        except HTTPError as error:
            logger.error("Resend API respondió con HTTP %s.", error.code)
        except (OSError, TimeoutError, URLError):
            logger.exception("No se pudo conectar con Resend para enviar recuperación.")
        return False

    email = EmailMultiAlternatives(subject, body, settings.DEFAULT_FROM_EMAIL, [recipient])
    email.attach_alternative(html_body, "text/html")
    return bool(email.send(fail_silently=False))


def _verify_and_upgrade_password(usuario, raw_password):
    """Verify a Django hash or upgrade a legacy plaintext password on success."""
    stored_password = usuario.contrasena
    try:
        hasher = identify_hasher(stored_password)
    except ValueError:
        if not constant_time_compare(raw_password, stored_password):
            return False
        usuario.contrasena = make_password(raw_password)
        usuario.save(update_fields=['contrasena'])
        return True

    if not check_password(raw_password, stored_password):
        return False
    if hasher.must_update(stored_password):
        usuario.contrasena = make_password(raw_password)
        usuario.save(update_fields=['contrasena'])
    return True


def _password_error(raw_password):
    try:
        validate_password(raw_password)
    except ValidationError as error:
        return ' '.join(error.messages)
    return ''


def _session_required(admin_only=False):
    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            usuario = Usuario.objects.filter(
                id=request.session.get('usuario_id'),
                activo=True,
            ).first()
            if not usuario:
                return redirect('login')
            if admin_only and usuario.tipo not in {'Admin', 'Administrador'}:
                return HttpResponseForbidden('No tienes permiso para realizar esta acción.')
            request.current_usuario = usuario
            response = view(request, *args, **kwargs)
            return never_cache(lambda _request: response)(request)
        return wrapped
    return decorator


def _imagen_para_flor(flor):
    producto = PRODUCTOS_POR_SLUG.get(flor.slug)
    return flor.imagen_url or (producto["imagen"] if producto else "")


def _flor_para_catalogo(flor):
    return {
        "slug": flor.slug,
        "nombre": flor.nombre,
        "categoria": flor.categoria,
        "precio": flor.precio,
        "descripcion": flor.descripcion,
        "imagen": _imagen_para_flor(flor) or (
            "https://images.unsplash.com/photo-1490750967868-88aa4486c946"
            "?auto=format&fit=crop&w=900&q=80"
        ),
        "imagen_credito": flor.imagen_credito,
        "imagen_fuente": flor.imagen_fuente,
        "alt": f"{flor.nombre}, {flor.categoria.lower()}",
        "stock": flor.cantidad,
        "inventario_gestionado": True,
    }


def _productos_inventario():
    return [
        _flor_para_catalogo(flor)
        for flor in Flor.objects.filter(activo=True)
    ]


def _todos_los_productos():
    slugs_gestionados = set(Flor.objects.values_list("slug", flat=True))
    productos_fijos = [
        {**producto, "stock": None, "inventario_gestionado": False}
        for producto in PRODUCTOS
        if producto["slug"] not in slugs_gestionados
    ]
    return productos_fijos + _productos_inventario()


def _obtener_producto(slug):
    flor = Flor.objects.filter(slug=slug).first()
    if flor:
        return _flor_para_catalogo(flor) if flor.activo else None
    producto = PRODUCTOS_POR_SLUG.get(slug)
    if producto:
        return {**producto, "stock": None, "inventario_gestionado": False}
    return None


def inicio(request):
    productos_destacados = []
    for producto_fijo in PRODUCTOS_FLORES_CALI:
        producto = _obtener_producto(producto_fijo["slug"])
        if producto is None:
            continue
        productos_destacados.append(producto_para_vista(producto))
        if len(productos_destacados) == 3:
            break

    categorias_destacadas = sorted({
        producto["categoria"] for producto in _todos_los_productos()
    })
    return render(
        request,
        "usuarios/inicio.html",
        {
            "productos_destacados": productos_destacados,
            "categorias_destacadas": categorias_destacadas,
        },
    )


def login_usuario(request):
    usuario_sesion = Usuario.objects.filter(
        id=request.session.get("usuario_id"),
        activo=True,
    ).first()
    if usuario_sesion:
        siguiente = (
            request.POST.get("next", "")
            if request.method == "POST"
            else request.GET.get("next", "")
        )
        if siguiente and url_has_allowed_host_and_scheme(
            siguiente,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
        ):
            return redirect(siguiente)
        if usuario_sesion.tipo in {"Admin", "Administrador"}:
            return redirect("panel_admin")
        return redirect("panel_usuario")

    mensaje = ""
    siguiente = (
        request.POST.get("next", "")
        if request.method == "POST"
        else request.GET.get("next", "")
    )

    if request.method == "POST":
        correo = request.POST.get("correo", "").strip()
        contrasena = request.POST.get("contrasena", "")

        usuario = Usuario.objects.filter(
            Q(correo=correo) |
            Q(nombre__iexact=correo)
        ).first()

        if not usuario or not _verify_and_upgrade_password(usuario, contrasena):
            mensaje = "Credenciales incorrectas"
        elif not usuario.activo:
            mensaje = "Esta cuenta está inactiva. Contacta a un administrador para reactivarla."
        else:
            request.session.cycle_key()
            request.session["usuario_id"] = usuario.id
            request.session["usuario_nombre"] = usuario.nombre
            request.session["usuario_tipo"] = usuario.tipo

            if siguiente and url_has_allowed_host_and_scheme(
                siguiente,
                allowed_hosts={request.get_host()},
                require_https=request.is_secure(),
            ):
                return redirect(siguiente)
            if usuario.tipo in {"Admin", "Administrador"}:
                return redirect("panel_admin")

            return redirect("panel_usuario")

    return render(
        request,
        "usuarios/login.html",
        {"mensaje": mensaje, "next": siguiente}
    )


def crear_usuario(request):

    mensaje = ""

    if request.method == "POST":

        nombre = request.POST.get("nombre", "").strip()
        correo = request.POST.get("correo", "").strip()
        contrasena = request.POST.get("contrasena", "")

        if not nombre or not correo or not contrasena:
            mensaje = "Completa todos los campos."
        elif Usuario.objects.filter(correo__iexact=correo).exists():

            mensaje = "Este correo ya está registrado"

        else:
            mensaje = _password_error(contrasena)
            if not mensaje:
                Usuario.objects.create(
                    nombre=nombre,
                    tipo="Usuario",
                    correo=correo,
                    contrasena=make_password(contrasena),
                )
                return redirect('login')

    return render(
        request,
        "usuarios/crear_usuario.html",
        {"mensaje": mensaje}
    )


@never_cache
def recuperar_contrasena(request):
    mensaje = ""
    correo = request.session.get("recuperar_email", "")
    en_espera = bool(
        request.session.get("recuperar_codigo_hash") and correo
    )

    if request.method == "POST":
        if "codigo" in request.POST:
            codigo_ingresado = request.POST.get("codigo", "").strip()
            nueva_contrasena = request.POST.get("nueva_contrasena", "")
            codigo_guardado = request.session.get("recuperar_codigo_hash")
            correo_guardado = request.session.get("recuperar_email")
            vencimiento = request.session.get("recuperar_expira", 0)
            intentos = request.session.get("recuperar_intentos", 0)

            if (
                not codigo_guardado
                or not correo_guardado
                or time.time() > vencimiento
            ):
                for key in (
                    "recuperar_codigo_hash",
                    "recuperar_email",
                    "recuperar_expira",
                    "recuperar_intentos",
                ):
                    request.session.pop(key, None)
                mensaje = "La solicitud de recuperación ha expirado. Solicita un nuevo código."
                en_espera = False
            elif (
                intentos >= RECOVERY_CODE_MAX_ATTEMPTS
                or not check_password(codigo_ingresado, codigo_guardado)
            ):
                intentos += 1
                request.session["recuperar_intentos"] = intentos
                if intentos >= RECOVERY_CODE_MAX_ATTEMPTS:
                    for key in (
                        "recuperar_codigo_hash",
                        "recuperar_email",
                        "recuperar_expira",
                        "recuperar_intentos",
                    ):
                        request.session.pop(key, None)
                    en_espera = False
                    mensaje = "Superaste el número de intentos. Solicita un nuevo código."
                else:
                    mensaje = "El código de confirmación no es correcto."
            elif not nueva_contrasena:
                mensaje = "Debes ingresar una nueva contraseña."
            else:
                mensaje = _password_error(nueva_contrasena)
                usuario = Usuario.objects.filter(
                    correo__iexact=correo_guardado,
                    activo=True,
                ).first()
                if usuario and not mensaje:
                    usuario.contrasena = make_password(nueva_contrasena)
                    usuario.save(update_fields=["contrasena"])
                    for key in (
                        "recuperar_codigo_hash",
                        "recuperar_email",
                        "recuperar_expira",
                        "recuperar_intentos",
                    ):
                        request.session.pop(key, None)
                    return render(
                        request,
                        "usuarios/recuperar_contrasena.html",
                        {
                            "mensaje": "Tu contraseña se ha actualizado correctamente.",
                            "exito": True,
                        },
                    )
                elif not usuario:
                    mensaje = "No se pudo completar la recuperación. Solicita un nuevo código."

            return render(
                request,
                "usuarios/recuperar_contrasena.html",
                {
                    "mensaje": mensaje,
                    "correo": correo_guardado,
                    "en_espera": en_espera,
                },
            )

        correo_solicitado = request.POST.get("correo", "").strip()
        if settings.EMAIL_PROVIDER == "resend":
            email_configured = bool(
                settings.RESEND_API_KEY and settings.DEFAULT_FROM_EMAIL
            )
            config_variables = "RESEND_API_KEY y DEFAULT_FROM_EMAIL"
            alternative_config = ""
        else:
            email_configured = bool(settings.EMAIL_HOST and settings.DEFAULT_FROM_EMAIL)
            config_variables = (
                "EMAIL_HOST, EMAIL_PORT, EMAIL_HOST_USER, EMAIL_HOST_PASSWORD "
                "y DEFAULT_FROM_EMAIL"
            )
            alternative_config = (
                " También puedes usar Resend API con EMAIL_PROVIDER=resend, "
                "RESEND_API_KEY y DEFAULT_FROM_EMAIL, sin configurar SMTP."
            )
        if not email_configured:
            mensaje = (
                "La recuperación por correo aún no está configurada. "
                f"Define {config_variables} en Render o en el archivo .env local."
                f"{alternative_config}"
            )
            return render(
                request,
                "usuarios/recuperar_contrasena.html",
                {
                    "mensaje": mensaje,
                    "correo": correo,
                    "en_espera": en_espera,
                },
            )

        mensaje = (
            "Si existe una cuenta activa con ese correo, recibirás un código "
            "para restablecer la contraseña."
        )
        usuario = Usuario.objects.filter(correo__iexact=correo_solicitado, activo=True).first()
        if correo_solicitado and usuario:
            code = f"{secrets.randbelow(900000) + 100000}"
            try:
                sent = _send_recovery_email(usuario.correo, code)
            except (OSError, smtplib.SMTPException):
                logger.exception("No se pudo enviar el correo de recuperación.")
                sent = False
            if sent:
                request.session["recuperar_codigo_hash"] = make_password(code)
                request.session["recuperar_email"] = usuario.correo
                request.session["recuperar_expira"] = time.time() + RECOVERY_CODE_TTL
                request.session["recuperar_intentos"] = 0
                request.session.set_expiry(RECOVERY_CODE_TTL)
                mensaje = "Revisa el correo de tu cuenta e ingresa el código de confirmación."
                correo = usuario.correo
                en_espera = True
            else:
                logger.error("No se pudo enviar el correo de recuperación.")
                mensaje = (
                    "No se pudo enviar el correo de recuperación. "
                    "Inténtalo más tarde o contacta al administrador."
                )

    return render(
        request,
        "usuarios/recuperar_contrasena.html",
        {
            "mensaje": mensaje,
            "correo": correo,
            "en_espera": en_espera,
        },
    )


@never_cache
def restablecer_contrasena(request, token):
    usuario = _get_password_reset_user(token)
    if not usuario:
        return render(
            request,
            "usuarios/restablecer_contrasena.html",
            {"mensaje": "El enlace venció o ya fue utilizado. Solicita uno nuevo."},
        )

    mensaje = ""
    if request.method == "POST":
        nueva_contrasena = request.POST.get("nueva_contrasena", "")
        confirmar_contrasena = request.POST.get("confirmar_contrasena", "")
        if nueva_contrasena != confirmar_contrasena:
            mensaje = "Las contraseñas no coinciden."
        else:
            mensaje = _password_error(nueva_contrasena)
            if not mensaje:
                usuario.contrasena = make_password(nueva_contrasena)
                usuario.save(update_fields=["contrasena"])
                return render(
                    request,
                    "usuarios/restablecer_contrasena.html",
                    {"exito": True},
                )

    return render(
        request,
        "usuarios/restablecer_contrasena.html",
        {"token": token, "mensaje": mensaje},
    )


@_session_required(admin_only=True)
def buscar_usuario(request):
    usuarios = []
    mensaje = ""

    if request.method == "POST":
        nombre = request.POST.get("nombre", "").strip()
        if nombre:
            usuarios = Usuario.objects.filter(nombre__icontains=nombre)
            if not usuarios:
                mensaje = "No encontramos usuarios con ese nombre."
        else:
            mensaje = "Escribe un nombre para iniciar la búsqueda."

    return render(
        request,
        "usuarios/buscar_usuario.html",
        {"usuarios": usuarios, "mensaje": mensaje}
    )


@_session_required(admin_only=True)
def inactivar_usuario(request):
    usuarios = Usuario.objects.filter(activo=True)

    if request.method == "POST":

        usuario = get_object_or_404(Usuario, id=request.POST.get("id"), activo=True)

        usuario.activo = False
        usuario.save()
        messages.success(request, "Usuario inactivado correctamente.")
        return redirect("inactivar_usuario")

    return render(
        request,
        "usuarios/inactivar_usuario.html",
        {"usuarios": usuarios}
    )


@_session_required(admin_only=True)
def activar_usuario(request):

    usuarios = Usuario.objects.filter(activo=False)

    if request.method == "POST":

        usuario = get_object_or_404(Usuario, id=request.POST.get("id"), activo=False)

        usuario.activo = True
        usuario.save()
        messages.success(request, "Usuario activado correctamente.")
        return redirect("activar_usuario")

    return render(
        request,
        "usuarios/activar_usuario.html",
        {"usuarios": usuarios}
    )


@_session_required(admin_only=True)
def panel_admin(request):
    flores_activas = Flor.objects.filter(activo=True)
    return render(
        request,
        "usuarios/panel_admin.html",
        {
            "usuario": request.current_usuario,
            "inventario_resumen": {
                "productos": flores_activas.count(),
                "unidades": flores_activas.aggregate(total=Sum("cantidad"))["total"] or 0,
                "agotadas": flores_activas.filter(cantidad=0).count(),
            },
        },
    )


@_session_required(admin_only=True)
def inventario(request):
    consulta = request.GET.get("q", "").strip()[:100]
    archivadas = request.GET.get("estado") == "archivadas"
    flores = Flor.objects.filter(activo=not archivadas)
    if consulta:
        flores = flores.filter(
            Q(nombre__icontains=consulta)
            | Q(categoria__icontains=consulta)
            | Q(slug__icontains=consulta)
        )
    paginator = Paginator(flores, 20)
    pagina = paginator.get_page(request.GET.get("page"))
    flores_pagina = list(pagina.object_list)
    expected_ids = [flor.pk for flor in flores_pagina]

    class InventarioStockFormSet(BaseFormSet):
        def __init__(self, *args, expected_ids, **kwargs):
            self.expected_ids = expected_ids
            super().__init__(*args, **kwargs)

        def clean(self):
            super().clean()
            if any(self.errors):
                return
            submitted_ids = [
                form.cleaned_data["flor_id"]
                for form in self.forms
            ]
            if submitted_ids != self.expected_ids:
                raise ValidationError(
                    "La lista de productos cambió. Recarga el inventario antes de guardar."
                )

    stock_formset_class = formset_factory(
        InventarioStockForm,
        formset=InventarioStockFormSet,
        extra=0,
        max_num=20,
        validate_max=True,
    )
    if request.method == "POST" and archivadas:
        messages.error(request, "No se puede actualizar el stock de productos archivados.")
        return redirect(request.get_full_path())

    if request.method == "POST":
        stock_formset = stock_formset_class(
            request.POST,
            prefix="stocks",
            expected_ids=expected_ids,
        )
        if stock_formset.is_valid():
            with transaction.atomic():
                flores_bloqueadas = {
                    flor.pk: flor
                    for flor in Flor.objects.select_for_update().filter(
                        pk__in=expected_ids,
                        activo=True,
                    )
                }
                if set(flores_bloqueadas) != set(expected_ids):
                    messages.error(
                        request,
                        "El inventario cambió mientras editabas. Recarga la página antes de guardar.",
                    )
                    return redirect(request.get_full_path())

                flores_actualizadas = []
                for form in stock_formset:
                    flor = flores_bloqueadas[form.cleaned_data["flor_id"]]
                    nueva_cantidad = form.cleaned_data["cantidad"]
                    if flor.cantidad != nueva_cantidad:
                        flor.cantidad = nueva_cantidad
                        flor.save(update_fields=("cantidad", "actualizado_en"))
                        flores_actualizadas.append(flor)

            if flores_actualizadas:
                messages.success(
                    request,
                    f"Se actualizaron las existencias de {len(flores_actualizadas)} flores.",
                )
            else:
                messages.info(request, "No había cambios de existencias por guardar.")
            return redirect(request.get_full_path())
    else:
        stock_formset = stock_formset_class(
            prefix="stocks",
            expected_ids=expected_ids,
            initial=[
                {"flor_id": flor.pk, "cantidad": flor.cantidad}
                for flor in flores_pagina
            ],
        )

    filas_inventario = []
    for flor, stock_form in zip(flores_pagina, stock_formset.forms):
        flor.precio_formateado = formato_cop(flor.precio)
        flor.imagen_mostrada = _imagen_para_flor(flor)
        stock_form.fields["cantidad"].widget.attrs.update({
            "form": "bulk-stock-form",
            "aria-label": f"Unidades disponibles para {flor.nombre}",
        })
        filas_inventario.append({"flor": flor, "stock_form": stock_form})

    return render(
        request,
        "usuarios/inventario.html",
        {
            "pagina": pagina,
            "flores": flores_pagina,
            "filas_inventario": filas_inventario,
            "stock_formset": stock_formset,
            "consulta": consulta,
            "archivadas": archivadas,
            "resultados": paginator.count,
        },
    )


@_session_required(admin_only=True)
def crear_flor(request):
    form = FlorInventarioForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        flor = form.save()
        messages.success(request, f"{flor.nombre} se agregó al inventario.")
        return redirect("inventario")
    return render(
        request,
        "usuarios/formulario_flor.html",
        {"form": form, "titulo": "Agregar flor", "accion": "Agregar al inventario"},
    )


@_session_required(admin_only=True)
def editar_flor(request, flor_id):
    flor = get_object_or_404(Flor, pk=flor_id, activo=True)
    form = FlorInventarioForm(request.POST or None, instance=flor)
    if request.method == "POST" and form.is_valid():
        flor = form.save()
        messages.success(request, f"Se actualizaron los datos de {flor.nombre}.")
        return redirect("inventario")
    return render(
        request,
        "usuarios/formulario_flor.html",
        {"form": form, "titulo": "Editar datos", "accion": "Guardar cambios", "flor": flor},
    )


@_session_required(admin_only=True)
@require_POST
def actualizar_cantidad_flor(request, flor_id):
    flor = get_object_or_404(Flor, pk=flor_id, activo=True)
    form = CantidadFlorForm(request.POST)
    if form.is_valid():
        flor.cantidad = form.cleaned_data["cantidad"]
        flor.save(update_fields=("cantidad", "actualizado_en"))
        messages.success(
            request,
            f"Existencias de {flor.nombre} actualizadas a {flor.cantidad}.",
        )
    else:
        messages.error(
            request,
            "Ingresa una cantidad entera entre 0 y 2.147.483.647.",
        )
    return redirect("inventario")


@_session_required(admin_only=True)
@require_POST
def eliminar_flor(request, flor_id):
    flor = get_object_or_404(Flor, pk=flor_id, activo=True)
    flor.activo = False
    flor.save(update_fields=("activo", "actualizado_en"))
    messages.success(request, f"{flor.nombre} se quitó del inventario activo.")
    return redirect("inventario")


@_session_required(admin_only=True)
@require_POST
def restaurar_flor(request, flor_id):
    flor = get_object_or_404(Flor, pk=flor_id, activo=False)
    if Flor.objects.filter(nombre__iexact=flor.nombre, activo=True).exists():
        messages.error(
            request,
            "Ya hay una flor activa con ese nombre. Renombra primero la versión activa.",
        )
        return redirect(f"{reverse('inventario')}?estado=archivadas")
    flor.activo = True
    flor.save(update_fields=("activo", "actualizado_en"))
    messages.success(request, f"{flor.nombre} volvió al inventario activo.")
    return redirect("inventario")


@_session_required()
def panel_usuario(request):
    return render(
        request,
        "usuarios/panel_usuario.html",
        {"usuario": request.current_usuario}
    )


def ver_catalogo(request):
    consulta = request.GET.get("q", "").strip()
    categoria = request.GET.get("categoria", "").strip()
    todos_productos = _todos_los_productos()
    categorias = sorted({producto["categoria"] for producto in todos_productos})
    productos = list(todos_productos)
    mensaje_busqueda = ""

    if len(consulta) > 100:
        consulta = consulta[:100]
        mensaje_busqueda = "La búsqueda se limitó a 100 caracteres."
    if consulta:
        consulta_normalizada = _normalizar_busqueda(consulta)
        productos = [
            producto for producto in productos
            if consulta_normalizada in _normalizar_busqueda(producto["nombre"])
        ]
        if not productos:
            mensaje_busqueda = "No encontramos flores que coincidan con esa búsqueda."

    if categoria:
        if categoria not in categorias:
            productos = []
            mensaje_busqueda = "Selecciona un tipo de flor disponible en el catálogo."
        else:
            productos = [
                producto for producto in productos
                if producto["categoria"] == categoria
            ]
            if not productos and not mensaje_busqueda:
                mensaje_busqueda = "No encontramos flores que coincidan con esos filtros."

    recomendaciones = []
    for recomendacion in RECOMENDACIONES:
        producto = next(
            (
                p for p in todos_productos
                if p["categoria"] == recomendacion["categoria"]
            ),
            None,
        )
        if producto:
            recomendaciones.append({**recomendacion, "producto": producto})
    return render(
        request,
        "usuarios/catalogo.html",
        {
            "productos": [producto_para_vista(p) for p in productos],
            "todos_productos": [producto_para_vista(p) for p in todos_productos],
            "productos_visibles": [producto["slug"] for producto in productos],
            "resultados_count": len(productos),
            "categorias": categorias,
            "categoria_seleccionada": categoria,
            "consulta": consulta,
            "mensaje_busqueda": mensaje_busqueda,
            "recomendaciones": recomendaciones,
            "formato_cop": formato_cop,
        },
    )


def _normalizar_busqueda(texto):
    return "".join(
        caracter
        for caracter in unicodedata.normalize("NFKD", texto).casefold()
        if not unicodedata.combining(caracter)
    )


def detalle_producto(request, slug):
    producto = _obtener_producto(slug)
    if not producto:
        raise Http404("Producto no encontrado")
    return render(
        request,
        "usuarios/detalle_producto.html",
        {"producto": producto_para_vista(producto)},
    )


@require_POST
def agregar_al_carrito(request, slug):
    producto = _obtener_producto(slug)
    if not producto:
        raise Http404("Producto no encontrado")

    try:
        cantidad = int(request.POST.get("cantidad", ""))
    except (TypeError, ValueError):
        cantidad = 0
    if cantidad < 1:
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            return JsonResponse(
                {"ok": False, "message": "Ingresa una cantidad entera mayor que cero."},
                status=400,
            )
        messages.error(request, "Ingresa una cantidad entera mayor que cero.")
        return redirect("detalle_producto", slug=slug)

    carrito = request.session.get("carrito", {})
    if not isinstance(carrito, dict):
        carrito = {}
    actual = carrito.get(slug, 0)
    if not isinstance(actual, int) or isinstance(actual, bool) or actual < 0:
        actual = 0
    solicitada = actual + cantidad
    if producto["inventario_gestionado"] and solicitada > producto["stock"]:
        mensaje = (
            "No hay unidades suficientes. "
            f"Disponibles: {producto['stock']}."
        )
        if request.headers.get("x-requested-with") == "XMLHttpRequest":
            return JsonResponse({"ok": False, "message": mensaje}, status=400)
        messages.error(request, mensaje)
        return redirect("detalle_producto", slug=slug)
    carrito[slug] = solicitada
    request.session["carrito"] = carrito
    mensaje = f"{producto['nombre']} se agregó al carrito."
    if request.headers.get("x-requested-with") == "XMLHttpRequest":
        return JsonResponse(
            {
                "ok": True,
                "message": mensaje,
                "carrito_cantidad": get_cart_quantity(carrito),
            }
        )
    messages.success(request, mensaje)
    return redirect("carrito")


def _resumen_carrito(carrito_sesion):
    productos_carrito = []
    carrito_limpio = {}
    total = 0
    for slug, cantidad in carrito_sesion.items():
        producto = _obtener_producto(slug)
        if (
            not producto
            or not isinstance(cantidad, int)
            or isinstance(cantidad, bool)
            or cantidad < 1
        ):
            continue
        subtotal = producto["precio"] * cantidad
        total += subtotal
        productos_carrito.append(
            {
                **producto_para_vista(producto),
                "cantidad": cantidad,
                "subtotal_formateado": formato_cop(subtotal),
                "stock_disponible": (
                    not producto["inventario_gestionado"]
                    or cantidad <= producto["stock"]
                ),
                "cantidad_maxima": (
                    producto["stock"] if producto["inventario_gestionado"] else ""
                ),
            }
        )
        carrito_limpio[slug] = cantidad
    return productos_carrito, carrito_limpio, total


def ver_carrito(request):
    carrito_sesion = request.session.get("carrito", {})
    if not isinstance(carrito_sesion, dict):
        carrito_sesion = {}

    productos_carrito, carrito_limpio, total = _resumen_carrito(carrito_sesion)

    if carrito_limpio != carrito_sesion:
        request.session["carrito"] = carrito_limpio
    return render(
        request,
        "usuarios/carrito.html",
        {
            "productos_carrito": productos_carrito,
            "total": formato_cop(total),
            "hay_productos_sin_stock": any(
                not producto["stock_disponible"]
                for producto in productos_carrito
            ),
        },
    )


@never_cache
@require_http_methods(["GET", "POST"])
def finalizar_pedido(request):
    usuario = Usuario.objects.filter(
        id=request.session.get("usuario_id"),
        activo=True,
    ).first()
    if not usuario:
        login_url = f'{reverse("login")}?{urlencode({"next": request.get_full_path()})}'
        return redirect(login_url)

    request.current_usuario = usuario
    carrito_sesion = request.session.get("carrito", {})
    if not isinstance(carrito_sesion, dict):
        carrito_sesion = {}
    productos_carrito, carrito_limpio, total = _resumen_carrito(carrito_sesion)
    if carrito_limpio != carrito_sesion:
        request.session["carrito"] = carrito_limpio
    if not productos_carrito:
        messages.info(request, "Agrega productos al carrito antes de enviar una solicitud.")
        return redirect("carrito")
    if any(not producto["stock_disponible"] for producto in productos_carrito):
        messages.error(
            request,
            "Ajusta las cantidades del carrito: el inventario cambió desde que agregaste esos productos.",
        )
        return redirect("carrito")
    if any(not producto["inventario_gestionado"] for producto in productos_carrito):
        messages.error(
            request,
            "No se pueden recibir pedidos de productos sin existencias registradas. "
            "Contacta a la floristería para confirmar disponibilidad.",
        )
        return redirect("carrito")

    form = DireccionEntregaForm(
        request.POST or None,
        initial={"direccion": usuario.direccion},
    )
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            solicitud = SolicitudPedido.objects.create(
                usuario=usuario,
                direccion=form.cleaned_data["direccion"],
                codigo_postal=form.cleaned_data["codigo_postal"],
                ciudad=form.cleaned_data["ciudad"],
                comuna=form.cleaned_data["comuna"],
                detalles_domicilio=form.cleaned_data["detalles_domicilio"],
                datos_autorizados=form.cleaned_data["acepta_uso_datos"],
                total_referencia=total,
            )
            DetalleSolicitudPedido.objects.bulk_create(
                [
                    DetalleSolicitudPedido(
                        solicitud=solicitud,
                        producto_slug=producto["slug"],
                        producto_nombre=producto["nombre"],
                        categoria=producto["categoria"],
                        cantidad=producto["cantidad"],
                        precio_unitario_referencia=producto["precio"],
                    )
                    for producto in productos_carrito
                ]
            )

        request.session["carrito"] = {}
        messages.success(
            request,
            "Tu solicitud quedó registrada. Puedes consultar su estado en Mis pedidos.",
        )
        return redirect("confirmacion_pedido", solicitud_id=solicitud.pk)

    return render(
        request,
        "usuarios/finalizar_pedido.html",
        {
            "form": form,
            "productos_carrito": productos_carrito,
            "total": formato_cop(total),
        },
    )


@_session_required()
@require_http_methods(["GET", "POST"])
def confirmacion_pedido(request, solicitud_id):
    usuario = request.current_usuario
    solicitud_query = SolicitudPedido.objects.prefetch_related(
        "productos",
        "documentos_tributarios",
    )
    solicitud = get_object_or_404(
        solicitud_query,
        pk=solicitud_id,
        usuario=usuario,
    )
    puede_editar_entrega = (
        usuario.tipo not in {"Admin", "Administrador"}
        and solicitud.estado
        in {
            SolicitudPedido.Estado.PENDIENTE,
            SolicitudPedido.Estado.CONTACTADO,
        }
    )
    form = None
    if request.method == "POST":
        if usuario.tipo in {"Admin", "Administrador"}:
            return HttpResponseForbidden(
                "Solo el cliente puede actualizar los datos de entrega."
            )
        with transaction.atomic():
            solicitud = get_object_or_404(
                SolicitudPedido.objects.select_for_update().prefetch_related(
                    "productos",
                    "documentos_tributarios",
                ),
                pk=solicitud_id,
                usuario=usuario,
            )
            if solicitud.estado not in {
                SolicitudPedido.Estado.PENDIENTE,
                SolicitudPedido.Estado.CONTACTADO,
            }:
                messages.error(
                    request,
                    "Los datos de entrega ya no se pueden cambiar después del despacho.",
                )
                return redirect(
                    "confirmacion_pedido",
                    solicitud_id=solicitud.pk,
                )
            form = DireccionPedidoForm(request.POST)
            if form.is_valid():
                campos_actualizados = []
                for campo in (
                    "direccion",
                    "codigo_postal",
                    "ciudad",
                    "comuna",
                    "detalles_domicilio",
                    "url_ruta_google_maps",
                ):
                    nuevo_valor = form.cleaned_data[campo]
                    if getattr(solicitud, campo) != nuevo_valor:
                        setattr(solicitud, campo, nuevo_valor)
                        campos_actualizados.append(campo)
                if not solicitud.datos_autorizados:
                    solicitud.datos_autorizados = True
                    campos_actualizados.append("datos_autorizados")
                if campos_actualizados:
                    solicitud.save(update_fields=tuple(campos_actualizados))
                    logger.info(
                        "Customer %s updated delivery data for order %s",
                        usuario.pk,
                        solicitud.pk,
                    )
                messages.success(
                    request,
                    f"Los datos de entrega de la solicitud #{solicitud.pk} fueron actualizados.",
                )
                return redirect(
                    "confirmacion_pedido",
                    solicitud_id=solicitud.pk,
                )
    elif puede_editar_entrega:
        form = DireccionPedidoForm(
            initial={
                "direccion": solicitud.direccion,
                "codigo_postal": solicitud.codigo_postal,
                "ciudad": solicitud.ciudad,
                "comuna": solicitud.comuna,
                "detalles_domicilio": solicitud.detalles_domicilio,
                "url_ruta_google_maps": solicitud.url_ruta_google_maps,
                "acepta_uso_datos": solicitud.datos_autorizados,
            }
        )

    return render(
        request,
        "usuarios/confirmacion_pedido.html",
        {
            "solicitud": _solicitud_para_vista(solicitud),
            "form": form,
            "puede_editar_entrega": puede_editar_entrega,
        },
    )


def _ajustar_inventario_solicitud(solicitud, *, reponer):
    cantidades = {}
    nombres = {}
    for detalle in solicitud.productos.all():
        slug = detalle.producto_slug
        cantidades[slug] = cantidades.get(slug, 0) + detalle.cantidad
        nombres[slug] = detalle.producto_nombre

    if not cantidades:
        return "La solicitud no tiene productos asociados."

    flores = {
        flor.slug: flor
        for flor in Flor.objects.select_for_update()
        .filter(slug__in=cantidades)
        .order_by("pk")
    }
    faltantes = set(cantidades) - flores.keys()
    if faltantes:
        productos = ", ".join(nombres[slug] for slug in sorted(faltantes))
        return (
            f"No hay registros de inventario para: {productos}. "
            "Completa el inventario antes de continuar."
        )

    for slug, cantidad in cantidades.items():
        existencia = flores[slug].cantidad
        if reponer:
            if existencia + cantidad > 2_147_483_647:
                return "La reposición superaría el máximo permitido de existencias."
        elif existencia < cantidad:
            return (
                f"No hay suficientes existencias de {nombres[slug]} "
                f"(disponibles: {existencia}; solicitadas: {cantidad})."
            )

    for slug, cantidad in cantidades.items():
        flor = flores[slug]
        flor.cantidad += cantidad if reponer else -cantidad
        flor.save(update_fields=("cantidad", "actualizado_en"))
    return None


@_session_required()
@require_http_methods(["GET"])
def ruta_entrega(request, solicitud_id):
    solicitud = get_object_or_404(
        SolicitudPedido.objects.only(
            "id",
            "usuario_id",
            "estado",
            "direccion",
            "comuna",
            "ciudad",
            "codigo_postal",
            "url_ruta_google_maps",
        ),
        pk=solicitud_id,
    )
    usuario = request.current_usuario
    if (
        usuario.tipo not in {"Admin", "Administrador"}
        and solicitud.usuario_id != usuario.pk
    ):
        return HttpResponseForbidden(
            "No tienes permiso para consultar la ruta de este pedido."
        )
    if solicitud.estado not in {
        SolicitudPedido.Estado.DESPACHADO,
        SolicitudPedido.Estado.ENTREGADO,
    }:
        return JsonResponse(
            {"error": "La ruta estará disponible cuando el pedido sea despachado."},
            status=409,
        )

    destino = format_maps_delivery_destination(
        solicitud.direccion,
        solicitud.comuna,
        solicitud.ciudad,
        solicitud.codigo_postal,
    )
    try:
        directions_url = (
            validate_google_maps_directions_url(solicitud.url_ruta_google_maps)
            if solicitud.url_ruta_google_maps
            else build_maps_directions_url(settings.GOOGLE_MAPS_ORIGIN, destino)
        )
    except MapsDirectionsError as error:
        return JsonResponse({"error": str(error)}, status=503)
    return JsonResponse({"directions_url": directions_url})


def _solicitud_para_vista(solicitud):
    productos = [
        {
            "nombre": detalle.producto_nombre,
            "categoria": detalle.categoria,
            "cantidad": detalle.cantidad,
            "precio_unitario": formato_cop(detalle.precio_unitario_referencia),
            "subtotal": formato_cop(detalle.subtotal_referencia),
        }
        for detalle in solicitud.productos.all()
    ]
    documentos = [
        {
            "tipo": documento.get_tipo_display(),
            "numero": documento.numero,
            "codigo_etiqueta": (
                "CUFE" if documento.tipo == DocumentoDIAN.Tipo.FACTURA else "CUDE"
            ),
            "codigo_validacion": documento.codigo_validacion,
            "fecha_expedicion": documento.fecha_expedicion,
        }
        for documento in solicitud.documentos_tributarios.all()
    ]
    etapas = (
        ("pendiente", "Solicitud recibida"),
        ("contactado", "En gestión"),
        ("despachado", "Despachado"),
        ("entregado", "Entregado"),
    )
    estados = [estado for estado, _ in etapas]
    cancelada = solicitud.estado == SolicitudPedido.Estado.CANCELADO
    indice_actual = (
        estados.index(solicitud.estado)
        if solicitud.estado in estados
        else -1
    )
    return {
        "id": solicitud.pk,
        "estado": solicitud.get_estado_display(),
        "estado_codigo": solicitud.estado,
        "inventario_descontado": solicitud.inventario_descontado,
        "pedido_cancelado": cancelada,
        "etapas_seguimiento": [
            {
                "nombre": nombre,
                "completada": indice <= indice_actual,
                "actual": indice == indice_actual,
            }
            for indice, (_, nombre) in enumerate(etapas)
        ],
        "creado_en": solicitud.creado_en,
        "direccion": solicitud.direccion,
        "codigo_postal": solicitud.codigo_postal,
        "ciudad": solicitud.ciudad,
        "comuna": solicitud.comuna,
        "detalles_domicilio": solicitud.detalles_domicilio,
        "productos": productos,
        "documentos_tributarios": documentos,
        "total": formato_cop(solicitud.total_referencia),
    }


@_session_required(admin_only=True)
def pedidos_admin(request):
    solicitudes = (
        SolicitudPedido.objects.select_related("usuario")
        .prefetch_related("productos", "documentos_tributarios")
        .all()
    )
    return render(
        request,
        "usuarios/admin_pedidos.html",
        {
            "solicitudes": [
                {
                    **_solicitud_para_vista(solicitud),
                    "usuario_nombre": solicitud.usuario.nombre,
                    "usuario_correo": solicitud.usuario.correo,
                }
                for solicitud in solicitudes
            ],
        },
    )


@_session_required(admin_only=True)
@require_http_methods(["GET", "POST"])
def detalle_pedido_admin(request, solicitud_id):
    solicitud = get_object_or_404(
        SolicitudPedido.objects.select_related(
            "usuario",
            "pago_confirmado_por",
        ).prefetch_related(
            "productos",
            "documentos_tributarios",
        ),
        pk=solicitud_id,
    )
    if (
        request.method == "POST"
        and request.POST.get("accion") == "actualizar_direccion"
    ):
        messages.error(
            request,
            "Solo el cliente puede cambiar los datos de entrega desde su solicitud.",
        )
        return redirect("admin_detalle_pedido", solicitud_id=solicitud.pk)
    form = EstadoSolicitudPedidoForm(request.POST or None, instance=solicitud)
    if request.method == "POST" and form.is_valid():
        nuevo_estado = form.cleaned_data["estado"]
        with transaction.atomic():
            solicitud = get_object_or_404(
                SolicitudPedido.objects.select_for_update(),
                pk=solicitud_id,
            )
            if nuevo_estado == solicitud.estado:
                messages.info(request, "El pedido ya tiene ese estado.")
            elif nuevo_estado not in TRANSICIONES_ESTADO_SOLICITUD.get(
                solicitud.estado,
                (),
            ):
                messages.error(
                    request,
                    "Ese cambio de estado no está permitido para el pedido.",
                )
            elif (
                nuevo_estado == SolicitudPedido.Estado.DESPACHADO
                and solicitud.pago_confirmado_en is None
            ):
                messages.error(
                    request,
                    "Confirma el pago recibido antes de despachar el pedido.",
                )
            else:
                if (
                    nuevo_estado == SolicitudPedido.Estado.CANCELADO
                    and solicitud.inventario_descontado
                ):
                    error_stock = _ajustar_inventario_solicitud(
                        solicitud,
                        reponer=True,
                    )
                    if error_stock:
                        messages.error(request, error_stock)
                        return redirect(
                            "admin_detalle_pedido",
                            solicitud_id=solicitud.pk,
                        )
                    solicitud.inventario_descontado = False
                solicitud.estado = nuevo_estado
                solicitud.save(
                    update_fields=("estado", "inventario_descontado")
                )
                messages.success(
                    request,
                    (
                        f"Estado de la solicitud #{solicitud.pk} actualizado. "
                        "Si ya se recibió el pago, gestiona el reembolso por fuera del sitio."
                        if nuevo_estado == SolicitudPedido.Estado.CANCELADO
                        and solicitud.pago_confirmado_en is not None
                        else f"Estado de la solicitud #{solicitud.pk} actualizado."
                    ),
                )
        return redirect("admin_detalle_pedido", solicitud_id=solicitud.pk)
    return render(
        request,
        "usuarios/admin_detalle_pedido.html",
        {
            "solicitud": {
                **_solicitud_para_vista(solicitud),
                "usuario_nombre": solicitud.usuario.nombre,
                "usuario_correo": solicitud.usuario.correo,
                "pago_confirmado_en": solicitud.pago_confirmado_en,
                "pago_confirmado_por_nombre": (
                    solicitud.pago_confirmado_por.nombre
                    if solicitud.pago_confirmado_por_id
                    else None
                ),
            },
            "form": form,
        },
    )


@_session_required(admin_only=True)
@require_POST
def confirmar_pago_pedido(request, solicitud_id):
    form = ConfirmacionPagoForm(request.POST)
    if not form.is_valid():
        messages.error(
            request,
            "Marca la confirmación solo después de verificar que el dinero fue recibido.",
        )
        return redirect(
            "admin_detalle_pedido",
            solicitud_id=solicitud_id,
        )

    with transaction.atomic():
        solicitud = get_object_or_404(
            SolicitudPedido.objects.select_for_update(),
            pk=solicitud_id,
        )
        if solicitud.pago_confirmado_en is not None:
            if solicitud.inventario_descontado:
                messages.info(
                    request,
                    f"El pago de la solicitud #{solicitud.pk} ya estaba confirmado.",
                )
            else:
                messages.error(
                    request,
                    "El pago ya estaba registrado, pero el descuento de inventario no. "
                    "Verifica y corrige el inventario manualmente antes de continuar.",
                )
        elif solicitud.estado in {
            SolicitudPedido.Estado.CANCELADO,
            SolicitudPedido.Estado.CERRADO,
        }:
            messages.error(request, "No se puede confirmar el pago de un pedido cerrado o cancelado.")
        else:
            error_stock = _ajustar_inventario_solicitud(
                solicitud,
                reponer=False,
            )
            if error_stock:
                messages.error(
                    request,
                    f"No se confirmó el pago ni se descontó el inventario. {error_stock}",
                )
            else:
                solicitud.pago_confirmado_en = timezone.now()
                solicitud.pago_confirmado_por = request.current_usuario
                solicitud.inventario_descontado = True
                solicitud.save(
                    update_fields=(
                        "pago_confirmado_en",
                        "pago_confirmado_por",
                        "inventario_descontado",
                    )
                )
                messages.success(
                    request,
                    f"Pago confirmado y existencias descontadas para la solicitud #{solicitud.pk}. "
                    "La factura aún debe emitirse y validarse en la DIAN.",
                )
    return redirect("admin_detalle_pedido", solicitud_id=solicitud.pk)


@require_POST
def actualizar_carrito(request, slug):
    producto = _obtener_producto(slug)
    if not producto:
        raise Http404("Producto no encontrado")
    try:
        cantidad = int(request.POST.get("cantidad", ""))
    except (TypeError, ValueError):
        cantidad = 0
    if cantidad < 1:
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse(
                {"ok": False, "message": "La cantidad debe ser un entero mayor que cero."},
                status=400,
            )
        messages.error(request, "La cantidad debe ser un entero mayor que cero.")
        return redirect("carrito")
    if producto["inventario_gestionado"] and cantidad > producto["stock"]:
        mensaje = f"Solo hay {producto['stock']} unidades disponibles de {producto['nombre']}."
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse({"ok": False, "message": mensaje}, status=400)
        messages.error(request, mensaje)
        return redirect("carrito")
    carrito = request.session.get("carrito", {})
    if not isinstance(carrito, dict) or slug not in carrito:
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            return JsonResponse(
                {"ok": False, "message": "Ese producto ya no está en el carrito."},
                status=400,
            )
        messages.error(request, "Ese producto ya no está en el carrito.")
        return redirect("carrito")
    carrito[slug] = cantidad
    request.session["carrito"] = carrito
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        productos_carrito, _, total = _resumen_carrito(carrito)
        producto_actualizado = next(
            producto for producto in productos_carrito if producto["slug"] == slug
        )
        return JsonResponse(
            {
                "ok": True,
                "cantidad": cantidad,
                "subtotal": producto_actualizado["subtotal_formateado"],
                "total": formato_cop(total),
            }
        )
    messages.success(request, "Cantidad actualizada.")
    return redirect("carrito")


@_session_required(admin_only=True)
@require_http_methods(["GET", "POST"])
def registrar_documento_dian(request, solicitud_id):
    solicitud = get_object_or_404(
        SolicitudPedido.objects.select_related("usuario").prefetch_related(
            "productos",
            "documentos_tributarios",
        ),
        pk=solicitud_id,
    )
    form = DocumentoDIANForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if (
            form.cleaned_data["tipo"] == DocumentoDIAN.Tipo.FACTURA
            and solicitud.pago_confirmado_en is None
        ):
            messages.error(
                request,
                "Confirma primero la recepción del pago; después emite y valida "
                "la factura en la DIAN.",
            )
            return redirect(
                "admin_detalle_pedido",
                solicitud_id=solicitud.pk,
            )
        documento = form.save(commit=False)
        documento.solicitud = solicitud
        documento.registrado_por = request.current_usuario
        documento.save()
        messages.success(
            request,
            f"Se registró la referencia DIAN {documento.numero}.",
        )
        return redirect("admin_detalle_pedido", solicitud_id=solicitud.pk)
    return render(
        request,
        "usuarios/admin_registrar_documento_dian.html",
        {
            "solicitud": {
                **_solicitud_para_vista(solicitud),
                "usuario_nombre": solicitud.usuario.nombre,
            },
            "form": form,
        },
    )


@require_POST
def quitar_del_carrito(request, slug):
    carrito = request.session.get("carrito", {})
    if isinstance(carrito, dict) and slug in carrito:
        carrito.pop(slug)
        request.session["carrito"] = carrito
        messages.success(request, "Producto eliminado del carrito.")
    return redirect("carrito")


@_session_required()
def mis_pedidos(request):
    solicitudes = SolicitudPedido.objects.filter(
        usuario=request.current_usuario
    ).prefetch_related("productos", "documentos_tributarios")
    return render(
        request,
        "usuarios/mis_pedidos.html",
        {
            "solicitudes": [
                _solicitud_para_vista(solicitud)
                for solicitud in solicitudes
            ],
        },
    )


@_session_required()
def mi_perfil(request):
    usuario = request.current_usuario
    if usuario.tipo in {"Admin", "Administrador"}:
        return HttpResponseForbidden(
            "La edición del perfil personal está disponible para clientes."
        )
    return render(
        request,
        "usuarios/mi_perfil.html",
        {"usuario": usuario},
    )


@_session_required()
@require_http_methods(["GET", "POST"])
def editar_mi_perfil(request):
    usuario = request.current_usuario
    if usuario.tipo in {"Admin", "Administrador"}:
        return HttpResponseForbidden(
            "La edición del perfil personal está disponible para clientes."
        )
    form = PerfilUsuarioForm(
        request.POST or None,
        usuario=usuario,
    )
    if request.method == "POST" and form.is_valid():
        nueva_contrasena = form.cleaned_data["nueva_contrasena"]
        if nueva_contrasena and not _verify_and_upgrade_password(
            usuario,
            form.cleaned_data["contrasena_actual"],
        ):
            form.add_error(
                "contrasena_actual",
                "La contraseña actual no es correcta.",
            )
            return render(
                request,
                "usuarios/editar_mi_perfil.html",
                {"usuario": usuario, "form": form},
                status=400,
            )

        usuario.nombre = form.cleaned_data["nombre"]
        usuario.direccion = form.cleaned_data["direccion"]
        update_fields = ["nombre", "direccion"]
        if nueva_contrasena:
            usuario.contrasena = make_password(nueva_contrasena)
            update_fields.append("contrasena")
            request.session.cycle_key()
        usuario.save(update_fields=update_fields)
        request.session["usuario_nombre"] = usuario.nombre
        messages.success(request, "Tu perfil se actualizó correctamente.")
        return redirect("mi_perfil")

    return render(
        request,
        "usuarios/editar_mi_perfil.html",
        {"usuario": usuario, "form": form},
    )


@require_http_methods(["GET", "POST"])
def logout_usuario(request):
    if request.method == "GET":
        messages.info(
            request,
            "Para cerrar sesión, utiliza el botón Cerrar sesión.",
        )
        return redirect("inicio")
    request.session.flush()
    return redirect("login")
