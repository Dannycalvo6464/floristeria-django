(() => {
    const containers = Array.from(document.querySelectorAll(".order-route-map"));
    const statusFor = (container) => document.getElementById(
        container.id.replace("route-map-", "route-status-"),
    );
    const showError = (container, message) => {
        const status = statusFor(container);
        if (status) {
            status.classList.add("order-route-error");
            status.textContent = message;
        }
    };

    if (!containers.length) {
        return;
    }

    window.gm_authFailure = () => {
        containers.forEach((container) => {
            showError(container, "Google Maps rechazó la clave configurada.");
        });
    };

    window.initFloresCaliDeliveryMaps = async () => {
        for (const container of containers) {
            try {
                const response = await fetch(container.dataset.routeUrl, {
                    headers: { Accept: "application/json" },
                });
                const route = await response.json();
                if (!response.ok) {
                    throw new Error(route.error || "No fue posible calcular la ruta.");
                }
                if (
                    typeof route.encoded_polyline !== "string"
                    || !Number.isFinite(route.distance_meters)
                    || !Number.isFinite(route.duration_seconds)
                ) {
                    throw new Error("Google Maps devolvió datos incompletos para la ruta.");
                }

                const path = google.maps.geometry.encoding.decodePath(
                    route.encoded_polyline,
                );
                if (path.length < 2) {
                    throw new Error("Google Maps no encontró una ruta para esta dirección.");
                }

                const map = new google.maps.Map(container, {
                    center: path[0],
                    zoom: 12,
                    mapTypeControl: false,
                    streetViewControl: false,
                    fullscreenControl: true,
                });
                new google.maps.Polyline({
                    path,
                    geodesic: true,
                    strokeColor: "#80505d",
                    strokeOpacity: 0.9,
                    strokeWeight: 5,
                    map,
                });
                const bounds = new google.maps.LatLngBounds();
                path.forEach((point) => bounds.extend(point));
                map.fitBounds(bounds, 36);
                new google.maps.Marker({ map, position: path[0], label: "O" });
                new google.maps.Marker({
                    map,
                    position: path[path.length - 1],
                    label: "D",
                });

                const kilometers = (route.distance_meters / 1000).toLocaleString(
                    "es-CO",
                    { maximumFractionDigits: 1 },
                );
                const minutes = Math.ceil(route.duration_seconds / 60);
                const status = statusFor(container);
                if (status) {
                    status.textContent = `Ruta estimada: ${kilometers} km · ${minutes} min. No es seguimiento GPS en vivo.`;
                }
            } catch (error) {
                showError(
                    container,
                    error instanceof Error
                        ? error.message
                        : "No fue posible cargar la ruta estimada.",
                );
            }
        }
    };

    const key = containers[0].dataset.mapKey;
    const script = document.createElement("script");
    script.src = `https://maps.googleapis.com/maps/api/js?key=${encodeURIComponent(key)}&libraries=geometry&callback=initFloresCaliDeliveryMaps`;
    script.async = true;
    script.onerror = () => {
        containers.forEach((container) => {
            showError(container, "No se pudo cargar el mapa de Google Maps.");
        });
    };
    document.head.appendChild(script);
})();
