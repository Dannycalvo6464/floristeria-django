(() => {
    const cards = Array.from(document.querySelectorAll(".order-route[data-route-url]"));

    cards.forEach(async (card) => {
        const status = card.querySelector(".order-route-status");
        const link = card.querySelector(".order-route-link");
        if (!status || !link) {
            return;
        }

        try {
            const response = await fetch(card.dataset.routeUrl, {
                headers: { Accept: "application/json" },
            });
            const result = await response.json();
            if (!response.ok) {
                throw new Error(result.error || "No fue posible preparar la ruta.");
            }

            const directionsUrl = new URL(result.directions_url);
            if (
                directionsUrl.protocol !== "https:"
                || directionsUrl.hostname !== "www.google.com"
                || !directionsUrl.pathname.startsWith("/maps/dir/")
            ) {
                throw new Error("Google Maps devolvió un enlace de ruta inválido.");
            }

            link.href = directionsUrl.href;
            link.hidden = false;
            status.textContent = "La ruta está lista. Se abrirá Google Maps al seleccionar el botón.";
        } catch (error) {
            status.classList.add("order-route-error");
            status.textContent = error instanceof Error
                ? error.message
                : "No fue posible preparar el enlace a la ruta.";
        }
    });
})();
