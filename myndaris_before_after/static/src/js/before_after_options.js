import { patch } from "@web/core/utils/patch";
import { MediaDialog } from "@web_editor/components/media_dialog/media_dialog";
import options from "@web_editor/js/editor/snippets.options";
import { Wysiwyg } from "@web_editor/js/wysiwyg/wysiwyg";

const GALLERY = ".s_myndaris_before_after_gallery";
const PHOTO = ".o_myndaris_ba_photo";
const CREDIT = ".o_myndaris_ba_credit";
const POSITION = "--o_myndaris_ba_position";

/**
 * A new photo that comes without a description takes the one of the photo that it replaces. From then on that
 * text belongs to the place ("before" or "after"), not to the photo.
 */
function keepDescription(photoEls, oldPhotoEl) {
    for (const photoEl of photoEls) {
        photoEl.dataset.myndarisBaAlt = (photoEl.alt ? oldPhotoEl.dataset.myndarisBaAlt : oldPhotoEl.alt) || "";
        photoEl.alt = photoEl.alt || photoEl.dataset.myndarisBaAlt;
    }
}

class PhotoDialog extends MediaDialog {
    async renderMedia() {
        const photoEls = await super.renderMedia(...arguments);
        keepDescription(photoEls, this.props.media);
        return photoEls;
    }
}

/**
 * A comparison has only images. The buttons of its options, the one of Odoo and the double click come here.
 */
patch(Wysiwyg.prototype, {
    openMediaDialog(params = {}) {
        if (params.node?.matches?.(PHOTO)) {
            params = { ...params, onlyImages: true, MediaDialog: PhotoDialog };
        }
        return super.openMediaDialog(params);
    },
});

options.registry.MyndarisBeforeAfterPhotos = options.Class.extend({
    //--------------------------------------------------------------------------
    // Options
    //--------------------------------------------------------------------------

    /**
     * Choose another photo.
     *
     * @see this.selectClass for parameters
     */
    async replacePhoto(previewMode, widgetValue, params) {
        const photoEl = this.$target[0].querySelector(`.o_myndaris_ba_${widgetValue}`);
        if (!photoEl) {
            return;
        }
        // The dialog needs a selection to come back to.
        const selection = this.ownerDocument.getSelection();
        if (!selection.rangeCount) {
            const range = this.ownerDocument.createRange();
            range.selectNodeContents(photoEl);
            selection.addRange(range);
        }
        await this.options.wysiwyg.openMediaDialog({ node: photoEl });
    },
    /**
     * Exchange the photos. The one of before is always the first, also for the screen readers.
     *
     * @see this.selectClass for parameters
     */
    swapPhotos(previewMode, widgetValue, params) {
        const beforeEl = this.$target[0].querySelector(".o_myndaris_ba_before");
        const afterEl = this.$target[0].querySelector(".o_myndaris_ba_after");
        if (!beforeEl || !afterEl) {
            return;
        }
        beforeEl.classList.replace("o_myndaris_ba_before", "o_myndaris_ba_after");
        afterEl.classList.replace("o_myndaris_ba_after", "o_myndaris_ba_before");
        // A description that belongs to the place stays there. The one of a photo goes with it.
        const photoEls = [beforeEl, afterEl];
        const toRename = photoEls.filter((photoEl) => photoEl.alt === photoEl.dataset.myndarisBaAlt);
        const descriptions = photoEls.map((photoEl) => photoEl.dataset.myndarisBaAlt || "");
        photoEls.forEach((photoEl, index) => (photoEl.dataset.myndarisBaAlt = descriptions[1 - index]));
        toRename.forEach((photoEl) => (photoEl.alt = photoEl.dataset.myndarisBaAlt));
        // A photo can be inside a link.
        const getItemEl = (photoEl) => (photoEl.parentElement.matches("a") ? photoEl.parentElement : photoEl);
        getItemEl(beforeEl).before(getItemEl(afterEl));
    },
    /**
     * @see this.selectClass for parameters
     */
    startPosition(previewMode, widgetValue, params) {
        this.$target[0].style.setProperty(POSITION, widgetValue);
    },

    //--------------------------------------------------------------------------
    // Private
    //--------------------------------------------------------------------------

    /**
     * @override
     */
    _computeWidgetState(methodName, params) {
        switch (methodName) {
            case "replacePhoto":
            case "swapPhotos":
                return "";
            case "startPosition":
                return this.$target[0].style.getPropertyValue(POSITION).trim() || "50%";
        }
        return this._super(...arguments);
    },
});

/**
 * The credit is shown once per page, in the last block where it was switched on.
 */
options.registry.MyndarisBeforeAfterCredit = options.Class.extend({
    /**
     * A block that was saved with its credit can be dropped in a page that already has one.
     *
     * @override
     */
    async onBuilt() {
        await this._super(...arguments);
        const creditEl = this.$target[0].querySelector(CREDIT);
        const creditEls = this.$target[0].closest("#wrapwrap")?.querySelectorAll(CREDIT) || [];
        if (creditEl && creditEls.length > 1) {
            creditEl.remove();
        }
    },
    /**
     * Duplicating a block must not duplicate its credit.
     *
     * @override
     */
    onClone() {
        this._super(...arguments);
        this.$target[0].querySelector(CREDIT)?.remove();
    },

    //--------------------------------------------------------------------------
    // Options
    //--------------------------------------------------------------------------

    /**
     * @see this.selectClass for parameters
     */
    showCredit(previewMode, widgetValue, params) {
        if (!widgetValue) {
            this.$target[0].querySelector(CREDIT)?.remove();
            return;
        }
        this.$target[0].closest("#wrapwrap")?.querySelectorAll(CREDIT).forEach((el) => el.remove());
        const creditEl = document.createElement("div");
        creditEl.className = "o_myndaris_ba_credit o_not_editable";
        const linkEl = document.createElement("a");
        linkEl.href = "https://myndaris.com/";
        linkEl.target = "_blank";
        linkEl.rel = "nofollow noopener";
        linkEl.textContent = "Powered by Myndaris";
        creditEl.append(linkEl);
        const containerEl = this.$target.is(GALLERY) && this.$target[0].querySelector(":scope > div");
        (containerEl || this.$target[0]).append(creditEl);
    },

    //--------------------------------------------------------------------------
    // Private
    //--------------------------------------------------------------------------

    /**
     * @override
     */
    _computeWidgetState(methodName, params) {
        if (methodName === "showCredit") {
            return this.$target[0].querySelector(CREDIT) ? "true" : "";
        }
        return this._super(...arguments);
    },
});
