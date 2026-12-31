import { createMap, createPin } from "@myndaris_store_locator/js/leaflet_map";

const ACCEPTED_KEY = "myndaris_stores_map";
const TYPING_DELAY = 300;
const EARTH_RADIUS = { kilometer: 6371, mile: 3958.8 };

/** Compare texts without accents nor capital letters. */
function simplify(text) {
    return text
        .normalize("NFD")
        .replace(/\p{Diacritic}/gu, "")
        .toLowerCase();
}

function getDistance([lat1, lng1], [lat2, lng2], unit) {
    const rad = Math.PI / 180;
    const a =
        Math.sin(((lat2 - lat1) * rad) / 2) ** 2 +
        Math.cos(lat1 * rad) * Math.cos(lat2 * rad) * Math.sin(((lng2 - lng1) * rad) / 2) ** 2;
    return 2 * EARTH_RADIUS[unit] * Math.asin(Math.sqrt(a));
}

/**
 * List, search and map of the stores. Everything happens in the browser: neither the searches nor the
 * position of the visitor are sent to Odoo.
 */
export class StoreLocator {
    constructor(el) {
        this.el = el;
        this.unit = el.dataset.unit in EARTH_RADIUS ? el.dataset.unit : "kilometer";
        this.listEl = el.querySelector(".o_myndaris_stores_list");
        this.searchEl = el.querySelector(".o_myndaris_stores_search");
        this.nearEl = el.querySelector(".o_myndaris_stores_near");
        this.boxEl = el.querySelector(".o_myndaris_stores_map_box");
        this.stores = [...el.querySelectorAll(".o_myndaris_store")].map((storeEl) => ({
            el: storeEl,
            name: storeEl.dataset.name,
            search: simplify(storeEl.dataset.search || ""),
            services: (storeEl.dataset.services || "").split(" "),
            position: storeEl.dataset.position?.split(",").map(Number),
            visible: true,
        }));
        this.visitor = null;
        this.map = null;
        this.listeners = new AbortController();
        this.start();
    }

    destroy() {
        this.listeners.abort();
        clearTimeout(this.fitTimer);
        this.map?.remove();
        this.map = null;
    }

    listen(target, type, callback) {
        target?.addEventListener(type, callback, { signal: this.listeners.signal });
    }

    start() {
        this.serviceEls = [...this.el.querySelectorAll(".o_myndaris_stores_service")];
        this.listen(this.searchEl, "input", () => this.filter(TYPING_DELAY));
        this.listen(this.nearEl, "click", () => (this.visitor ? this.forgetVisitor() : this.locateVisitor()));
        for (const serviceEl of this.serviceEls) {
            this.listen(serviceEl, "click", () => {
                this.setPressed(serviceEl, serviceEl.getAttribute("aria-pressed") !== "true");
                this.filter();
            });
        }
        this.listen(this.el.querySelector(".o_myndaris_stores_reset"), "click", () => {
            this.searchEl.value = "";
            this.serviceEls.forEach((serviceEl) => this.setPressed(serviceEl, false));
            this.filter();
            this.searchEl.focus();
        });
        for (const store of this.stores) {
            this.listen(store.el.querySelector(".o_myndaris_store_show"), "click", () => this.showOnMap(store));
        }
        // The browser can keep the text of the search when the visitor comes back to the page.
        if (this.searchEl?.value) {
            this.filter();
        }
        if (this.boxEl) {
            this.listen(this.boxEl.querySelector(".o_myndaris_stores_accept"), "click", () => {
                this.rememberAnswer();
                this.loadMap({ focus: true });
            });
            if (this.boxEl.dataset.mode === "auto" || this.hasAccepted()) {
                this.loadMap();
            }
        }
        // The page brings the buttons disabled, so that nobody presses them before this moment.
        this.el
            .querySelectorAll(".o_myndaris_stores_near, .o_myndaris_stores_service, .o_myndaris_stores_accept")
            .forEach((buttonEl) => (buttonEl.disabled = false));
    }

    setPressed(el, pressed) {
        el.setAttribute("aria-pressed", pressed);
        el.classList.toggle("active", pressed);
    }

    // ---------------------------------------------------------
    // List
    // ---------------------------------------------------------

    /** @param {number} [mapDelay] milliseconds before moving the map */
    filter(mapDelay = 0) {
        const words = simplify(this.searchEl.value).split(/\s+/).filter(Boolean);
        const services = this.serviceEls
            .filter((serviceEl) => serviceEl.getAttribute("aria-pressed") === "true")
            .map((serviceEl) => serviceEl.dataset.service);
        let shown = 0;
        for (const store of this.stores) {
            store.visible =
                words.every((word) => store.search.includes(word)) &&
                services.every((service) => store.services.includes(service));
            store.el.classList.toggle("d-none", !store.visible);
            shown += store.visible;
        }
        this.el.querySelector("[data-count=shown]").textContent = shown;
        this.el.querySelector(".o_myndaris_stores_none").classList.toggle("d-none", shown > 0);
        this.updateMarkers(mapDelay);
    }

    setStatus(status) {
        for (const statusEl of this.el.querySelectorAll("[data-status]")) {
            statusEl.classList.toggle("d-none", statusEl.dataset.status !== status);
        }
    }

    locateVisitor() {
        if (!navigator.geolocation) {
            this.setStatus("unavailable");
            return;
        }
        this.setStatus("locating");
        this.nearEl.disabled = true;
        navigator.geolocation.getCurrentPosition(
            ({ coords }) => {
                if (this.listeners.signal.aborted) {
                    return;
                }
                this.nearEl.disabled = false;
                this.visitor = [coords.latitude, coords.longitude];
                this.setPressed(this.nearEl, true);
                this.setStatus("located");
                this.sort();
            },
            (error) => {
                this.nearEl.disabled = false;
                this.setStatus(error.code === error.PERMISSION_DENIED ? "denied" : "unavailable");
            },
            { timeout: 15000, maximumAge: 300000 }
        );
    }

    forgetVisitor() {
        this.visitor = null;
        this.setPressed(this.nearEl, false);
        this.setStatus();
        this.sort();
    }

    /** Order the list by distance, or as it was. Stores without position go to the end. */
    sort() {
        const format = new Intl.NumberFormat(document.documentElement.lang || undefined, {
            style: "unit",
            unit: this.unit,
            maximumFractionDigits: 1,
        });
        for (const store of this.stores) {
            store.distance =
                this.visitor && store.position
                    ? getDistance(this.visitor, store.position, this.unit)
                    : Infinity;
            const distanceEl = store.el.querySelector(".o_myndaris_store_distance");
            const known = Number.isFinite(store.distance);
            distanceEl.textContent = known ? format.format(store.distance) : "";
            distanceEl.classList.toggle("d-none", !known);
        }
        const stores = this.visitor
            ? [...this.stores].sort((a, b) => (a.distance === b.distance ? 0 : a.distance - b.distance))
            : this.stores;
        this.listEl.append(...stores.map((store) => store.el));
        this.updateMarkers();
    }

    // ---------------------------------------------------------
    // Map
    // ---------------------------------------------------------

    /** The answer is kept in this browser tab, so that it is not asked again in the page of each store. */
    rememberAnswer() {
        try {
            sessionStorage.setItem(ACCEPTED_KEY, this.boxEl.dataset.host);
        } catch {
            // Without storage, the question is made again.
        }
    }

    hasAccepted() {
        try {
            return sessionStorage.getItem(ACCEPTED_KEY) === this.boxEl.dataset.host;
        } catch {
            return false;
        }
    }

    async loadMap({ focus = false } = {}) {
        const mapEl = this.boxEl.querySelector(".o_myndaris_stores_map");
        const consentEl = this.boxEl.querySelector(".o_myndaris_stores_consent");
        const getLabel = (name) => this.boxEl.querySelector(`[data-label=${name}]`).textContent;
        consentEl.classList.add("d-none");
        mapEl.classList.remove("d-none");
        try {
            const map = await createMap(mapEl, {
                tileUrl: this.boxEl.dataset.tileUrl,
                credits: JSON.parse(this.boxEl.dataset.credits),
                zoomIn: getLabel("zoom-in"),
                zoomOut: getLabel("zoom-out"),
            });
            if (this.listeners.signal.aborted) {
                map.remove();
                return;
            }
            this.map = map;
        } catch {
            mapEl.classList.add("d-none");
            consentEl.classList.remove("d-none");
            this.boxEl.querySelector(".o_myndaris_stores_map_error").classList.remove("d-none");
            return;
        }
        for (const store of this.stores) {
            if (!store.position) {
                continue;
            }
            store.marker = window.L.marker(store.position, {
                icon: createPin(),
                title: store.name,
                keyboard: true,
            });
            if (this.listEl) {
                store.marker.bindPopup(() => this.createPopup(store));
                store.marker.on("popupopen", () => this.highlight(store));
            }
            store.el.querySelector(".o_myndaris_store_show")?.classList.remove("d-none");
        }
        this.visitorMarker = window.L.circleMarker([0, 0], {
            radius: 9,
            className: "o_myndaris_stores_visitor",
        }).bindTooltip(getLabel("visitor"));
        this.updateMarkers();
        if (focus) {
            mapEl.focus({ preventScroll: true });
        }
    }

    createPopup(store) {
        const popupEl = document.createElement("div");
        const nameEl = store.el.querySelector("h2 a").cloneNode(true);
        nameEl.className = "fw-bold";
        popupEl.append(nameEl, store.el.querySelector("address").cloneNode(true));
        const directionsEl = store.el.querySelector(".o_myndaris_store_directions");
        if (directionsEl) {
            popupEl.append(directionsEl.cloneNode(true));
        }
        return popupEl;
    }

    highlight(store) {
        for (const { el } of this.stores) {
            el.classList.toggle("o_myndaris_store_current", el === store.el);
        }
    }

    showOnMap(store) {
        this.boxEl.scrollIntoView({ block: "nearest" });
        this.map.setView(store.position, Math.max(this.map.getZoom(), 14), { animate: false });
        store.marker.openPopup();
    }

    /**
     * Show the stores of the list, and only them, in the map.
     *
     * @param {number} [mapDelay] milliseconds before moving the map. While the visitor types it waits, because
     *     every move asks the map service for more images.
     */
    updateMarkers(mapDelay = 0) {
        if (!this.map) {
            return;
        }
        for (const store of this.stores.filter((store) => store.marker)) {
            if (store.visible) {
                store.marker.addTo(this.map);
            } else {
                store.marker.remove();
            }
        }
        if (this.visitor) {
            this.visitorMarker.setLatLng(this.visitor).addTo(this.map);
        } else {
            this.visitorMarker.remove();
        }
        this.el.querySelector(".o_myndaris_stores_near_notice")?.classList.toggle("d-none", !this.visitor);
        clearTimeout(this.fitTimer);
        if (mapDelay) {
            this.fitTimer = setTimeout(() => this.fitMap(), mapDelay);
        } else {
            this.fitMap();
        }
    }

    /** Move the map to the stores of the list. With the same stores as the last time, it does not move. */
    fitMap() {
        const located = this.stores.filter((store) => store.marker && store.visible);
        let positions = located.map((store) => store.position);
        if (this.visitor) {
            // The visitor, the nearest store and others that are not much farther, instead of all of them.
            const nearest = located
                .sort((a, b) => a.distance - b.distance)
                .filter((store, index, stores) => index < 3 && store.distance <= 2 * stores[0].distance)
                .map((store) => store.position);
            positions = [this.visitor, ...nearest];
        }
        const area = JSON.stringify(positions);
        if (area === this.fittedArea) {
            return;
        }
        if (positions.length) {
            this.fittedArea = area;
            this.map.fitBounds(positions, {
                // The pins are over their position.
                paddingTopLeft: [40, 60],
                paddingBottomRight: [40, 30],
                maxZoom: 15,
                animate: false,
            });
        } else if (!this.map._loaded) {
            this.map.fitWorld();
        }
    }
}
