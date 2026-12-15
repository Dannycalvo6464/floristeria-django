from decimal import Decimal


PRODUCTOS_FLORES_CALI = (
    {
        "slug": "bouquet-hortensias-lirios",
        "nombre": "Bouquet de hortensias y lirios",
        "categoria": "Flores mixtas",
        "precio": Decimal("150000"),
        "descripcion": "Una composición colorida de hortensias, lirios, margaritas y rosas con follaje.",
        "imagen": "/static/usuarios/images/florescali/1029.webp",
        "alt": "Bouquet con hortensias, lirios, margaritas y rosas",
    },
    {
        "slug": "rosas-lirios",
        "nombre": "Rosas y lirios",
        "categoria": "Rosas y lirios",
        "precio": Decimal("120000"),
        "descripcion": "Rosas y lirios acompañados de follaje y chocolates en una presentación para regalar.",
        "imagen": "/static/usuarios/images/florescali/1028.webp",
        "alt": "Arreglo de rosas y lirios con chocolates",
    },
    {
        "slug": "rosas-hortensias-azules",
        "nombre": "Rosas con hortensias azules",
        "categoria": "Rosas y hortensias",
        "precio": Decimal("160000"),
        "descripcion": "Doce rosas se combinan con hortensias azules y follaje en un bouquet decorativo.",
        "imagen": "/static/usuarios/images/florescali/1027.webp",
        "alt": "Bouquet de rosas con hortensias azules",
    },
    {
        "slug": "rosas-girasoles",
        "nombre": "Rosas y girasoles",
        "categoria": "Rosas y girasoles",
        "precio": Decimal("200000"),
        "descripcion": "Un bouquet de 24 rosas y dos girasoles que mezcla tonos cálidos y violetas.",
        "imagen": "/static/usuarios/images/florescali/1026.webp",
        "alt": "Bouquet de rosas y girasoles",
    },
    {
        "slug": "ramo-mini-ternura",
        "nombre": "Ramo pequeño de rosas y girasol",
        "categoria": "Rosas y girasoles",
        "precio": Decimal("80000"),
        "descripcion": "Un detalle compacto con dos rosas, un girasol y un pequeño peluche.",
        "imagen": "/static/usuarios/images/florescali/1025.webp",
        "alt": "Ramo pequeño de rosas y girasol con peluche",
    },
    {
        "slug": "cilindro-floral-globos",
        "nombre": "Cilindro floral con globos",
        "categoria": "Flores mixtas",
        "precio": Decimal("260000"),
        "descripcion": "Hortensias, rosas y margaritas en una base cilíndrica con globos decorativos.",
        "imagen": "/static/usuarios/images/florescali/1024.webp",
        "alt": "Arreglo de hortensias, rosas y margaritas con globos",
    },
    {
        "slug": "arreglo-cumpleanos",
        "nombre": "Arreglo floral de cumpleaños",
        "categoria": "Cumpleaños",
        "precio": Decimal("230000"),
        "descripcion": "Rosas, lirios y claveles en una composición alegre con globos de cumpleaños.",
        "imagen": "/static/usuarios/images/florescali/1023.webp",
        "alt": "Arreglo floral de cumpleaños con rosas, lirios y claveles",
    },
    {
        "slug": "cofre-rosas-chocolates",
        "nombre": "Cofre de rosas y chocolates",
        "categoria": "Rosas y chocolates",
        "precio": Decimal("420000"),
        "descripcion": "Un cofre con 25 rosas, chocolates y detalles decorativos para obsequiar.",
        "imagen": "/static/usuarios/images/florescali/1022.webp",
        "alt": "Cofre floral con rosas y chocolates",
    },
    {
        "slug": "bouquet-graduacion",
        "nombre": "Bouquet para graduación",
        "categoria": "Graduación",
        "precio": Decimal("220000"),
        "descripcion": "Rosas y gerberas acompañadas de detalles alusivos a una graduación.",
        "imagen": "/static/usuarios/images/florescali/1021.webp",
        "alt": "Bouquet de rosas y gerberas para graduación",
    },
    {
        "slug": "hortensias-rosas-chocolates",
        "nombre": "Hortensias, rosas y chocolates",
        "categoria": "Rosas y hortensias",
        "precio": Decimal("150000"),
        "descripcion": "Hortensias y seis rosas con follaje, chocolates y un globo pequeño.",
        "imagen": "/static/usuarios/images/florescali/1020.webp",
        "alt": "Bouquet de hortensias y rosas con chocolates",
    },
)

PRODUCTOS_ANTERIORES = (
    {
        "slug": "rosa-roja",
        "nombre": "Rosa Roja",
        "categoria": "Rosas",
        "precio": Decimal("12000"),
        "descripcion": "Rosas intensas y románticas para expresar amor, pasión y complicidad.",
        "imagen": "https://images.unsplash.com/photo-1525310072745-f49212b5ac6d?auto=format&fit=crop&w=900&q=80",
        "alt": "Rosas rojas en un arreglo floral",
    },
    {
        "slug": "ramo-tulipanes",
        "nombre": "Ramo de Tulipanes",
        "categoria": "Tulipanes",
        "precio": Decimal("18000"),
        "descripcion": "Tulipanes frescos y coloridos ideales para alegrar un día especial.",
        "imagen": "https://images.unsplash.com/photo-1468327768560-75b778cbb551?auto=format&fit=crop&w=900&q=80",
        "alt": "Ramo de tulipanes de colores",
    },
    {
        "slug": "orquidea-blanca",
        "nombre": "Orquídea Blanca",
        "categoria": "Orquídeas",
        "precio": Decimal("22000"),
        "descripcion": "Elegancia y sofisticación para momentos formales y regalos muy especiales.",
        "imagen": "https://images.unsplash.com/photo-1526047932273-341f2a7631f9?auto=format&fit=crop&w=900&q=80",
        "alt": "Orquídea blanca en flor",
    },
    {
        "slug": "lirio-del-valle",
        "nombre": "Lirio del Valle",
        "categoria": "Lirios",
        "precio": Decimal("16500"),
        "descripcion": "Fragancia suave y apariencia delicada para ocasiones sensibles y emotivas.",
        "imagen": "https://images.unsplash.com/photo-1501004318641-b39e6451bec6?auto=format&fit=crop&w=900&q=80",
        "alt": "Flores de lirio en un arreglo",
    },
)

PRODUCTOS = PRODUCTOS_FLORES_CALI + PRODUCTOS_ANTERIORES

PRODUCTOS_POR_SLUG = {producto["slug"]: producto for producto in PRODUCTOS}

RECOMENDACIONES = (
    {
        "ocasion": "Aniversario",
        "categoria": "Rosas y chocolates",
        "criterio": "El cofre de rosas y chocolates es una opción para celebrar en pareja.",
    },
    {
        "ocasion": "Cumpleaños",
        "categoria": "Cumpleaños",
        "criterio": "El catálogo incluye un arreglo pensado para una celebración de cumpleaños.",
    },
    {
        "ocasion": "Agradecimiento",
        "categoria": "Rosas y lirios",
        "criterio": "Las rosas y los lirios forman una combinación floral para obsequiar.",
    },
    {
        "ocasion": "Graduación",
        "categoria": "Graduación",
        "criterio": "El bouquet de rosas y gerberas incorpora detalles para celebrar un logro.",
    },
)


def formato_cop(valor):
    return f"${int(valor):,}".replace(",", ".")


def producto_para_vista(producto):
    stock = producto.get("stock")
    if stock is None:
        disponibilidad = "Existencia por confirmar"
    elif stock == 0:
        disponibilidad = "Agotada"
    elif stock <= 5:
        disponibilidad = f"Últimas {stock} unidades"
    else:
        disponibilidad = "Disponible"
    return {
        **producto,
        "precio_formateado": formato_cop(producto["precio"]),
        "disponibilidad": disponibilidad,
    }
