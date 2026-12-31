import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";
import { useLayoutEffect } from "@web/owl2/utils";
import { Component, onWillUnmount, proxy, signal, useProps } from "@odoo/owl";
import { createMap, createPin } from "@myndaris_store_locator/js/leaflet_map";

/** Return the latitude and longitude of texts such as "40.416775, -3.703790", or null. */
function parsePosition(text) {
    const match = /^\(?\s*([+-]?\d{1,3}(?:[.,]\d+)?)\s*(?:[,;]\s*|\s+)([+-]?\d{1,3}(?:[.,]\d+)?)\s*\)?$/.exec(
        (text || "").trim()
    );
    const position = match && [match[1], match[2]].map((number) => Number(number.replace(",", ".")));
    return position && Math.abs(position[0]) <= 90 && Math.abs(position[1]) <= 180 ? position : null;
}

/** Map to choose the position of a store with a click. It is loaded only when the user asks for it. */
export class PositionPicker extends Component {
    static template = "myndaris_store_locator.PositionPicker";
    props = useProps({ ...standardWidgetProps });

    mapRef = signal.ref();

    setup() {
        this.orm = useService("orm");
        this.notification = useService("notification");
        this.state = proxy({ open: false, locating: false });
        useLayoutEffect(
            () => this.showPosition(),
            () => [this.props.record.data.position]
        );
        onWillUnmount(() => this.map?.remove());
    }

    get position() {
        return parsePosition(this.props.record.data.position);
    }

    setPosition(latitude, longitude) {
        this.props.record.update({ position: `${latitude.toFixed(6)}, ${longitude.toFixed(6)}` });
    }

    async openMap() {
        this.state.open = true;
        const settings = await this.orm.call("myndaris.store", "get_map_settings", [
            this.props.record.data.website_id?.id || false,
        ]);
        let map;
        try {
            map = await createMap(this.mapRef(), {
                tileUrl: settings.tile_url,
                credits: settings.credits,
                zoomIn: _t("Zoom in"),
                zoomOut: _t("Zoom out"),
            });
        } catch {
            this.state.open = false;
            this.notification.add(_t("The map could not be loaded. Check your connection and try again."), {
                type: "danger",
            });
            return;
        }
        this.map = map;
        this.marker = window.L.marker([0, 0], { icon: createPin(), draggable: true, title: _t("Drag to correct") });
        this.marker.on("dragend", () => {
            const { lat, lng } = this.marker.getLatLng().wrap();
            this.setPosition(lat, lng);
        });
        map.on("click", (ev) => {
            const { lat, lng } = ev.latlng.wrap();
            this.setPosition(lat, lng);
        });
        if (!this.position) {
            await this.showOtherStores();
        }
        this.showPosition();
    }

    /** Start near the other stores: the new one is probably in the same area. */
    async showOtherStores() {
        const stores = await this.orm.searchRead(
            "myndaris.store",
            ["|", ["latitude", "!=", 0], ["longitude", "!=", 0]],
            ["latitude", "longitude"],
            { limit: 100 }
        );
        if (stores.length) {
            this.map.fitBounds(
                stores.map((store) => [store.latitude, store.longitude]),
                { padding: [30, 30], maxZoom: 13, animate: false }
            );
        } else {
            this.map.setView([30, 0], 2);
        }
    }

    showPosition() {
        if (!this.map) {
            return;
        }
        if (!this.position) {
            this.marker.remove();
            return;
        }
        this.marker.setLatLng(this.position).addTo(this.map);
        if (!this.map._loaded || !this.map.getBounds().contains(this.position)) {
            this.map.setView(this.position, 16, { animate: false });
        }
    }

    useMyPosition() {
        const onError = () => {
            this.state.locating = false;
            this.notification.add(_t("Your browser did not share your position. Allow it for this website and try again."), {
                type: "warning",
            });
        };
        if (!navigator.geolocation) {
            onError();
            return;
        }
        this.state.locating = true;
        navigator.geolocation.getCurrentPosition(
            ({ coords }) => {
                this.state.locating = false;
                this.setPosition(coords.latitude, coords.longitude);
            },
            onError,
            { enableHighAccuracy: true, timeout: 15000 }
        );
    }
}

registry.category("view_widgets").add("myndaris_position_picker", {
    component: PositionPicker,
    fieldDependencies: [{ name: "position", type: "char" }],
});
