import json
import re
from io import StringIO
from decimal import Decimal
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse
from unittest.mock import patch

from django.contrib.auth.hashers import check_password, identify_hasher
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from usuarios.catalog import PRODUCTOS_FLORES_CALI
from usuarios.maps import (
    MapsDirectionsError,
    build_maps_directions_url,
    format_maps_delivery_destination,
    validate_google_maps_directions_url,
)
from usuarios.models import (
    DetalleSolicitudPedido,
    DocumentoDIAN,
    Flor,
    SolicitudPedido,
    Usuario,
)


class UsuarioRoutesTest(TestCase):
    def setUp(self):
        Flor.objects.filter(
            slug__in=('rosa-roja', 'ramo-tulipanes', 'orquidea-blanca', 'lirio-del-valle')
        ).update(cantidad=100, activo=True)

    def _login_como(self, tipo='Usuario'):
        usuario = Usuario.objects.create(
            nombre='Ana', correo='ana@flores.com', contrasena='legacy', tipo=tipo
        )
        session = self.client.session
        session['usuario_id'] = usuario.pk
        session['usuario_tipo'] = tipo
        session.save()
        return usuario

    def _datos_entrega(self, **overrides):
        return {
            'direccion': 'Calle 5 # 10-20, San Fernando',
            'codigo_postal': '760001',
            'ciudad': 'Cali',
            'comuna': '19',
            'detalles_domicilio': 'Unidad 3, casa 12, portería principal',
            'acepta_uso_datos': 'on',
            **overrides,
        }

    def test_rutas_del_panel_usuario_existen(self):
        usuario = Usuario.objects.create(
            nombre='Ana', correo='ana@flores.com', contrasena='legacy', tipo='Usuario'
        )
        session = self.client.session
        session['usuario_id'] = usuario.pk
        session.save()
        self.assertEqual(self.client.get(reverse('catalogo')).status_code, 200)
        self.assertEqual(self.client.get(reverse('mis_pedidos')).status_code, 200)
        self.assertEqual(self.client.get(reverse('mi_perfil')).status_code, 200)
        self.assertEqual(self.client.get(reverse('editar_mi_perfil')).status_code, 200)
        self.assertEqual(self.client.get(reverse('finalizar_pedido')).status_code, 302)

    def test_favicon_de_marca_se_incluye_en_la_plantilla_base(self):
        response = self.client.get(reverse('inicio'))

        self.assertContains(response, 'rel="icon" type="image/svg+xml"')
        self.assertContains(response, 'usuarios/images/favicon.svg')

    def test_rutas_privadas_exigen_sesion_y_admin(self):
        self.assertRedirects(self.client.get(reverse('panel_usuario')), reverse('login'))
        self.assertRedirects(self.client.get(reverse('panel_admin')), reverse('login'))
        self.assertRedirects(self.client.get(reverse('buscar_usuario')), reverse('login'))

        usuario = Usuario.objects.create(
            nombre='Ana', correo='ana@flores.com', contrasena='legacy', tipo='Usuario'
        )
        session = self.client.session
        session['usuario_id'] = usuario.pk
        session.save()
        self.assertEqual(self.client.get(reverse('panel_usuario')).status_code, 200)
        self.assertEqual(self.client.get(reverse('buscar_usuario')).status_code, 403)

        usuario.tipo = 'Administrador'
        usuario.save(update_fields=['tipo'])
        self.assertEqual(self.client.get(reverse('panel_admin')).status_code, 200)
        self.assertEqual(self.client.get(reverse('buscar_usuario')).status_code, 200)

    def test_checkout_requiere_sesion_y_regresa_al_checkout_despues_del_login(self):
        usuario = Usuario.objects.create(
            nombre='Ana', correo='ana@flores.com', contrasena='legacy', tipo='Usuario'
        )
        self.client.post(
            reverse('agregar_al_carrito', kwargs={'slug': 'rosa-roja'}),
            {'cantidad': '2'},
        )

        response = self.client.get(reverse('finalizar_pedido'))

        self.assertEqual(response.status_code, 302)
        self.assertIn('next=%2Ffinalizar_pedido%2F', response['Location'])
        login_response = self.client.post(
            reverse('login'),
            {
                'correo': usuario.correo,
                'contrasena': 'legacy',
                'next': reverse('finalizar_pedido'),
            },
        )
        self.assertRedirects(login_response, reverse('finalizar_pedido'))
        self.assertEqual(self.client.session['carrito'], {'rosa-roja': 2})

    def test_login_no_redirige_a_un_host_externo_por_next(self):
        usuario = Usuario.objects.create(
            nombre='Ana', correo='ana@flores.com', contrasena='legacy', tipo='Usuario'
        )

        response = self.client.post(
            reverse('login'),
            {
                'correo': usuario.correo,
                'contrasena': 'legacy',
                'next': 'https://sitio-malicioso.example/',
            },
        )

        self.assertRedirects(response, reverse('panel_usuario'))

    def test_usuario_autenticado_no_ve_login_y_se_redirige_a_next_valido(self):
        self._login_como()

        response = self.client.get(
            reverse('login'),
            {'next': reverse('mis_pedidos')},
        )

        self.assertRedirects(response, reverse('mis_pedidos'))

    def test_login_informa_cuando_la_cuenta_esta_inactiva(self):
        Usuario.objects.create(
            nombre='Carlos',
            correo='carlos@flores.com',
            contrasena='legacy',
            tipo='Usuario',
            activo=False,
        )

        response = self.client.post(
            reverse('login'),
            {'correo': 'Carlos', 'contrasena': 'legacy'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Esta cuenta está inactiva.')
        self.assertNotIn('usuario_id', self.client.session)

        response = self.client.post(
            reverse('login'),
            {'correo': 'Carlos', 'contrasena': 'incorrecta'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Credenciales incorrectas')
        self.assertNotContains(response, 'Esta cuenta está inactiva.')
        self.assertNotIn('usuario_id', self.client.session)

    def test_login_mantiene_mensaje_generico_para_credenciales_incorrectas(self):
        Usuario.objects.create(
            nombre='Ana',
            correo='ana@flores.com',
            contrasena='legacy',
            tipo='Usuario',
            activo=True,
        )

        response = self.client.post(
            reverse('login'),
            {'correo': 'ana@flores.com', 'contrasena': 'incorrecta'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Credenciales incorrectas')
        self.assertNotContains(response, 'Esta cuenta está inactiva.')

    def test_panel_usuario_presenta_accesos_sin_datos_ficticios(self):
        self._login_como()

        response = self.client.get(reverse('panel_usuario'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Todo lo que necesitas, a tu alcance')
        self.assertContains(response, 'Mi perfil')
        self.assertContains(response, 'Mis pedidos')
        self.assertContains(response, 'Catálogo')
        self.assertNotContains(response, 'Total de ventas')

    def test_perfil_presenta_datos_sin_aviso_de_contacto_a_administracion(self):
        usuario = self._login_como()

        response = self.client.get(reverse('mi_perfil'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, usuario.nombre)
        self.assertContains(response, usuario.correo)
        self.assertContains(response, 'Aún no has agregado una dirección.')
        self.assertContains(response, 'Editar mis datos')
        self.assertContains(response, reverse('editar_mi_perfil'))
        self.assertNotContains(response, 'Cambiar contraseña')
        self.assertNotContains(response, 'Guardar cambios')
        self.assertContains(response, 'profile-card')
        self.assertContains(response, 'Volver a mi espacio')
        self.assertNotContains(response, 'contacta con la administración')

    def test_cliente_accede_al_formulario_de_edicion_desde_el_perfil(self):
        usuario = self._login_como()
        usuario.direccion = 'Calle 5 # 10-20'
        usuario.save(update_fields=['direccion'])

        response = self.client.get(reverse('editar_mi_perfil'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Editar mis datos')
        self.assertContains(response, 'Cambiar contraseña')
        self.assertContains(response, 'value="Calle 5 # 10-20"')
        self.assertContains(response, reverse('mi_perfil'))

    def test_cliente_actualiza_nombre_y_direccion_desde_su_perfil(self):
        usuario = self._login_como()

        response = self.client.post(
            reverse('editar_mi_perfil'),
            {'nombre': 'Ana María', 'direccion': 'Carrera 10 # 20-30'},
        )

        self.assertRedirects(response, reverse('mi_perfil'))
        usuario.refresh_from_db()
        self.assertEqual(usuario.nombre, 'Ana María')
        self.assertEqual(usuario.direccion, 'Carrera 10 # 20-30')
        self.assertEqual(self.client.session['usuario_nombre'], 'Ana María')
        self.assertContains(self.client.get(reverse('mi_perfil')), 'Ana María')

    def test_cliente_cambia_contrasena_solo_con_contrasena_actual_valida(self):
        usuario = self._login_como()

        response = self.client.post(
            reverse('editar_mi_perfil'),
            {
                'nombre': usuario.nombre,
                'direccion': 'Carrera 10 # 20-30',
                'contrasena_actual': 'incorrecta',
                'nueva_contrasena': 'FloresSeguras!2026',
                'confirmar_contrasena': 'FloresSeguras!2026',
            },
        )

        self.assertEqual(response.status_code, 400)
        usuario.refresh_from_db()
        self.assertEqual(usuario.contrasena, 'legacy')

        response = self.client.post(
            reverse('editar_mi_perfil'),
            {
                'nombre': usuario.nombre,
                'direccion': 'Carrera 10 # 20-30',
                'contrasena_actual': 'legacy',
                'nueva_contrasena': 'FloresSeguras!2026',
                'confirmar_contrasena': 'FloresSeguras!2026',
            },
        )

        self.assertRedirects(response, reverse('mi_perfil'))
        usuario.refresh_from_db()
        self.assertTrue(check_password('FloresSeguras!2026', usuario.contrasena))
        self.assertNotEqual(usuario.contrasena, 'legacy')

    def test_checkout_precarga_direccion_del_perfil(self):
        usuario = self._login_como()
        usuario.direccion = 'Carrera 10 # 20-30'
        usuario.save(update_fields=['direccion'])
        self.client.post(
            reverse('agregar_al_carrito', kwargs={'slug': 'rosa-roja'}),
            {'cantidad': '1'},
        )

        response = self.client.get(reverse('finalizar_pedido'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'value="Carrera 10 # 20-30"')

    def test_pedidos_y_panel_admin_no_muestran_avisos_de_funcionalidad_pendiente(self):
        self._login_como(tipo='Administrador')

        orders_response = self.client.get(reverse('mis_pedidos'))
        admin_response = self.client.get(reverse('panel_admin'))

        self.assertEqual(orders_response.status_code, 200)
        self.assertContains(orders_response, 'Aún no hay pedidos para mostrar')
        self.assertNotContains(orders_response, 'pedidos persistentes')
        self.assertEqual(admin_response.status_code, 200)
        self.assertNotContains(admin_response, 'no hay pedidos ni inventario persistente')

    def test_checkout_persiste_solicitud_y_detalles_limpia_carrito_y_muestra_historial(self):
        usuario = self._login_como()
        self.client.post(
            reverse('agregar_al_carrito', kwargs={'slug': 'rosa-roja'}),
            {'cantidad': '2'},
        )
        self.client.post(
            reverse('agregar_al_carrito', kwargs={'slug': 'ramo-tulipanes'}),
            {'cantidad': '1'},
        )

        checkout_response = self.client.get(reverse('finalizar_pedido'))
        self.assertEqual(checkout_response.status_code, 200)
        self.assertContains(checkout_response, 'Código postal')
        self.assertContains(checkout_response, 'Comuna')
        self.assertContains(checkout_response, 'Detalles adicionales (opcional)')
        self.assertContains(
            checkout_response,
            'compartir la dirección, comuna, ciudad y código postal con '
            'Google Maps cuando abra el enlace de la ruta estimada',
        )
        self.assertContains(checkout_response, 'Unidad, torre, casa')

        response = self.client.post(
            reverse('finalizar_pedido'),
            self._datos_entrega(),
        )

        solicitud = SolicitudPedido.objects.get(usuario=usuario)
        self.assertRedirects(
            response,
            reverse('confirmacion_pedido', kwargs={'solicitud_id': solicitud.pk}),
        )
        self.assertEqual(solicitud.direccion, 'Calle 5 # 10-20, San Fernando')
        self.assertEqual(solicitud.codigo_postal, '760001')
        self.assertEqual(solicitud.ciudad, 'Cali')
        self.assertEqual(solicitud.comuna, '19')
        self.assertEqual(
            solicitud.detalles_domicilio,
            'Unidad 3, casa 12, portería principal',
        )
        self.assertTrue(solicitud.datos_autorizados)
        self.assertEqual(solicitud.total_referencia, 42000)
        detalles = list(solicitud.productos.order_by('producto_slug'))
        self.assertEqual(len(detalles), 2)
        self.assertEqual(
            [(detalle.producto_slug, detalle.cantidad) for detalle in detalles],
            [('ramo-tulipanes', 1), ('rosa-roja', 2)],
        )
        self.assertEqual(self.client.session['carrito'], {})

        confirmation = self.client.get(
            reverse('confirmacion_pedido', kwargs={'solicitud_id': solicitud.pk})
        )
        self.assertContains(confirmation, 'Solicitud recibida')
        self.assertContains(confirmation, 'Calle 5 # 10-20, San Fernando')
        self.assertContains(confirmation, 'Unidad 3, casa 12')
        self.assertContains(confirmation, '$42.000')

        history = self.client.get(reverse('mis_pedidos'))
        self.assertContains(history, f'Solicitud #{solicitud.pk}')
        self.assertContains(history, 'Pendiente de revisión')
        self.assertContains(
            history,
            'El mapa y el tiempo estimado estarán disponibles cuando se despache tu pedido.',
        )
        self.assertNotContains(history, 'order-route-link')

    def test_checkout_rechaza_datos_invalidos_y_conserva_el_carrito(self):
        self._login_como()
        self.client.post(
            reverse('agregar_al_carrito', kwargs={'slug': 'rosa-roja'}),
            {'cantidad': '2'},
        )

        response = self.client.post(
            reverse('finalizar_pedido'),
            self._datos_entrega(codigo_postal='7600', acepta_uso_datos=''),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'código postal colombiano de 6 dígitos')
        self.assertEqual(
            response.context['form'].errors['acepta_uso_datos'],
            [
                'Debes autorizar el uso de los datos y el cálculo de la ruta '
                'para enviar la solicitud.'
            ],
        )
        self.assertEqual(SolicitudPedido.objects.count(), 0)
        self.assertEqual(self.client.session['carrito'], {'rosa-roja': 2})

    def test_checkout_rechaza_una_ciudad_fuera_de_cobertura(self):
        self._login_como()
        self.client.post(
            reverse('agregar_al_carrito', kwargs={'slug': 'rosa-roja'}),
            {'cantidad': '1'},
        )

        response = self.client.post(
            reverse('finalizar_pedido'),
            self._datos_entrega(ciudad='Bogotá'),
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'solo tenemos cobertura en Cali, Yumbo, Jamundí y Palmira')
        self.assertEqual(SolicitudPedido.objects.count(), 0)
        self.assertEqual(self.client.session['carrito'], {'rosa-roja': 1})

    def test_usuario_no_puede_ver_solicitud_de_otra_cuenta(self):
        propietario = self._login_como()
        self.client.post(
            reverse('agregar_al_carrito', kwargs={'slug': 'rosa-roja'}),
            {'cantidad': '1'},
        )
        self.client.post(
            reverse('finalizar_pedido'),
            self._datos_entrega(),
        )
        solicitud = SolicitudPedido.objects.get(usuario=propietario)
        otro_usuario = Usuario.objects.create(
            nombre='Beatriz',
            correo='beatriz@flores.com',
            contrasena='legacy',
            tipo='Usuario',
        )
        otro_cliente = Client()
        session = otro_cliente.session
        session['usuario_id'] = otro_usuario.pk
        session['usuario_tipo'] = otro_usuario.tipo
        session.save()

        response = otro_cliente.get(
            reverse('confirmacion_pedido', kwargs={'solicitud_id': solicitud.pk})
        )

        self.assertEqual(response.status_code, 404)

    def test_formulario_de_registro_exige_csrf(self):
        client = Client(enforce_csrf_checks=True)
        response = client.post(
            reverse('crear_usuario'),
            {'nombre': 'Ana', 'correo': 'csrf@flores.com', 'contrasena': 'FloresSeguras!2026'},
        )
        self.assertEqual(response.status_code, 403)

    @override_settings(
        EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
        EMAIL_HOST='smtp.test',
        DEFAULT_FROM_EMAIL='no-reply@flores.test',
    )
    def test_recuperacion_envia_codigo_y_restablece_contrasena(self):
        Usuario.objects.create(
            nombre='Ana',
            correo='ana@flores.com',
            contrasena='vieja123',
            tipo='Usuario',
            activo=True,
        )

        response = self.client.get(reverse('recuperar_contrasena'))
        self.assertEqual(response.status_code, 200)

        response = self.client.post(
            reverse('recuperar_contrasena'),
            {'correo': 'ana@flores.com'}
        )
        self.assertEqual(len(mail.outbox), 1)
        codigo = re.search(r'\b(\d{6})\b', mail.outbox[0].body).group(1)
        self.assertNotIn(codigo, response.content.decode())
        self.assertIn('recuperar_codigo_hash', self.client.session)

        unknown_response = self.client.post(
            reverse('recuperar_contrasena'),
            {'correo': 'inexistente@flores.com'},
        )
        self.assertContains(unknown_response, 'recibirás un código')
        self.assertEqual(len(mail.outbox), 1)

        response = self.client.post(
            reverse('recuperar_contrasena'),
            {
                'codigo': codigo,
                'nueva_contrasena': 'FloresSeguras!2026',
            },
        )
        self.assertContains(response, 'Tu contraseña se ha actualizado correctamente')
        usuario = Usuario.objects.get(correo='ana@flores.com')
        self.assertTrue(check_password('FloresSeguras!2026', usuario.contrasena))
        self.assertNotIn('recuperar_codigo_hash', self.client.session)

    @override_settings(
        EMAIL_PROVIDER='smtp',
        EMAIL_HOST='',
        DEFAULT_FROM_EMAIL='',
    )
    def test_recuperacion_informa_configuracion_smtp_pendiente(self):
        response = self.client.post(
            reverse('recuperar_contrasena'),
            {'correo': 'ana@flores.com'},
        )
        self.assertContains(response, 'EMAIL_HOST')
        self.assertContains(response, 'EMAIL_HOST_PASSWORD')
        self.assertContains(response, 'EMAIL_PROVIDER=resend')
        self.assertContains(response, 'archivo .env local')
        self.assertContains(response, 'La recuperación por correo aún no está configurada')

    @override_settings(
        EMAIL_PROVIDER='resend',
        RESEND_API_KEY='',
        DEFAULT_FROM_EMAIL='',
    )
    def test_recuperacion_informa_configuracion_resend_pendiente(self):
        response = self.client.post(
            reverse('recuperar_contrasena'),
            {'correo': 'ana@flores.com'},
        )

        self.assertContains(response, 'RESEND_API_KEY')
        self.assertContains(response, 'DEFAULT_FROM_EMAIL')
        self.assertContains(response, 'archivo .env local')

    @override_settings(
        EMAIL_PROVIDER='resend',
        RESEND_API_KEY='test-resend-key',
        DEFAULT_FROM_EMAIL='Flores Cali <onboarding@resend.dev>',
        EMAIL_TIMEOUT=10,
    )
    @patch('usuarios.views.urlopen')
    def test_recuperacion_envia_codigo_mediante_resend_api(self, urlopen_mock):
        usuario = Usuario.objects.create(
            nombre='Ana',
            correo='ana@flores.com',
            contrasena='vieja123',
            tipo='Usuario',
            activo=True,
        )
        urlopen_mock.return_value.__enter__.return_value.status = 200

        response = self.client.post(
            reverse('recuperar_contrasena'),
            {'correo': usuario.correo},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Revisa el correo de tu cuenta')
        api_request = urlopen_mock.call_args.args[0]
        self.assertEqual(api_request.full_url, 'https://api.resend.com/emails')
        self.assertEqual(api_request.get_header('Authorization'), 'Bearer test-resend-key')
        payload = json.loads(api_request.data)
        self.assertEqual(payload['from'], 'Flores Cali <onboarding@resend.dev>')
        self.assertEqual(payload['to'], [usuario.correo])
        self.assertEqual(payload['subject'], 'Código para recuperar tu cuenta de Flores Cali')
        self.assertRegex(
            payload['text'],
            r'Tu código de recuperación es \d{6}\. Vence en 10 minutos\.',
        )
        codigo = re.search(r'\b(\d{6})\b', payload['text']).group(1)
        self.assertIn('html', payload)
        self.assertIn(codigo, payload['html'])
        self.assertNotIn(codigo, response.content.decode())
        self.assertIn('recuperar_codigo_hash', self.client.session)
        urlopen_mock.assert_called_once()

    @override_settings(
        EMAIL_PROVIDER='resend',
        RESEND_API_KEY='test-resend-key',
        DEFAULT_FROM_EMAIL='Flores Cali <onboarding@resend.dev>',
        EMAIL_TIMEOUT=10,
    )
    @patch(
        'usuarios.views.urlopen',
        side_effect=HTTPError('https://api.resend.com/emails', 403, 'rejected', {}, None),
    )
    def test_error_resend_no_devuelve_500_ni_guarda_codigo(self, urlopen_mock):
        Usuario.objects.create(
            nombre='Ana',
            correo='ana@flores.com',
            contrasena='vieja123',
            tipo='Usuario',
            activo=True,
        )

        with self.assertLogs('usuarios.views', level='ERROR'):
            response = self.client.post(
                reverse('recuperar_contrasena'),
                {'correo': 'ana@flores.com'},
            )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'No se pudo enviar el correo de recuperación')
        self.assertNotIn('recuperar_codigo_hash', self.client.session)
        urlopen_mock.assert_called_once()

    @override_settings(
        EMAIL_HOST='smtp.test',
        DEFAULT_FROM_EMAIL='no-reply@flores.test',
    )
    @patch('usuarios.views.EmailMultiAlternatives.send', side_effect=TimeoutError('SMTP connection timed out'))
    def test_recuperacion_smtp_timeout_no_produce_error_500(self, send_mock):
        Usuario.objects.create(
            nombre='Ana',
            correo='ana@flores.com',
            contrasena='vieja123',
            tipo='Usuario',
            activo=True,
        )

        with self.assertLogs('usuarios.views', level='ERROR'):
            response = self.client.post(
                reverse('recuperar_contrasena'),
                {'correo': 'ana@flores.com'},
            )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'No se pudo enviar el correo de recuperación')
        self.assertNotContains(response, 'SMTP connection timed out')
        self.assertNotIn('recuperar_codigo_hash', self.client.session)
        send_mock.assert_called_once()

    @override_settings(
        EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
        EMAIL_HOST='smtp.test',
        DEFAULT_FROM_EMAIL='no-reply@flores.test',
    )
    def test_codigo_expirado_pide_una_nueva_solicitud(self):
        session = self.client.session
        session['recuperar_codigo_hash'] = 'hash-expirado'
        session['recuperar_email'] = 'ana@flores.com'
        session['recuperar_expira'] = 0
        session['recuperar_intentos'] = 0
        session.save()

        response = self.client.post(
            reverse('recuperar_contrasena'),
            {'codigo': '123456', 'nueva_contrasena': 'FloresSeguras!2026'},
        )

        self.assertContains(response, 'La solicitud de recuperación ha expirado')
        self.assertContains(response, 'name="correo"')
        self.assertNotContains(response, 'name="codigo"')
        self.assertNotIn('recuperar_codigo_hash', self.client.session)

    @override_settings(
        EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend',
        EMAIL_HOST='smtp.test',
        DEFAULT_FROM_EMAIL='no-reply@flores.test',
    )
    def test_codigo_se_invalida_despues_de_cinco_intentos(self):
        usuario = Usuario.objects.create(
            nombre='Ana',
            correo='ana@flores.com',
            contrasena='vieja123',
            tipo='Usuario',
            activo=True,
        )
        self.client.post(
            reverse('recuperar_contrasena'),
            {'correo': usuario.correo},
        )

        for _ in range(5):
            response = self.client.post(
                reverse('recuperar_contrasena'),
                {'codigo': '000000', 'nueva_contrasena': 'FloresSeguras!2026'},
            )

        self.assertContains(response, 'Superaste el número de intentos')
        self.assertNotIn('recuperar_codigo_hash', self.client.session)
        usuario.refresh_from_db()
        self.assertFalse(check_password('FloresSeguras!2026', usuario.contrasena))

    def test_registro_guarda_hash_y_login_autentica(self):
        response = self.client.post(
            reverse('crear_usuario'),
            {
                'nombre': 'Lucia',
                'correo': 'lucia@flores.com',
                'contrasena': 'FloresSeguras!2026',
            },
        )
        self.assertRedirects(response, reverse('login'))
        usuario = Usuario.objects.get(correo='lucia@flores.com')
        identify_hasher(usuario.contrasena)
        self.assertNotEqual(usuario.contrasena, 'FloresSeguras!2026')

        response = self.client.post(
            reverse('login'),
            {'correo': 'lucia@flores.com', 'contrasena': 'FloresSeguras!2026'},
        )
        self.assertRedirects(response, reverse('panel_usuario'))

    def test_login_migra_contrasena_legacy_sin_cambiarla(self):
        usuario = Usuario.objects.create(
            nombre='Legacy',
            correo='legacy@flores.com',
            contrasena='ClaveVieja!2026',
            tipo='Usuario',
            activo=True,
        )
        response = self.client.post(
            reverse('login'),
            {'correo': 'legacy@flores.com', 'contrasena': 'ClaveVieja!2026'},
        )
        self.assertRedirects(response, reverse('panel_usuario'))
        usuario.refresh_from_db()
        self.assertTrue(check_password('ClaveVieja!2026', usuario.contrasena))

    def test_comando_hash_legacy_no_imprime_credenciales(self):
        Usuario.objects.create(
            nombre='Legacy',
            correo='legacy2@flores.com',
            contrasena='ClaveVieja!2026',
            tipo='Usuario',
            activo=True,
        )
        output = StringIO()
        call_command('hash_legacy_passwords', stdout=output)
        usuario = Usuario.objects.get(correo='legacy2@flores.com')
        self.assertTrue(check_password('ClaveVieja!2026', usuario.contrasena))
        self.assertNotIn('ClaveVieja!2026', output.getvalue())

    def test_catalogo_muestra_flores_con_disponibilidad_y_recomendaciones(self):
        response = self.client.get(reverse('catalogo'))
        self.assertEqual(response.status_code, 200)

        content = response.content.decode()
        self.assertIn('Rosa Roja', content)
        self.assertIn('Disponible', content)
        self.assertNotIn('Este catálogo conserva los productos de demostración existentes', content)
        self.assertIn('Recomendación educativa', content)
        self.assertIn('Aniversario', content)
        self.assertNotContains(response, 'Carrito de demostración')

    def test_catalogo_agrega_al_carrito_sin_redireccion_y_actualiza_contador(self):
        agregar_url = reverse('agregar_al_carrito', kwargs={'slug': 'rosa-roja'})

        response = self.client.post(
            agregar_url,
            {'cantidad': '2'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            HTTP_ACCEPT='application/json',
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/json')
        self.assertEqual(response.json(), {
            'ok': True,
            'message': 'Rosa Roja se agregó al carrito.',
            'carrito_cantidad': 2,
        })
        self.assertEqual(self.client.session['carrito'], {'rosa-roja': 2})
        catalog_response = self.client.get(reverse('catalogo'))
        self.assertContains(catalog_response, 'Carrito, 2 artículos')
        self.assertContains(catalog_response, 'class="nav-cart-icon"')
        self.assertContains(catalog_response, 'aria-hidden="true" focusable="false"')
        self.assertContains(catalog_response, 'data-cart-form')
        self.assertContains(catalog_response, 'usuarios/js/cart.js')

        response = self.client.post(
            agregar_url,
            {'cantidad': '3'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(response.json()['carrito_cantidad'], 5)
        self.assertEqual(self.client.session['carrito'], {'rosa-roja': 5})

    def test_catalogo_ajax_informa_cantidad_invalida_sin_cambiar_sesion(self):
        response = self.client.post(
            reverse('agregar_al_carrito', kwargs={'slug': 'rosa-roja'}),
            {'cantidad': '0'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            HTTP_ACCEPT='application/json',
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['ok'], False)
        self.assertIn('cantidad entera mayor que cero', response.json()['message'])
        self.assertNotIn('carrito', self.client.session)

    def test_inicio_y_login_tienen_rutas_publicas_distintas(self):
        self.assertEqual(self.client.get(reverse('inicio')).status_code, 200)
        self.assertEqual(self.client.get(reverse('login')).status_code, 200)
        response = self.client.get(reverse('inicio'))
        self.assertContains(response, 'Explorar catálogo')
        self.assertNotContains(response, 'datos de demostración existentes en el catálogo')
        self.assertNotContains(response, 'Catálogo demostrativo.')

    def test_navegacion_de_empresa_y_contacto_permanece_en_el_sitio(self):
        response = self.client.get(reverse('inicio'))

        self.assertContains(response, 'Entregas en Cali, Yumbo, Jamundí y Palmira')
        self.assertContains(response, 'tel:+573134068215')
        self.assertContains(response, 'href="/#nosotros"')
        self.assertContains(response, 'href="/#contacto"')
        self.assertContains(response, 'id="nosotros"')
        self.assertContains(response, 'id="contacto"')
        self.assertContains(response, 'únicamente por encargo')
        self.assertContains(response, 'No contamos con local abierto al público')
        self.assertNotContains(response, 'Lunes a sábado')
        self.assertNotContains(response, 'https://www.florescali.com/contents/acercaempresa')
        self.assertNotContains(response, 'https://www.florescali.com/contents/contact')

    def test_inicio_enlaza_a_categorias_del_catalogo(self):
        Flor.objects.create(
            nombre='Rosa de prueba',
            slug='rosa-de-prueba',
            categoria='Rosas',
            descripcion='Producto para probar el acceso por categoría.',
            precio=Decimal('15000.00'),
            cantidad=4,
        )

        response = self.client.get(reverse('inicio'))

        self.assertContains(response, 'Rosas')
        self.assertContains(response, 'categoria=Rosas')
        catalog_response = self.client.get(
            reverse('catalogo'),
            {'categoria': 'Rosas'},
        )
        self.assertContains(catalog_response, 'Rosa de prueba')

    def test_catalogo_muestra_arreglos_de_flores_cali_con_fotos_locales(self):
        response = self.client.get(reverse('catalogo'))

        self.assertContains(response, 'Cofre de rosas y chocolates')
        self.assertContains(
            response,
            '/static/usuarios/images/florescali/1022.webp',
        )

    def test_catalogo_integra_busqueda_global_y_filtros_visibles(self):
        response = self.client.get(reverse('catalogo'), {'q': 'Ros'})

        self.assertContains(response, 'Buscar por nombre de arreglo')
        self.assertContains(response, 'name="q"')
        self.assertContains(response, 'value="Ros"')
        self.assertContains(response, 'aria-label="Categorías del catálogo"')
        self.assertContains(response, 'Explorar categorías')
        self.assertContains(response, 'Arreglos disponibles')
        self.assertEqual(response.context['resultados_count'], 8)

    def test_inicio_refleja_precio_stock_e_imagen_del_inventario(self):
        flor = Flor.objects.get(slug='bouquet-hortensias-lirios')
        flor.precio = Decimal('175000.00')
        flor.cantidad = 3
        flor.save(update_fields=('precio', 'cantidad'))

        response = self.client.get(reverse('inicio'))

        self.assertContains(response, '$175.000')
        self.assertContains(response, 'Últimas 3 unidades')
        self.assertContains(
            response,
            '/static/usuarios/images/florescali/1029.webp',
        )

    def test_catalogo_publico_oculta_las_flores_de_demo(self):
        slugs = (
            'rosa-blanca',
            'rosa-amarilla',
            'rosa-rosada',
            'clavel-rojo',
            'clavel-blanco',
            'mini-clavel-surtido',
            'crisantemo-blanco',
            'crisantemo-pompon-amarillo',
            'hortensia-azul',
            'hortensia-rosada',
            'astromelia-surtida',
            'astromelia-blanca',
            'gerbera-naranja',
            'gerbera-fucsia',
            'lirio-oriental-blanco',
            'lirio-asiatico-amarillo',
            'orquidea-cattleya',
            'orquidea-cymbidium',
            'girasol',
            'heliconia-rostrata',
        )
        self.assertEqual(
            Flor.objects.filter(slug__in=slugs, activo=False).count(),
            19,
        )

        response = self.client.get(reverse('catalogo'))

        self.assertContains(response, 'Bouquet de hortensias y lirios')
        self.assertNotContains(response, 'Astromelia Surtida')

    def test_detalle_producto_no_muestra_aviso_de_inventario_no_disponible(self):
        response = self.client.get(
            reverse('detalle_producto', kwargs={'slug': 'rosa-roja'})
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'no tiene inventario disponible')
        self.assertContains(response, 'Precio de referencia')

    def test_busqueda_parcial_sin_distinguir_mayusculas_ni_tildes_y_filtro_de_categoria(self):
        response = self.client.get(reverse('catalogo'), {'q': 'Roja'})
        self.assertContains(response, 'Rosa Roja')
        self.assertEqual(
            [producto['slug'] for producto in response.context['productos']],
            ['rosa-roja'],
        )

        response = self.client.get(reverse('catalogo'), {'q': 'Ros'})
        self.assertContains(response, 'Rosa Roja')
        self.assertEqual(
            {producto['slug'] for producto in response.context['productos']},
            {
                'rosas-lirios',
                'rosas-hortensias-azules',
                'rosas-girasoles',
                'ramo-mini-ternura',
                'cofre-rosas-chocolates',
                'hortensias-rosas-chocolates',
                'rosa-roja',
                'rosa',
            },
        )

        response = self.client.get(reverse('catalogo'), {'q': 'orquidea'})
        self.assertContains(response, 'Orquídea Blanca')

        response = self.client.get(
            reverse('catalogo'),
            {'q': 'Ros', 'categoria': 'Lirios'},
        )
        self.assertContains(response, 'No encontramos flores que coincidan con esos filtros')
        self.assertEqual(response.context['resultados_count'], 0)

        response = self.client.get(reverse('catalogo'), {'categoria': 'Tulipanes'})
        self.assertContains(response, 'Ramo de Tulipanes')
        self.assertEqual(
            [producto['slug'] for producto in response.context['productos']],
            ['ramo-tulipanes'],
        )

    def test_detalle_y_carrito_permiten_agregar_editar_y_quitar(self):
        detalle_url = reverse('detalle_producto', kwargs={'slug': 'rosa-roja'})
        self.assertEqual(self.client.get(detalle_url).status_code, 200)

        agregar_url = reverse('agregar_al_carrito', kwargs={'slug': 'rosa-roja'})
        self.assertEqual(self.client.get(agregar_url).status_code, 405)
        response = self.client.post(agregar_url, {'cantidad': '2'})
        self.assertRedirects(response, reverse('carrito'))
        self.assertContains(self.client.get(reverse('carrito')), '$24.000')

        actualizar_url = reverse('actualizar_carrito', kwargs={'slug': 'rosa-roja'})
        response = self.client.post(
            actualizar_url,
            {'cantidad': '0'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.client.session['carrito']['rosa-roja'], 2)

        response = self.client.post(
            actualizar_url,
            {'cantidad': '3'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                'ok': True,
                'cantidad': 3,
                'subtotal': '$36.000',
                'total': '$36.000',
            },
        )
        self.assertEqual(self.client.session['carrito']['rosa-roja'], 3)
        self.assertContains(self.client.get(reverse('carrito')), '$36.000')
        carrito_response = self.client.get(reverse('carrito'))
        self.assertContains(carrito_response, 'data-cart-quantity-form')
        self.assertContains(carrito_response, 'data-cart-total')
        self.assertContains(carrito_response, 'cart-quantity.js')
        self.assertNotContains(carrito_response, '>Actualizar</button>')
        self.client.post(
            reverse('quitar_del_carrito', kwargs={'slug': 'rosa-roja'})
        )
        self.assertContains(self.client.get(reverse('carrito')), 'Tu carrito está vacío')

    def test_carrito_presenta_resumen_producto_y_controles(self):
        self.client.post(
            reverse('agregar_al_carrito', kwargs={'slug': 'rosa-roja'}),
            {'cantidad': '2'},
        )

        response = self.client.get(reverse('carrito'))

        self.assertContains(response, 'cart-layout')
        self.assertContains(response, 'Rosas')
        self.assertContains(response, 'Precio unitario')
        self.assertContains(response, 'Subtotal')
        self.assertContains(response, 'Total de referencia')
        self.assertContains(response, 'cart-summary-actions')
        self.assertContains(response, 'Seguir comprando')

    def test_checkout_usa_la_cantidad_guardada_automaticamente_en_el_carrito(self):
        usuario = self._login_como()
        self.client.post(
            reverse('agregar_al_carrito', kwargs={'slug': 'rosa-roja'}),
            {'cantidad': '2'},
        )
        response = self.client.post(
            reverse('actualizar_carrito', kwargs={'slug': 'rosa-roja'}),
            {'cantidad': '10'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['total'], '$120.000')

        response = self.client.post(
            reverse('finalizar_pedido'),
            self._datos_entrega(),
        )

        solicitud = SolicitudPedido.objects.get(usuario=usuario)
        detalle = solicitud.productos.get(producto_slug='rosa-roja')
        self.assertEqual(detalle.cantidad, 10)
        self.assertEqual(solicitud.total_referencia, 120000)
        self.assertRedirects(
            response,
            reverse('confirmacion_pedido', kwargs={'solicitud_id': solicitud.pk}),
        )

    def test_carrito_rechaza_cantidad_no_entera_o_no_positiva(self):
        response = self.client.post(
            reverse('agregar_al_carrito', kwargs={'slug': 'rosa-roja'}),
            {'cantidad': '0'},
        )
        self.assertRedirects(
            response,
            reverse('detalle_producto', kwargs={'slug': 'rosa-roja'}),
        )
        response = self.client.post(
            reverse('agregar_al_carrito', kwargs={'slug': 'rosa-roja'}),
            {'cantidad': '1.5'},
        )
        self.assertRedirects(
            response,
            reverse('detalle_producto', kwargs={'slug': 'rosa-roja'}),
        )
        self.assertNotIn('carrito', self.client.session)

    def test_cerrar_sesion_requiere_post_e_invalida_la_sesion(self):
        self._login_como()
        logout_url = reverse('logout')
        response = self.client.get(logout_url)
        self.assertRedirects(response, reverse('inicio'))
        self.assertIn('usuario_id', self.client.session)
        response = self.client.post(logout_url)
        self.assertRedirects(response, reverse('login'))
        self.assertNotIn('usuario_id', self.client.session)

    def test_cliente_no_puede_entrar_a_rutas_de_administracion(self):
        self._login_como(tipo='Usuario')

        for name, kwargs in (
            ('panel_admin', {}),
            ('inventario', {}),
            ('crear_flor', {}),
        ):
            with self.subTest(route=name):
                self.assertEqual(
                    self.client.get(reverse(name, kwargs=kwargs)).status_code,
                    403,
                )

    def test_solo_clientes_pueden_editar_su_perfil_personal(self):
        admin = self._login_como(tipo='Administrador')
        response = self.client.post(
            reverse('mi_perfil'),
            {'nombre': 'Nombre cambiado', 'direccion': 'Nueva dirección'},
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.get(reverse('mi_perfil')).status_code, 403)
        self.assertEqual(
            self.client.get(reverse('editar_mi_perfil')).status_code,
            403,
        )
        admin.refresh_from_db()
        self.assertEqual(admin.nombre, 'Ana')
        self.assertEqual(admin.direccion, '')

        self.client.get(reverse('logout'))
        self._login_como(tipo='Usuario')
        self.assertEqual(self.client.get(reverse('mi_perfil')).status_code, 200)
        self.assertEqual(self.client.get(reverse('editar_mi_perfil')).status_code, 200)

    def test_paginas_y_acciones_de_administracion(self):
        self._login_como(tipo='Admin')
        inactivo = Usuario.objects.create(
            nombre='Inactivo', correo='inactivo@flores.com',
            contrasena='legacy', tipo='Usuario', activo=False,
        )
        for name in (
            'buscar_usuario',
            'activar_usuario',
            'inactivar_usuario',
        ):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200)

        response = self.client.get('/actualizar_usuario/')
        self.assertEqual(response.status_code, 404)

        self.client.post(
            reverse('activar_usuario'),
            {'id': inactivo.pk},
        )
        inactivo.refresh_from_db()
        self.assertTrue(inactivo.activo)
        self.client.post(
            reverse('inactivar_usuario'),
            {'id': inactivo.pk},
        )
        inactivo.refresh_from_db()
        self.assertFalse(inactivo.activo)


class InventarioRoutesTest(TestCase):
    def setUp(self):
        Flor.objects.filter(
            slug__in=(
                'rosa-roja',
                'ramo-tulipanes',
                'orquidea-blanca',
                'lirio-del-valle',
                'rosa-blanca',
                'rosa-amarilla',
                'rosa-rosada',
                'clavel-rojo',
                'clavel-blanco',
                'mini-clavel-surtido',
                'crisantemo-blanco',
                'crisantemo-pompon-amarillo',
                'hortensia-azul',
                'hortensia-rosada',
                'astromelia-surtida',
                'astromelia-blanca',
                'gerbera-naranja',
                'gerbera-fucsia',
                'lirio-oriental-blanco',
                'lirio-asiatico-amarillo',
                'orquidea-cattleya',
                'orquidea-cymbidium',
                'girasol',
                'heliconia-rostrata',
            )
        ).update(activo=True, cantidad=0)
        self.admin = Usuario.objects.create(
            nombre='Admin',
            correo='admin@flores.com',
            contrasena='legacy',
            tipo='Administrador',
        )
        session = self.client.session
        session['usuario_id'] = self.admin.pk
        session['usuario_tipo'] = self.admin.tipo
        session.save()

    def _crear_flor(self, **overrides):
        datos = {
            'nombre': 'Peonía Coral',
            'categoria': 'Peonías',
            'descripcion': 'Flores frescas para celebrar momentos especiales.',
            'precio': '18.500',
            'cantidad': '12',
            'imagen_url': '',
            'imagen_credito': '',
            'imagen_fuente': '',
        }
        datos.update(overrides)
        return datos

    def test_arreglos_del_catalogo_estan_en_inventario_con_cinco_unidades(self):
        slugs = [producto['slug'] for producto in PRODUCTOS_FLORES_CALI]
        flores = Flor.objects.filter(slug__in=slugs, activo=True)

        self.assertEqual(flores.count(), len(PRODUCTOS_FLORES_CALI))
        self.assertEqual(flores.filter(cantidad=5).count(), len(PRODUCTOS_FLORES_CALI))

        response = self.client.get(
            reverse('inventario'),
            {'q': 'Cofre de rosas y chocolates'},
        )

        self.assertContains(response, 'Cofre de rosas y chocolates')
        self.assertContains(response, '5 · Bajo')
        self.assertContains(
            response,
            '/static/usuarios/images/florescali/1022.webp',
        )

    def test_catalogo_existente_se_importa_con_stock_cero_hasta_que_se_registre(self):
        flor = Flor.objects.get(slug='rosa-roja')
        self.assertEqual(flor.cantidad, 0)
        response = self.client.get(reverse('catalogo'))
        self.assertContains(response, 'Agotada')
        self.assertContains(response, 'Rosa Roja')

    def test_catalogo_incluye_20_flores_colombianas_con_stock_pendiente(self):
        slugs = (
            'rosa-blanca',
            'rosa-amarilla',
            'rosa-rosada',
            'clavel-rojo',
            'clavel-blanco',
            'mini-clavel-surtido',
            'crisantemo-blanco',
            'crisantemo-pompon-amarillo',
            'hortensia-azul',
            'hortensia-rosada',
            'astromelia-surtida',
            'astromelia-blanca',
            'gerbera-naranja',
            'gerbera-fucsia',
            'lirio-oriental-blanco',
            'lirio-asiatico-amarillo',
            'orquidea-cattleya',
            'orquidea-cymbidium',
            'girasol',
            'heliconia-rostrata',
        )
        flores = Flor.objects.filter(slug__in=slugs, activo=True)

        self.assertEqual(flores.count(), 20)
        self.assertEqual(flores.filter(cantidad=0).count(), 20)
        self.assertEqual(
            len(set(flores.values_list('imagen_url', flat=True))),
            20,
        )
        self.assertEqual(flores.exclude(imagen_credito='').count(), 20)
        self.assertEqual(flores.exclude(imagen_fuente='').count(), 20)
        response = self.client.get(reverse('catalogo'))
        self.assertEqual(response.content.count(b'class="image-credit"'), 21)
        self.assertContains(response, 'Rosa Blanca')
        self.assertContains(response, 'Clavel Rojo')
        self.assertContains(response, 'Astromelia Surtida')
        self.assertContains(response, 'Heliconia Rostrata')
        self.assertContains(response, 'Agotada')

    def test_inventario_requiere_sesion_de_administrador(self):
        guest_client = Client()
        self.assertRedirects(
            guest_client.get(reverse('inventario')),
            reverse('login'),
        )
        self.assertRedirects(
            guest_client.post(reverse('inventario'), {}),
            reverse('login'),
        )

        usuario = Usuario.objects.create(
            nombre='Cliente',
            correo='cliente@flores.com',
            contrasena='legacy',
            tipo='Usuario',
        )
        normal_client = Client()
        session = normal_client.session
        session['usuario_id'] = usuario.pk
        session.save()
        self.assertEqual(normal_client.get(reverse('inventario')).status_code, 403)
        self.assertEqual(normal_client.post(reverse('inventario'), {}).status_code, 403)
        self.assertEqual(
            normal_client.post(reverse('crear_flor'), self._crear_flor()).status_code,
            403,
        )

    def test_hu005_consulta_inventario_y_busca_por_nombre_o_categoria(self):
        Flor.objects.create(
            nombre='Peonía Coral',
            categoria='Peonías',
            descripcion='Flor de temporada.',
            precio='18500.00',
            cantidad=12,
        )
        response = self.client.get(reverse('inventario'), {'q': 'Peonía'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Peonía Coral')
        self.assertContains(response, '12 · Disponible')

        response = self.client.get(reverse('inventario'), {'q': 'Girasol'})
        self.assertContains(response, 'Girasol')
        self.assertNotContains(response, 'Peonía Coral')

        response = self.client.get(reverse('inventario'), {'q': 'Peonías'})
        self.assertContains(response, 'Peonía Coral')
        self.assertNotContains(response, 'Girasol')

    def _datos_stock_pagina(self, response, cantidades=None):
        filas = response.context['filas_inventario']
        cantidades = cantidades or {}
        datos = {
            'stocks-TOTAL_FORMS': str(len(filas)),
            'stocks-INITIAL_FORMS': str(len(filas)),
            'stocks-MIN_NUM_FORMS': '0',
            'stocks-MAX_NUM_FORMS': '20',
        }
        for indice, fila in enumerate(filas):
            flor = fila['flor']
            datos[f'stocks-{indice}-flor_id'] = str(flor.pk)
            datos[f'stocks-{indice}-cantidad'] = str(
                cantidades.get(flor.pk, flor.cantidad)
            )
        return datos

    def test_inventario_guarda_juntas_todas_las_existencias_de_la_pagina(self):
        response = self.client.get(reverse('inventario'))
        self.assertContains(response, 'Guardar existencias')
        self.assertNotContains(response, 'Guardar stock')
        self.assertContains(response, 'form="bulk-stock-form"')
        filas = response.context['filas_inventario']
        self.assertEqual(len(filas), 20)
        cantidades = {
            fila['flor'].pk: indice + 1
            for indice, fila in enumerate(filas)
        }

        response = self.client.post(
            reverse('inventario'),
            self._datos_stock_pagina(response, cantidades),
        )

        self.assertRedirects(response, reverse('inventario'))
        self.assertEqual(
            Flor.objects.filter(pk__in=cantidades, cantidad__gt=0).count(),
            20,
        )
        for flor_id, cantidad in cantidades.items():
            self.assertEqual(Flor.objects.get(pk=flor_id).cantidad, cantidad)

    def test_inventario_no_guarda_ningun_stock_si_una_cantidad_es_invalida(self):
        response = self.client.get(reverse('inventario'))
        filas = response.context['filas_inventario']
        primera = filas[0]['flor']
        segunda = filas[1]['flor']
        cantidades_originales = {
            primera.pk: primera.cantidad,
            segunda.pk: segunda.cantidad,
        }
        datos = self._datos_stock_pagina(
            response,
            {primera.pk: 25, segunda.pk: 'cantidad-invalida'},
        )

        response = self.client.post(reverse('inventario'), datos)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Ingresa una cantidad entera entre 0 y 2.147.483.647.')
        primera.refresh_from_db()
        segunda.refresh_from_db()
        self.assertEqual(primera.cantidad, cantidades_originales[primera.pk])
        self.assertEqual(segunda.cantidad, cantidades_originales[segunda.pk])

    def test_guardado_masivo_rechaza_ids_de_flores_alterados(self):
        response = self.client.get(reverse('inventario'))
        datos = self._datos_stock_pagina(response)
        ids_visibles = {
            fila['flor'].pk for fila in response.context['filas_inventario']
        }
        flor_fuera_de_pagina = Flor.objects.filter(activo=True).exclude(
            pk__in=ids_visibles
        ).first()
        datos['stocks-0-flor_id'] = str(flor_fuera_de_pagina.pk)
        flor = response.context['filas_inventario'][0]['flor']
        cantidad_original = flor.cantidad

        response = self.client.post(reverse('inventario'), datos)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'La lista de productos cambió')
        flor.refresh_from_db()
        self.assertEqual(flor.cantidad, cantidad_original)

    def test_hu006_agrega_flor_y_la_publica_en_el_catalogo(self):
        response = self.client.post(reverse('crear_flor'), self._crear_flor())
        self.assertRedirects(response, reverse('inventario'))

        flor = Flor.objects.get(nombre='Peonía Coral')
        self.assertEqual(flor.slug, 'peonia-coral')
        self.assertEqual(flor.cantidad, 12)
        self.assertContains(self.client.get(reverse('catalogo')), 'Peonía Coral')
        self.assertEqual(
            self.client.get(reverse('detalle_producto', kwargs={'slug': flor.slug})).status_code,
            200,
        )

    def test_precio_se_ingresa_en_pesos_colombianos_sin_decimales(self):
        response = self.client.get(reverse('crear_flor'))
        self.assertContains(response, 'Precio (COP)')
        self.assertContains(response, 'placeholder="Ej. 12.000"')

        response = self.client.post(reverse('crear_flor'), self._crear_flor())
        self.assertRedirects(response, reverse('inventario'))
        flor = Flor.objects.get(nombre='Peonía Coral')
        self.assertEqual(flor.precio, Decimal('18500.00'))

        response = self.client.get(
            reverse('editar_flor', kwargs={'flor_id': flor.pk})
        )
        self.assertContains(response, 'value="18.500"')

        response = self.client.post(
            reverse('crear_flor'),
            self._crear_flor(nombre='Rosa de prueba', precio='18.500,50'),
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Ingresa un precio en pesos enteros')
        self.assertFalse(Flor.objects.filter(nombre='Rosa de prueba').exists())

    def test_formulario_rechaza_nombre_duplicado_y_datos_invalidos(self):
        Flor.objects.create(
            nombre='Peonía Coral',
            categoria='Peonías',
            descripcion='Flor de temporada.',
            precio='18500.00',
            cantidad=12,
        )
        response = self.client.post(reverse('crear_flor'), self._crear_flor())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Ya existe una flor activa con ese nombre')

        response = self.client.post(
            reverse('crear_flor'),
            self._crear_flor(nombre='Rosa blanca', cantidad='-1', precio='0'),
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Flor.objects.filter(nombre='Rosa blanca').exists())

    def test_hu007_edita_datos_y_existencias_sin_cambiar_el_enlace(self):
        flor = Flor.objects.create(
            nombre='Peonía Coral',
            categoria='Peonías',
            descripcion='Flor de temporada.',
            precio='18500.00',
            cantidad=12,
        )
        slug_original = flor.slug
        response = self.client.post(
            reverse('actualizar_cantidad_flor', kwargs={'flor_id': flor.pk}),
            {'cantidad': '7'},
        )
        self.assertRedirects(response, reverse('inventario'))
        flor.refresh_from_db()
        self.assertEqual(flor.cantidad, 7)

        response = self.client.post(
            reverse('editar_flor', kwargs={'flor_id': flor.pk}),
            self._crear_flor(
                nombre='Peonía de jardín',
                categoria='Peonías especiales',
                precio='22.000',
            ),
        )
        self.assertRedirects(response, reverse('inventario'))
        flor.refresh_from_db()
        self.assertEqual(flor.nombre, 'Peonía de jardín')
        self.assertEqual(flor.slug, slug_original)
        self.assertEqual(flor.cantidad, 7)
        self.assertEqual(str(flor.precio), '22000.00')

    def test_hu008_archiva_por_post_y_permite_restaurar(self):
        flor = Flor.objects.create(
            nombre='Peonía Coral',
            categoria='Peonías',
            descripcion='Flor de temporada.',
            precio='18500.00',
            cantidad=12,
        )
        delete_url = reverse('eliminar_flor', kwargs={'flor_id': flor.pk})
        self.assertEqual(self.client.get(delete_url).status_code, 405)
        response = self.client.post(delete_url)
        self.assertRedirects(response, reverse('inventario'))
        flor.refresh_from_db()
        self.assertFalse(flor.activo)
        self.assertNotContains(self.client.get(reverse('catalogo')), 'Peonía Coral')
        self.assertContains(
            self.client.get(reverse('inventario'), {'estado': 'archivadas'}),
            'Peonía Coral',
        )

        response = self.client.post(
            reverse('restaurar_flor', kwargs={'flor_id': flor.pk})
        )
        self.assertRedirects(response, reverse('inventario'))
        flor.refresh_from_db()
        self.assertTrue(flor.activo)

    def test_catalogo_y_carrito_respetan_existencias(self):
        flor = Flor.objects.create(
            nombre='Peonía Coral',
            categoria='Peonías',
            descripcion='Flor de temporada.',
            precio='18500.00',
            cantidad=2,
        )
        add_url = reverse('agregar_al_carrito', kwargs={'slug': flor.slug})
        response = self.client.post(add_url, {'cantidad': '3'})
        self.assertRedirects(
            response,
            reverse('detalle_producto', kwargs={'slug': flor.slug}),
        )
        self.assertNotIn('carrito', self.client.session)

        self.client.post(add_url, {'cantidad': '2'})
        cart_response = self.client.get(reverse('carrito'))
        self.assertContains(cart_response, 'Existencias registradas: 2')
        self.assertContains(cart_response, 'max="2"')

        update_response = self.client.post(
            reverse('actualizar_carrito', kwargs={'slug': flor.slug}),
            {'cantidad': '3'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(update_response.status_code, 400)
        self.assertEqual(self.client.session['carrito'][flor.slug], 2)

    def test_checkout_guarda_el_precio_y_el_nombre_del_producto_del_inventario(self):
        flor = Flor.objects.create(
            nombre='Peonía Coral',
            categoria='Peonías',
            descripcion='Flor de temporada.',
            precio='18500.00',
            cantidad=3,
        )
        self.client.post(
            reverse('agregar_al_carrito', kwargs={'slug': flor.slug}),
            {'cantidad': '2'},
        )
        response = self.client.post(
            reverse('finalizar_pedido'),
            {
                'direccion': 'Calle 5 # 10-20, San Fernando',
                'codigo_postal': '760001',
                'ciudad': 'Cali',
                'comuna': '19',
                'detalles_domicilio': '',
                'acepta_uso_datos': 'on',
            },
        )
        self.assertEqual(response.status_code, 302)
        detalle = DetalleSolicitudPedido.objects.get(producto_slug=flor.slug)
        self.assertEqual(detalle.producto_nombre, 'Peonía Coral')
        self.assertEqual(detalle.precio_unitario_referencia, Decimal('18500.00'))

    def test_checkout_impide_enviar_solicitud_si_el_stock_bajo_despues_de_agregar(self):
        flor = Flor.objects.create(
            nombre='Peonía Coral',
            categoria='Peonías',
            descripcion='Flor de temporada.',
            precio='18500.00',
            cantidad=3,
        )
        self.client.post(
            reverse('agregar_al_carrito', kwargs={'slug': flor.slug}),
            {'cantidad': '3'},
        )
        Flor.objects.filter(pk=flor.pk).update(cantidad=2)

        response = self.client.post(
            reverse('finalizar_pedido'),
            {
                'direccion': 'Calle 5 # 10-20, San Fernando',
                'codigo_postal': '760001',
                'ciudad': 'Cali',
                'comuna': '19',
                'detalles_domicilio': '',
                'acepta_uso_datos': 'on',
            },
        )

        self.assertRedirects(response, reverse('carrito'))
        self.assertFalse(SolicitudPedido.objects.exists())

    def test_gestion_de_pedidos_requiere_administrador(self):
        guest_client = Client()
        list_url = reverse('admin_pedidos')
        detail_url = reverse('admin_detalle_pedido', kwargs={'solicitud_id': 1})
        self.assertRedirects(guest_client.get(list_url), reverse('login'))
        self.assertRedirects(guest_client.get(detail_url), reverse('login'))

        usuario = Usuario.objects.create(
            nombre='Cliente',
            correo='cliente@flores.com',
            contrasena='legacy',
            tipo='Usuario',
        )
        normal_client = Client()
        session = normal_client.session
        session['usuario_id'] = usuario.pk
        session.save()
        self.assertEqual(normal_client.get(list_url).status_code, 403)
        self.assertEqual(normal_client.get(detail_url).status_code, 403)

    def test_admin_consulta_detalle_y_actualiza_estado_del_pedido(self):
        solicitud = SolicitudPedido.objects.create(
            usuario=self.admin,
            direccion='Calle 5 # 10-20',
            codigo_postal='760001',
            ciudad='Cali',
            comuna='19',
            datos_autorizados=True,
            total_referencia=Decimal('24000.00'),
        )
        DetalleSolicitudPedido.objects.create(
            solicitud=solicitud,
            producto_slug='rosa-roja',
            producto_nombre='Rosa Roja',
            categoria='Rosas',
            cantidad=2,
            precio_unitario_referencia=Decimal('12000.00'),
        )

        list_response = self.client.get(reverse('admin_pedidos'))
        self.assertContains(list_response, 'Solicitud #{}'.format(solicitud.pk))
        self.assertContains(list_response, 'admin@flores.com')
        self.assertContains(list_response, 'Pendiente de revisión')

        detail_url = reverse(
            'admin_detalle_pedido',
            kwargs={'solicitud_id': solicitud.pk},
        )
        detail_response = self.client.get(detail_url)
        self.assertContains(detail_response, 'Calle 5 # 10-20')
        self.assertContains(detail_response, 'Rosa Roja × 2')
        self.assertContains(detail_response, '$24.000')

        invalid_response = self.client.post(detail_url, {'estado': 'desconocido'})
        self.assertEqual(invalid_response.status_code, 200)
        solicitud.refresh_from_db()
        self.assertEqual(solicitud.estado, SolicitudPedido.Estado.PENDIENTE)

        response = self.client.post(detail_url, {'estado': SolicitudPedido.Estado.CONTACTADO})
        self.assertRedirects(response, detail_url)
        solicitud.refresh_from_db()
        self.assertEqual(solicitud.estado, SolicitudPedido.Estado.CONTACTADO)

class DocumentoDIANWorkflowTest(TestCase):
    def setUp(self):
        self.flor, _ = Flor.objects.get_or_create(
            slug='rosa-roja',
            defaults={
                'nombre': 'Rosa Roja',
                'categoria': 'Rosas',
                'descripcion': 'Rosa roja de prueba.',
                'precio': Decimal('12000.00'),
                'cantidad': 10,
            },
        )
        self.flor.cantidad = 10
        self.flor.activo = True
        self.flor.save(update_fields=('cantidad', 'activo', 'actualizado_en'))
        self.admin = Usuario.objects.create(
            nombre='Admin',
            correo='admin@flores.com',
            contrasena='legacy',
            tipo='Administrador',
        )
        self.cliente = Usuario.objects.create(
            nombre='Cliente',
            correo='cliente@flores.com',
            contrasena='legacy',
            tipo='Usuario',
        )
        self.solicitud = SolicitudPedido.objects.create(
            usuario=self.cliente,
            direccion='Calle 5 # 10-20',
            codigo_postal='760001',
            ciudad='Cali',
            comuna='19',
            datos_autorizados=True,
            total_referencia=Decimal('24000.00'),
        )
        DetalleSolicitudPedido.objects.create(
            solicitud=self.solicitud,
            producto_slug='rosa-roja',
            producto_nombre='Rosa Roja',
            categoria='Rosas',
            cantidad=2,
            precio_unitario_referencia=Decimal('12000.00'),
        )

    def _login(self, client, usuario):
        session = client.session
        session['usuario_id'] = usuario.pk
        session.save()

    def test_admin_confirma_pago_manualmente_y_la_confirmacion_es_idempotente(self):
        self._login(self.client, self.admin)
        url = reverse(
            'confirmar_pago_pedido',
            kwargs={'solicitud_id': self.solicitud.pk},
        )

        response = self.client.post(url)
        self.assertRedirects(
            response,
            reverse(
                'admin_detalle_pedido',
                kwargs={'solicitud_id': self.solicitud.pk},
            ),
        )
        self.solicitud.refresh_from_db()
        self.assertIsNone(self.solicitud.pago_confirmado_en)

        response = self.client.post(url, {'confirmo_pago': 'on'})

        self.assertRedirects(
            response,
            reverse(
                'admin_detalle_pedido',
                kwargs={'solicitud_id': self.solicitud.pk},
            ),
        )
        self.solicitud.refresh_from_db()
        fecha_confirmacion = self.solicitud.pago_confirmado_en
        self.assertIsNotNone(fecha_confirmacion)
        self.assertEqual(self.solicitud.pago_confirmado_por, self.admin)
        self.assertTrue(self.solicitud.inventario_descontado)
        self.flor.refresh_from_db()
        self.assertEqual(self.flor.cantidad, 8)

        self.client.post(url, {'confirmo_pago': 'on'})
        self.solicitud.refresh_from_db()
        self.assertEqual(self.solicitud.pago_confirmado_en, fecha_confirmacion)
        self.flor.refresh_from_db()
        self.assertEqual(self.flor.cantidad, 8)

    def test_admin_no_puede_editar_datos_de_entrega(self):
        self._login(self.client, self.admin)
        detail_url = reverse(
            'admin_detalle_pedido',
            kwargs={'solicitud_id': self.solicitud.pk},
        )
        response = self.client.get(detail_url)
        self.assertNotContains(response, 'order-address-edit-form')

        response = self.client.post(
            detail_url,
            {
                'accion': 'actualizar_direccion',
                'direccion': 'Cra. 6 Nte. #51N76',
                'url_ruta_google_maps': (
                    'https://www.google.com/maps/dir/Origin/Destination/'
                    '@3.45,-76.53,15z/data=!3m1!4b1?entry=ttu'
                ),
                'confirmar_actualizacion': 'on',
            },
            follow=True,
        )
        self.assertContains(response, 'Solo el cliente puede cambiar')
        self.solicitud.refresh_from_db()
        self.assertEqual(self.solicitud.direccion, 'Calle 5 # 10-20')
        self.assertEqual(self.solicitud.url_ruta_google_maps, '')
        self.assertEqual(self.solicitud.comuna, '19')
        self.assertEqual(self.solicitud.ciudad, 'Cali')
        self.assertEqual(self.solicitud.codigo_postal, '760001')
        self.assertIsNone(self.solicitud.pago_confirmado_en)

        solicitud_admin = SolicitudPedido.objects.create(
            usuario=self.admin,
            direccion='Calle 5 # 10-20',
            codigo_postal='760001',
            ciudad='Cali',
            comuna='19',
            datos_autorizados=True,
            total_referencia=Decimal('24000.00'),
        )
        self.assertEqual(
            self.client.post(
                reverse(
                    'confirmacion_pedido',
                    kwargs={'solicitud_id': solicitud_admin.pk},
                ),
                {'direccion': 'Otra dirección'},
            ).status_code,
            403,
        )

    def test_cliente_actualiza_datos_de_entrega_antes_del_despacho(self):
        self._login(self.client, self.cliente)
        detail_url = reverse(
            'confirmacion_pedido',
            kwargs={'solicitud_id': self.solicitud.pk},
        )
        response = self.client.get(detail_url)
        self.assertContains(response, 'order-address-edit-form')

        update_data = {
            'direccion': 'Carrera 6 Norte #51n76',
            'codigo_postal': '700003',
            'ciudad': 'Cali',
            'comuna': '4',
            'detalles_domicilio': 'Casa 12',
            'url_ruta_google_maps': (
                'https://www.google.com/maps/dir/Origin/Destination/'
                '@3.45,-76.53,15z/data=!3m1!4b1?entry=ttu'
            ),
            'acepta_uso_datos': 'on',
            'confirmar_actualizacion': 'on',
        }
        invalid_response = self.client.post(
            detail_url,
            {
                **update_data,
                'url_ruta_google_maps': 'https://example.com/maps/dir/Destination',
            },
        )
        self.assertEqual(invalid_response.status_code, 200)
        self.solicitud.refresh_from_db()
        self.assertEqual(self.solicitud.direccion, 'Calle 5 # 10-20')

        response = self.client.post(
            detail_url,
            update_data,
        )
        self.assertRedirects(response, detail_url)
        self.solicitud.refresh_from_db()
        self.assertEqual(self.solicitud.direccion, 'Carrera 6 Norte #51n76')
        self.assertEqual(self.solicitud.codigo_postal, '700003')
        self.assertEqual(self.solicitud.comuna, '4')
        self.assertEqual(self.solicitud.detalles_domicilio, 'Casa 12')
        self.assertEqual(
            self.solicitud.url_ruta_google_maps,
            update_data['url_ruta_google_maps'],
        )
        self.assertTrue(self.solicitud.datos_autorizados)

        self.solicitud.estado = SolicitudPedido.Estado.DESPACHADO
        self.solicitud.save(update_fields=('estado',))
        locked_response = self.client.post(
            detail_url,
            {**update_data, 'direccion': 'Otra dirección'},
            follow=True,
        )
        self.assertContains(
            locked_response,
            'Los datos de entrega ya no se pueden cambiar después del despacho.',
        )
        self.solicitud.refresh_from_db()
        self.assertEqual(self.solicitud.direccion, 'Carrera 6 Norte #51n76')
        route_response = self.client.get(
            reverse('ruta_entrega', kwargs={'solicitud_id': self.solicitud.pk})
        )
        self.assertEqual(route_response.status_code, 200)
        self.assertEqual(
            route_response.json()['directions_url'],
            update_data['url_ruta_google_maps'],
        )
        dispatched_page = self.client.get(detail_url)
        self.assertContains(dispatched_page, 'Abrir ruta y tiempo estimado en Google Maps')
        self.assertNotContains(dispatched_page, 'order-address-edit-form')

    def test_cliente_no_puede_actualizar_entrega_de_otro_cliente(self):
        otro_cliente = Usuario.objects.create(
            nombre='Otro cliente',
            correo='otro-cliente@flores.com',
            contrasena='legacy',
            tipo='Usuario',
        )
        self._login(self.client, otro_cliente)

        response = self.client.post(
            reverse(
                'confirmacion_pedido',
                kwargs={'solicitud_id': self.solicitud.pk},
            ),
            {'direccion': 'Otra dirección'},
        )

        self.assertEqual(response.status_code, 404)
        self.solicitud.refresh_from_db()
        self.assertEqual(self.solicitud.direccion, 'Calle 5 # 10-20')

    def test_pago_no_se_confirma_si_el_inventario_no_alcanza(self):
        self._login(self.client, self.admin)
        self.flor.cantidad = 1
        self.flor.save(update_fields=('cantidad', 'actualizado_en'))
        url = reverse(
            'confirmar_pago_pedido',
            kwargs={'solicitud_id': self.solicitud.pk},
        )

        response = self.client.post(url, {'confirmo_pago': 'on'}, follow=True)

        self.solicitud.refresh_from_db()
        self.flor.refresh_from_db()
        self.assertIsNone(self.solicitud.pago_confirmado_en)
        self.assertFalse(self.solicitud.inventario_descontado)
        self.assertEqual(self.flor.cantidad, 1)
        self.assertContains(response, 'No se confirmó el pago ni se descontó el inventario')

    def test_cancelar_antes_del_despacho_repone_el_inventario(self):
        self._login(self.client, self.admin)
        self.solicitud.estado = SolicitudPedido.Estado.CONTACTADO
        self.solicitud.save(update_fields=('estado',))
        self.client.post(
            reverse(
                'confirmar_pago_pedido',
                kwargs={'solicitud_id': self.solicitud.pk},
            ),
            {'confirmo_pago': 'on'},
        )
        self.flor.refresh_from_db()
        self.assertEqual(self.flor.cantidad, 8)

        response = self.client.post(
            reverse(
                'admin_detalle_pedido',
                kwargs={'solicitud_id': self.solicitud.pk},
            ),
            {'estado': SolicitudPedido.Estado.CANCELADO},
            follow=True,
        )

        self.solicitud.refresh_from_db()
        self.flor.refresh_from_db()
        self.assertEqual(self.solicitud.estado, SolicitudPedido.Estado.CANCELADO)
        self.assertFalse(self.solicitud.inventario_descontado)
        self.assertEqual(self.flor.cantidad, 10)
        self.assertContains(response, 'gestiona el reembolso por fuera del sitio')

    def test_no_se_puede_despachar_sin_pago_confirmado(self):
        self._login(self.client, self.admin)
        self.solicitud.estado = SolicitudPedido.Estado.CONTACTADO
        self.solicitud.save(update_fields=('estado',))

        response = self.client.post(
            reverse(
                'admin_detalle_pedido',
                kwargs={'solicitud_id': self.solicitud.pk},
            ),
            {'estado': SolicitudPedido.Estado.DESPACHADO},
            follow=True,
        )

        self.solicitud.refresh_from_db()
        self.assertEqual(self.solicitud.estado, SolicitudPedido.Estado.CONTACTADO)
        self.assertContains(response, 'Confirma el pago recibido antes de despachar')

    @override_settings(
        GOOGLE_MAPS_ORIGIN='Floristería, Cali, Colombia',
    )
    def test_cliente_consulta_ruta_solo_despues_del_despacho(self):
        self._login(self.client, self.cliente)
        self.solicitud.detalles_domicilio = 'Torre privada 502'
        self.solicitud.save(update_fields=('detalles_domicilio',))
        url = reverse('ruta_entrega', kwargs={'solicitud_id': self.solicitud.pk})

        unavailable = self.client.get(url)

        self.assertEqual(unavailable.status_code, 409)
        self.solicitud.estado = SolicitudPedido.Estado.DESPACHADO
        self.solicitud.save(update_fields=('estado',))
        page = self.client.get(
            reverse(
                'confirmacion_pedido',
                kwargs={'solicitud_id': self.solicitud.pk},
            )
        )
        self.assertContains(page, 'order-route-link')
        self.assertContains(page, 'El trayecto es aproximado')
        self.assertContains(page, 'no es seguimiento GPS en vivo')
        history = self.client.get(reverse('mis_pedidos'))
        self.assertContains(history, 'order-route-link')
        self.assertContains(history, 'Abrir ruta y tiempo estimado en Google Maps')

        response = self.client.get(url)

        self.assertEqual(response.status_code, 200)
        directions_url = response.json()['directions_url']
        parsed_url = urlparse(directions_url)
        query = parse_qs(parsed_url.query)
        self.assertEqual(parsed_url.scheme, 'https')
        self.assertEqual(parsed_url.netloc, 'www.google.com')
        self.assertEqual(query['origin'], ['Floristería, Cali, Colombia'])
        self.assertEqual(
            query['destination'],
            [
                'Calle 5 #10-20, Comuna 19, Cali, Valle del Cauca, '
                'Colombia, código postal 760001'
            ],
        )
        self.assertNotIn('Torre privada 502', query['destination'][0])
        self.assertEqual(query['travelmode'], ['driving'])

    def test_cliente_no_consulta_ruta_de_otro_usuario(self):
        otro_cliente = Usuario.objects.create(
            nombre='Otro cliente',
            correo='otro-cliente@flores.com',
            contrasena='legacy',
            tipo='Usuario',
        )
        self._login(self.client, otro_cliente)
        self.solicitud.estado = SolicitudPedido.Estado.DESPACHADO
        self.solicitud.save(update_fields=('estado',))

        response = self.client.get(
            reverse('ruta_entrega', kwargs={'solicitud_id': self.solicitud.pk})
        )

        self.assertEqual(response.status_code, 403)

    def _datos_documento(self, **overrides):
        return {
            'tipo': DocumentoDIAN.Tipo.FACTURA,
            'numero': 'FEV-1',
            'codigo_validacion': 'CUFE-DE-PRUEBA-1',
            'fecha_expedicion': '2026-12-21',
            'confirmo_validacion': 'on',
            **overrides,
        }

    def test_admin_registra_solo_documentos_ya_validados_y_cliente_consulta_la_referencia(self):
        self._login(self.client, self.admin)
        url = reverse(
            'registrar_documento_dian',
            kwargs={'solicitud_id': self.solicitud.pk},
        )
        page = self.client.get(url)
        self.assertContains(page, 'no crea ni valida facturas')

        invalid_response = self.client.post(
            url,
            self._datos_documento(confirmo_validacion=''),
        )
        self.assertEqual(invalid_response.status_code, 200)
        self.assertEqual(
            invalid_response.context['form'].errors['confirmo_validacion'],
            ['Confirma que el documento ya fue validado por la DIAN.'],
        )
        self.assertFalse(DocumentoDIAN.objects.exists())

        blocked_response = self.client.post(url, self._datos_documento())
        self.assertRedirects(
            blocked_response,
            reverse(
                'admin_detalle_pedido',
                kwargs={'solicitud_id': self.solicitud.pk},
            ),
        )
        self.assertFalse(DocumentoDIAN.objects.exists())

        self.client.post(
            reverse(
                'confirmar_pago_pedido',
                kwargs={'solicitud_id': self.solicitud.pk},
            ),
            {'confirmo_pago': 'on'},
        )
        response = self.client.post(url, self._datos_documento())

        self.assertRedirects(
            response,
            reverse(
                'admin_detalle_pedido',
                kwargs={'solicitud_id': self.solicitud.pk},
            ),
        )
        documento = DocumentoDIAN.objects.get()
        self.assertEqual(documento.registrado_por, self.admin)
        self.assertEqual(documento.solicitud, self.solicitud)

        client = Client()
        self._login(client, self.cliente)
        response = client.get(
            reverse(
                'confirmacion_pedido',
                kwargs={'solicitud_id': self.solicitud.pk},
            )
        )
        self.assertContains(response, 'CUFE-DE-PRUEBA-1')
        self.assertContains(
            response,
            'https://catalogo-vpfe.dian.gov.co/User/SearchDocument',
        )
        self.assertContains(response, 'Esta constancia no es una factura')

    def test_documento_validado_no_se_puede_registrar_dos_veces(self):
        self._login(self.client, self.admin)
        self.client.post(
            reverse(
                'confirmar_pago_pedido',
                kwargs={'solicitud_id': self.solicitud.pk},
            ),
            {'confirmo_pago': 'on'},
        )
        url = reverse(
            'registrar_documento_dian',
            kwargs={'solicitud_id': self.solicitud.pk},
        )
        self.client.post(url, self._datos_documento())

        response = self.client.post(url, self._datos_documento(numero='FEV-2'))

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['form'].errors)
        self.assertEqual(DocumentoDIAN.objects.count(), 1)

    def test_solo_un_administrador_puede_registrar_documento_dian(self):
        url = reverse(
            'registrar_documento_dian',
            kwargs={'solicitud_id': self.solicitud.pk},
        )
        self.assertRedirects(self.client.get(url), reverse('login'))

        client = Client()
        self._login(client, self.cliente)
        self.assertEqual(client.get(url).status_code, 403)
        self.assertEqual(
            client.post(url, self._datos_documento()).status_code,
            403,
        )
        self.assertFalse(DocumentoDIAN.objects.exists())

    def test_solo_un_administrador_puede_confirmar_pago(self):
        url = reverse(
            'confirmar_pago_pedido',
            kwargs={'solicitud_id': self.solicitud.pk},
        )
        self.assertRedirects(self.client.post(url), reverse('login'))

        client = Client()
        self._login(client, self.cliente)
        self.assertEqual(client.post(url).status_code, 403)
        self.solicitud.refresh_from_db()
        self.assertIsNone(self.solicitud.pago_confirmado_en)


class MapsDirectionsUrlTest(TestCase):
    def test_format_maps_delivery_destination_expands_colombian_address(self):
        for address in ('Cra. 6 Nte. #51N76', 'Carrera6n#51n76'):
            with self.subTest(address=address):
                destination = format_maps_delivery_destination(
                    address,
                    '4',
                    'Cali',
                    '700001',
                )

                self.assertEqual(
                    destination,
                    'Carrera 6 Norte #51N-76, Comuna 4, Cali, Valle del Cauca, '
                    'Colombia, código postal 700001',
                )

    def test_build_maps_directions_url_encodes_directions_without_api_key(self):
        directions_url = build_maps_directions_url(
            'Cali, Valle del Cauca, Colombia',
            'Calle 5 # 10-20, Comuna 19, Cali, 760001, Colombia',
        )

        parsed_url = urlparse(directions_url)
        query = parse_qs(parsed_url.query)
        self.assertEqual(parsed_url.scheme, 'https')
        self.assertEqual(parsed_url.netloc, 'www.google.com')
        self.assertEqual(parsed_url.path, '/maps/dir/')
        self.assertEqual(query['api'], ['1'])
        self.assertEqual(query['origin'], ['Cali, Valle del Cauca, Colombia'])
        self.assertEqual(
            query['destination'],
            ['Calle 5 # 10-20, Comuna 19, Cali, 760001, Colombia'],
        )
        self.assertEqual(query['travelmode'], ['driving'])
        self.assertNotIn('key=', directions_url)

    def test_validate_google_maps_directions_url_only_accepts_google_maps_routes(self):
        route_url = (
            'https://www.google.com/maps/dir/Origin/Destination/'
            '@3.45,-76.53,15z/data=!3m1!4b1?entry=ttu'
        )
        self.assertEqual(validate_google_maps_directions_url(route_url), route_url)

        with self.assertRaisesMessage(
            MapsDirectionsError,
            'Usa un enlace HTTPS de indicaciones de www.google.com/maps/dir/.',
        ):
            validate_google_maps_directions_url(
                'https://example.com/maps/dir/Destination'
            )

        with self.assertRaisesMessage(
            MapsDirectionsError,
            'Usa un enlace HTTPS de indicaciones de www.google.com/maps/dir/.',
        ):
            validate_google_maps_directions_url(
                'http://www.google.com/maps/dir/Destination'
            )

    def test_build_maps_directions_url_rejects_missing_origin_or_destination(self):
        with self.assertRaisesMessage(
            MapsDirectionsError,
            'Falta configurar el origen aproximado de la ruta.',
        ):
            build_maps_directions_url('', 'Destino')

        with self.assertRaisesMessage(
            MapsDirectionsError,
            'Falta la dirección de destino para la ruta.',
        ):
            build_maps_directions_url('Origen', ' ')


class RenderCatalogProductsTest(TestCase):
    def test_render_products_are_active_with_confirmed_inventory_and_visible(self):
        astromelia = Flor.objects.get(slug='astromelia-blanca')
        rosa = Flor.objects.get(slug='rosa')

        self.assertTrue(astromelia.activo)
        self.assertEqual(astromelia.nombre, 'Blanca Astromelia')
        self.assertEqual(astromelia.precio, Decimal('10000.00'))
        self.assertEqual(astromelia.cantidad, 10)
        self.assertEqual(rosa.categoria, 'Lirio')
        self.assertEqual(rosa.precio, Decimal('13000.00'))
        self.assertEqual(rosa.cantidad, 10)

        response = self.client.get(reverse('catalogo'))

        self.assertContains(response, 'Blanca Astromelia')
        self.assertContains(response, 'Rosa')
        self.assertContains(response, '$10.000')
        self.assertContains(response, '$13.000')


class CreateAdminCommandTest(TestCase):
    def test_create_admin_rechaza_sqlite_para_evitar_guardar_en_local(self):
        with self.assertRaisesMessage(CommandError, 'no es PostgreSQL'):
            call_command('create_admin')

        self.assertFalse(Usuario.objects.exists())

    def test_create_admin_guarda_hash_y_rol_administrador(self):
        with (
            patch(
                'usuarios.management.commands.create_admin.connection',
                SimpleNamespace(vendor='postgresql'),
            ),
            patch('builtins.input', side_effect=['Ana Admin', 'ana-admin@flores.com']),
            patch(
                'usuarios.management.commands.create_admin.getpass',
                side_effect=['RosasCali#Fuerte2026', 'RosasCali#Fuerte2026'],
            ),
        ):
            call_command('create_admin', stdout=StringIO())

        usuario = Usuario.objects.get(correo='ana-admin@flores.com')
        self.assertEqual(usuario.tipo, 'Administrador')
        self.assertTrue(usuario.activo)
        self.assertTrue(check_password('RosasCali#Fuerte2026', usuario.contrasena))

    def test_create_admin_puede_promover_una_cuenta_existente(self):
        usuario = Usuario.objects.create(
            nombre='Ana',
            correo='ana@flores.com',
            contrasena='legacy',
            tipo='Usuario',
            activo=False,
        )

        with (
            patch(
                'usuarios.management.commands.create_admin.connection',
                SimpleNamespace(vendor='postgresql'),
            ),
            patch(
                'builtins.input',
                side_effect=['Ana', 'ana@flores.com', 's'],
            ),
        ):
            call_command('create_admin', stdout=StringIO())

        usuario.refresh_from_db()
        self.assertEqual(usuario.tipo, 'Administrador')
        self.assertTrue(usuario.activo)
        self.assertEqual(usuario.contrasena, 'legacy')
