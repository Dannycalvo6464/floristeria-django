from urllib.parse import urlencode


class MapsDirectionsError(Exception):
    pass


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
