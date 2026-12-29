import { patch } from "@web/core/utils/patch";
import { MediaVideo } from "@website/interactions/video/media_video";

patch(MediaVideo.prototype, {
    /**
     * Odoo reads here the address of the video, to set it again each time the
     * pop-up that contains it is opened. If the video is waiting for the consent,
     * its frame only has an empty page: the address is the one kept by
     * consent_head.js.
     *
     * @override
     */
    start() {
        super.start(...arguments);
        const iframeEl = this.el.querySelector(":scope > iframe");
        if (iframeEl?.dataset.mccSrc) {
            this.iframeSrc = iframeEl.dataset.mccSrc;
        }
    },
});
