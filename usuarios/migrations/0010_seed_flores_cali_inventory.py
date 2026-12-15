from django.db import migrations


ARREGLOS_FLORES_CALI = (
    {
        'slug': 'bouquet-hortensias-lirios',
        'nombre': 'Bouquet de hortensias y lirios',
        'categoria': 'Flores mixtas',
        'descripcion': 'Una composición colorida de hortensias, lirios, margaritas y rosas con follaje.',
        'precio': '150000.00',
    },
    {
        'slug': 'rosas-lirios',
        'nombre': 'Rosas y lirios',
        'categoria': 'Rosas y lirios',
        'descripcion': 'Rosas y lirios acompañados de follaje y chocolates en una presentación para regalar.',
        'precio': '120000.00',
    },
    {
        'slug': 'rosas-hortensias-azules',
        'nombre': 'Rosas con hortensias azules',
        'categoria': 'Rosas y hortensias',
        'descripcion': 'Doce rosas se combinan con hortensias azules y follaje en un bouquet decorativo.',
        'precio': '160000.00',
    },
    {
        'slug': 'rosas-girasoles',
        'nombre': 'Rosas y girasoles',
        'categoria': 'Rosas y girasoles',
        'descripcion': 'Un bouquet de 24 rosas y dos girasoles que mezcla tonos cálidos y violetas.',
        'precio': '200000.00',
    },
    {
        'slug': 'ramo-mini-ternura',
        'nombre': 'Ramo pequeño de rosas y girasol',
        'categoria': 'Rosas y girasoles',
        'descripcion': 'Un detalle compacto con dos rosas, un girasol y un pequeño peluche.',
        'precio': '80000.00',
    },
    {
        'slug': 'cilindro-floral-globos',
        'nombre': 'Cilindro floral con globos',
        'categoria': 'Flores mixtas',
        'descripcion': 'Hortensias, rosas y margaritas en una base cilíndrica con globos decorativos.',
        'precio': '260000.00',
    },
    {
        'slug': 'arreglo-cumpleanos',
        'nombre': 'Arreglo floral de cumpleaños',
        'categoria': 'Cumpleaños',
        'descripcion': 'Rosas, lirios y claveles en una composición alegre con globos de cumpleaños.',
        'precio': '230000.00',
    },
    {
        'slug': 'cofre-rosas-chocolates',
        'nombre': 'Cofre de rosas y chocolates',
        'categoria': 'Rosas y chocolates',
        'descripcion': 'Un cofre con 25 rosas, chocolates y detalles decorativos para obsequiar.',
        'precio': '420000.00',
    },
    {
        'slug': 'bouquet-graduacion',
        'nombre': 'Bouquet para graduación',
        'categoria': 'Graduación',
        'descripcion': 'Rosas y gerberas acompañadas de detalles alusivos a una graduación.',
        'precio': '220000.00',
    },
    {
        'slug': 'hortensias-rosas-chocolates',
        'nombre': 'Hortensias, rosas y chocolates',
        'categoria': 'Rosas y hortensias',
        'descripcion': 'Hortensias y seis rosas con follaje, chocolates y un globo pequeño.',
        'precio': '150000.00',
    },
)


def sincronizar_arreglos(apps, schema_editor):
    Flor = apps.get_model('usuarios', 'Flor')
    flores = Flor.objects.using(schema_editor.connection.alias)
    for arreglo in ARREGLOS_FLORES_CALI:
        flor, creada = flores.get_or_create(
            slug=arreglo['slug'],
            defaults={
                **arreglo,
                'cantidad': 5,
                'imagen_url': '',
                'imagen_credito': '',
                'imagen_fuente': '',
                'activo': True,
            },
        )
        if not creada and flor.cantidad != 5:
            flor.cantidad = 5
            flor.save(
                using=schema_editor.connection.alias,
                update_fields=('cantidad', 'actualizado_en'),
            )


class Migration(migrations.Migration):

    dependencies = [
        ('usuarios', '0009_hide_demo_catalogue'),
    ]

    operations = [
        migrations.RunPython(sincronizar_arreglos, migrations.RunPython.noop),
    ]
