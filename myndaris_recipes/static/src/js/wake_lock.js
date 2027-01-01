/** Keeps the screen on while it is active. The browser releases it when the page is hidden, and here it is asked again. */
export class ScreenLock {
    /** @param {(isOn: boolean) => void} onChange */
    constructor(onChange) {
        this.onChange = onChange;
        this.isWanted = false;
        this.sentinel = null;
        this.onVisibilityChange = () => {
            if (this.isWanted && document.visibilityState === "visible") {
                this.request();
            }
        };
    }

    start() {
        this.isWanted = true;
        document.addEventListener("visibilitychange", this.onVisibilityChange);
        return this.request();
    }

    stop() {
        this.isWanted = false;
        document.removeEventListener("visibilitychange", this.onVisibilityChange);
        this.sentinel?.release().catch(() => {});
        this.sentinel = null;
    }

    async request() {
        let sentinel = null;
        try {
            sentinel = await navigator.wakeLock.request("screen");
        } catch {
            // Old browser, page without HTTPS or battery saver: the visitor is told about it.
        }
        if (!this.isWanted) {
            sentinel?.release().catch(() => {});
            return;
        }
        this.sentinel = sentinel;
        sentinel?.addEventListener("release", () => {
            // The system can also release it, for example with low battery.
            if (this.isWanted && this.sentinel === sentinel) {
                this.sentinel = null;
                this.onChange(false);
            }
        });
        this.onChange(Boolean(sentinel));
    }
}
