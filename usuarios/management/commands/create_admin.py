from getpass import getpass

from django.contrib.auth.hashers import make_password
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email
from django.db import connection

from usuarios.models import Usuario


class Command(BaseCommand):
    help = 'Create or promote an application administrator in the configured PostgreSQL database.'

    def handle(self, *args, **options):
        if connection.vendor != 'postgresql':
            raise CommandError(
                'La conexión actual no es PostgreSQL. No se creó ningún administrador. '
                'Configura DATABASE_URL con la conexión de Supabase y vuelve a ejecutarlo.'
            )

        nombre = input('Nombre completo: ').strip()
        if not nombre or len(nombre) > 100:
            raise CommandError('El nombre es obligatorio y debe tener máximo 100 caracteres.')

        correo = input('Correo: ').strip().lower()
        try:
            validate_email(correo)
        except ValidationError as error:
            raise CommandError('Ingresa un correo válido.') from error

        usuario = Usuario.objects.filter(correo__iexact=correo).first()
        if usuario:
            if usuario.tipo in {'Admin', 'Administrador'} and usuario.activo:
                raise CommandError('Ya existe una cuenta activa de administrador con ese correo.')

            confirmacion = input(
                'Ya existe una cuenta con ese correo. ¿Promoverla y activarla como '
                'administrador? [s/N]: '
            ).strip().lower()
            if confirmacion not in {'s', 'si', 'sí'}:
                raise CommandError('No se realizaron cambios.')

            usuario.tipo = 'Administrador'
            usuario.activo = True
            usuario.save(update_fields=('tipo', 'activo'))
            self.stdout.write(self.style.SUCCESS(
                f'Cuenta promovida a administrador: {usuario.correo}'
            ))
            return

        contrasena = getpass('Contraseña: ')
        confirmacion = getpass('Confirma la contraseña: ')
        if not contrasena or contrasena != confirmacion:
            raise CommandError('Las contraseñas están vacías o no coinciden.')
        try:
            validate_password(contrasena)
        except ValidationError as error:
            raise CommandError('\n'.join(error.messages)) from error

        usuario = Usuario.objects.create(
            nombre=nombre,
            correo=correo,
            contrasena=make_password(contrasena),
            tipo='Administrador',
            activo=True,
        )
        self.stdout.write(self.style.SUCCESS(
            f'Administrador creado correctamente: {usuario.correo}'
        ))
