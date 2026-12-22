from django.db import migrations


PRODUCTOS_RENDER = (
    {
        'slug': 'astromelia-blanca',
        'nombre': 'Blanca Astromelia',
        'categoria': 'Astromelias',
        'descripcion': 'Astromelia blanca cultivada en Colombia, delicada y fácil de combinar.',
        'precio': '10000.00',
        'cantidad': 10,
        'imagen_url': 'https://upload.wikimedia.org/wikipedia/commons/1/10/Alstroemeria_in_a_flower_arrangement.jpg',
        'imagen_credito': 'Almapayokels · CC0 1.0',
        'imagen_fuente': 'https://commons.wikimedia.org/wiki/File:Alstroemeria_in_a_flower_arrangement.jpg',
        'activo': True,
    },
    {
        'slug': 'rosa',
        'nombre': 'Rosa',
        'categoria': 'Lirio',
        'descripcion': 'Pequeña flor',
        'precio': '13000.00',
        'cantidad': 10,
        'imagen_url': 'https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcSJzVxIijuh3KzpI5VxKNQQXThOYmRw1jO5lzcQSXUYvQ&s',
        'imagen_credito': 'Diego Delso CC BY-SA delso.photo',
        'imagen_fuente': 'https://es.wikipedia.org/wiki/Rosa',
        'activo': True,
    },
)


def sincronizar_productos_render(apps, schema_editor):
    Flor = apps.get_model('usuarios', 'Flor')
    flores = Flor.objects.using(schema_editor.connection.alias)
    for producto in PRODUCTOS_RENDER:
        flor, creada = flores.get_or_create(
            slug=producto['slug'],
            defaults=producto,
        )
        if not creada and not flor.activo:
            for campo, valor in producto.items():
                if campo != 'slug':
                    setattr(flor, campo, valor)
            flor.save(
                using=schema_editor.connection.alias,
                update_fields=(
                    'nombre',
                    'categoria',
                    'descripcion',
                    'precio',
                    'cantidad',
                    'imagen_url',
                    'imagen_credito',
                    'imagen_fuente',
                    'activo',
                    'actualizado_en',
                ),
            )


class Migration(migrations.Migration):

    dependencies = [
        ('usuarios', '0013_solicitudpedido_inventario_descontado_and_more'),
    ]

    operations = [
        migrations.RunPython(
            sincronizar_productos_render,
            migrations.RunPython.noop,
        ),
    ]
