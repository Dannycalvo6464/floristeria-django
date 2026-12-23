import re
from urllib.parse import urlencode, urlsplit


class MapsDirectionsError(Exception):
    pass


def validate_google_maps_directions_url(url):
    if not isinstance(url, str) or not url.strip():
        raise MapsDirectionsError("El enlace de Google Maps está vacío.")

    url = url.strip()
    try:
        parsed_url = urlsplit(url)
    except ValueError as error:
        raise MapsDirectionsError("El enlace de Google Maps no es válido.") from error
    if (
        parsed_url.scheme != "https"
        or parsed_url.netloc.lower() != "www.google.com"
        or not parsed_url.path.startswith("/maps/dir/")
    ):
        raise MapsDirectionsError(
            "Usa un enlace HTTPS de indicaciones de www.google.com/maps/dir/."
        )
    return url


def format_maps_delivery_destination(direccion, comuna, ciudad, codigo_postal):
    direccion = direccion.strip()
    abreviaturas = (
        (r"\b(?:cra|cr)\.?(?=\s|$)", "Carrera"),
        (r"\b(?:cl|cll)\.?(?=\s|$)", "Calle"),
        (r"\bav\.?(?=\s|$)", "Avenida"),
        (r"\bdg\.?(?=\s|$)", "Diagonal"),
        (r"\btv\.?(?=\s|$)", "Transversal"),
        (r"\bnte\.?(?=\s|$)", "Norte"),
    )
    for patron, nombre_completo in abreviaturas:
        direccion = re.sub(patron, nombre_completo, direccion, flags=re.IGNORECASE)
    tipos_via = (
        (r"carrera|cra\.?|cr\.?", "Carrera"),
        (r"calle|cll\.?|cl\.?", "Calle"),
        (r"avenida|av\.?", "Avenida"),
        (r"diagonal|dg\.?", "Diagonal"),
        (r"transversal|tv\.?", "Transversal"),
    )
    orientaciones = {
        "n": "Norte",
        "s": "Sur",
        "e": "Este",
        "o": "Oeste",
    }
    for tipo_patron, nombre_tipo in tipos_via:
        direccion = re.sub(r"\s*#\s*", " #", direccion).strip()
        direccion = re.sub(
            rf"\b(?:{tipo_patron})\s*(\d+)\s*([nseo])(?=#|\b)",
            lambda match: (
                f"{nombre_tipo} {match.group(1)} "
                f"{orientaciones[match.group(2).lower()]}"
            ),
            direccion,
            flags=re.IGNORECASE,
        )
    direccion = re.sub(
        r"#\s*(\d+)\s*([NSEW])\s*-?\s*(\d+)\b",
        lambda match: f"#{match.group(1)}{match.group(2).upper()}-{match.group(3)}",
        direccion,
        flags=re.IGNORECASE,
    )

    comuna = comuna.strip()
    if not re.match(r"\Acomuna\b", comuna, flags=re.IGNORECASE):
        comuna = f"Comuna {comuna}"

    ciudad = ciudad.strip()
    if "valle del cauca" not in ciudad.casefold():
        ciudad = f"{ciudad}, Valle del Cauca"

    return (
        f"{direccion}, {comuna}, {ciudad}, Colombia, "
        f"código postal {codigo_postal.strip()}"
    )


def build_maps_directions_url(origin, destination):
    if not isinstance(origin, str) or not origin.strip():
        raise MapsDirectionsError("Falta configurar el origen aproximado de la ruta.")
    if not isinstance(destination, str) or not destination.strip():
        raise MapsDirectionsError("Falta la dirección de destino para la ruta.")

    query = urlencode(
        {
            "api": "1",
            "origin": origin.strip(),
            "destination": destination.strip(),
            "travelmode": "driving",
        }
    )
    return f"https://www.google.com/maps/dir/?{query}"
