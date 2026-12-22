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
