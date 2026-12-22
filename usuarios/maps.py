import json
import math
from decimal import Decimal, InvalidOperation
from urllib.error import HTTPError
from urllib.request import Request, urlopen


class GoogleMapsError(Exception):
    pass


def compute_route(origin, destination, api_key):
    if not origin:
        raise GoogleMapsError("Falta configurar el origen de despacho de Google Maps.")
    if not api_key:
        raise GoogleMapsError("Falta configurar la clave de Google Maps Routes API.")

    url = "https://routes.googleapis.com/directions/v2:computeRoutes"
    payload = {
        "origin": {"address": origin},
        "destination": {"address": destination},
        "travelMode": "DRIVE",
        "routingPreference": "TRAFFIC_UNAWARE",
        "languageCode": "es",
        "units": "METRIC",
    }
    request = Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-Goog-Api-Key": api_key,
            "X-Goog-FieldMask": (
                "routes.distanceMeters,routes.duration,"
                "routes.polyline.encodedPolyline"
            ),
        },
        method="POST",
    )

    try:
        with urlopen(request, timeout=10) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        raise GoogleMapsError(
            f"Google Maps no pudo calcular la ruta (HTTP {error.code})."
        ) from error
    except OSError as error:
        raise GoogleMapsError(
            "No se pudo conectar con Google Maps para calcular la ruta."
        ) from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise GoogleMapsError(
            "Google Maps no devolvió una respuesta válida para la ruta."
        ) from error

    if not isinstance(result, dict):
        raise GoogleMapsError("Google Maps devolvió una respuesta inválida para la ruta.")
    routes = result.get("routes")
    if not isinstance(routes, list) or not routes:
        raise GoogleMapsError("Google Maps no encontró una ruta para esta dirección.")

    route = routes[0]
    if not isinstance(route, dict):
        raise GoogleMapsError("Google Maps devolvió datos incompletos para la ruta.")
    polyline_data = route.get("polyline")
    if not isinstance(polyline_data, dict):
        raise GoogleMapsError("Google Maps devolvió datos incompletos para la ruta.")
    polyline = polyline_data.get("encodedPolyline")
    distance_meters = route.get("distanceMeters")
    duration = route.get("duration")
    if (
        not isinstance(polyline, str)
        or not polyline
        or not isinstance(distance_meters, int)
        or isinstance(distance_meters, bool)
        or not isinstance(duration, str)
        or not duration.endswith("s")
    ):
        raise GoogleMapsError("Google Maps devolvió datos incompletos para la ruta.")

    try:
        duration_seconds = math.ceil(Decimal(duration[:-1]))
    except (InvalidOperation, OverflowError, ValueError) as error:
        raise GoogleMapsError("Google Maps devolvió una duración inválida.") from error
    if distance_meters < 0 or duration_seconds < 0:
        raise GoogleMapsError("Google Maps devolvió medidas inválidas para la ruta.")

    return {
        "encoded_polyline": polyline,
        "distance_meters": distance_meters,
        "duration_seconds": duration_seconds,
    }
