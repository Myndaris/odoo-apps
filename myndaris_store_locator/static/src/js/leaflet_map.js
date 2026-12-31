import { loadCSS, loadJS } from "@web/core/assets";

const LIBRARY = "/myndaris_store_locator/static/lib/leaflet";
const PIN = `<svg viewBox="0 0 30 40" width="30" height="40" aria-hidden="true">
    <path d="M15 1C7.3 1 1 7.2 1 14.9 1 25.3 15 39 15 39s14-13.7 14-24.1C29 7.2 22.7 1 15 1z"/>
    <circle cx="15" cy="15" r="5.5"/>
</svg>`;

function link(text, url) {
    if (!url) {
        const span = document.createElement("span");
        span.textContent = text;
        return span.outerHTML;
    }
    const a = document.createElement("a");
    a.textContent = text;
    a.href = url;
    a.target = "_blank";
    a.rel = "noopener";
    return a.outerHTML;
}

/**
 * Create a Leaflet map with the images of the chosen service and its credits, that stay always visible.
 * Leaflet is served by this same Odoo, and only when a map is going to be shown.
 *
 * @param {HTMLElement} el
 * @param {Object} settings
 * @param {string} settings.tileUrl
 * @param {Array} settings.credits pairs of text and link
 * @param {string} settings.zoomIn
 * @param {string} settings.zoomOut
 */
export async function createMap(el, { tileUrl, credits, zoomIn, zoomOut }) {
    await Promise.all([loadJS(`${LIBRARY}/leaflet.js`), loadCSS(`${LIBRARY}/leaflet.css`)]);
    const L = window.L;
    const animated = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const map = L.map(el, {
        zoomControl: false,
        scrollWheelZoom: false,
        worldCopyJump: true,
        fadeAnimation: animated,
        markerZoomAnimation: animated,
        zoomAnimation: animated,
        minZoom: 2,
        maxZoom: 18,
    });
    L.control.zoom({ zoomInTitle: zoomIn, zoomOutTitle: zoomOut }).addTo(map);
    map.attributionControl.setPrefix(link("Leaflet", "https://leafletjs.com"));
    L.tileLayer(tileUrl, {
        maxZoom: 18,
        attribution: credits.map(([text, url]) => link(text, url)).join(" | "),
        // The service only receives the address of the website, not the page. OpenStreetMap asks for it.
        referrerPolicy: "strict-origin-when-cross-origin",
    }).addTo(map);
    // The wheel scrolls the page until the map is used.
    map.on("click dragstart", () => map.scrollWheelZoom.enable());
    map.on("mouseout", () => map.scrollWheelZoom.disable());
    return map;
}

export function createPin(options = {}) {
    return window.L.divIcon({
        className: `o_myndaris_stores_pin ${options.className || ""}`,
        html: PIN,
        iconSize: [30, 40],
        iconAnchor: [15, 39],
        popupAnchor: [0, -36],
    });
}
