from django.db import migrations


PRODUCTOS_DEMO = (
    ('rosa-roja', 'Rosa Roja'),
    ('ramo-tulipanes', 'Ramo de Tulipanes'),
    ('orquidea-blanca', 'Orquídea Blanca'),
    ('lirio-del-valle', 'Lirio del Valle'),
    ('rosa-blanca', 'Rosa Blanca'),
    ('rosa-amarilla', 'Rosa Amarilla'),
    ('rosa-rosada', 'Rosa Rosada'),
    ('clavel-rojo', 'Clavel Rojo'),
    ('clavel-blanco', 'Clavel Blanco'),
    ('mini-clavel-surtido', 'Mini Clavel Surtido'),
    ('crisantemo-blanco', 'Crisantemo Blanco'),
    ('crisantemo-pompon-amarillo', 'Crisantemo Pompón Amarillo'),
    ('hortensia-azul', 'Hortensia Azul'),
    ('hortensia-rosada', 'Hortensia Rosada'),
    ('astromelia-surtida', 'Astromelia Surtida'),
    ('astromelia-blanca', 'Astromelia Blanca'),
    ('gerbera-naranja', 'Gerbera Naranja'),
    ('gerbera-fucsia', 'Gerbera Fucsia'),
    ('lirio-oriental-blanco', 'Lirio Oriental Blanco'),
    ('lirio-asiatico-amarillo', 'Lirio Asiático Amarillo'),
    ('orquidea-cattleya', 'Orquídea Cattleya'),
    ('orquidea-cymbidium', 'Orquídea Cymbidium'),
    ('girasol', 'Girasol'),
    ('heliconia-rostrata', 'Heliconia Rostrata'),
)


def ocultar_productos_de_demostracion(apps, schema_editor):
    Flor = apps.get_model('usuarios', 'Flor')
    for slug, nombre in PRODUCTOS_DEMO:
        Flor.objects.filter(slug=slug, nombre=nombre, activo=True).update(activo=False)


class Migration(migrations.Migration):

    dependencies = [
        ('usuarios', '0008_flower_images_and_attribution'),
    ]

    operations = [
        migrations.RunPython(
            ocultar_productos_de_demostracion,
            migrations.RunPython.noop,
        ),
    ]
