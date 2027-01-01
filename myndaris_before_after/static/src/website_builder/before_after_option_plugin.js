import { BuilderAction } from "@html_builder/core/builder_action";
import { Plugin } from "@html_editor/plugin";
import { registry } from "@web/core/registry";

const COMPARISON = ".s_myndaris_before_after";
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

/**
 * Exchange the photos. The one of before is always the first, also for the screen readers.
 */
export class SwapPhotosAction extends BuilderAction {
    static id = "myndarisBeforeAfterSwap";

    apply({ editingElement }) {
        const beforeEl = editingElement.querySelector(".o_myndaris_ba_before");
        const afterEl = editingElement.querySelector(".o_myndaris_ba_after");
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
    }
}

export class StartPositionAction extends BuilderAction {
    static id = "myndarisBeforeAfterPosition";

    getValue({ editingElement }) {
        return editingElement.style.getPropertyValue(POSITION).trim() || "50%";
    }

    apply({ editingElement, value }) {
        editingElement.style.setProperty(POSITION, value);
    }
}

/**
 * The credit is shown once per page, in the last block where it was switched on.
 */
export class CreditAction extends BuilderAction {
    static id = "myndarisBeforeAfterCredit";

    isApplied({ editingElement }) {
        return !!editingElement.querySelector(CREDIT);
    }

    apply({ editingElement }) {
        this.editable.querySelectorAll(CREDIT).forEach((el) => el.remove());
        const creditEl = this.document.createElement("div");
        creditEl.className = "o_myndaris_ba_credit o_not_editable";
        const linkEl = this.document.createElement("a");
        linkEl.href = "https://myndaris.com/";
        linkEl.target = "_blank";
        linkEl.rel = "nofollow noopener";
        linkEl.textContent = "Powered by Myndaris";
        creditEl.append(linkEl);
        const containerEl = editingElement.matches(GALLERY) && editingElement.querySelector(":scope > div");
        (containerEl || editingElement).append(creditEl);
    }

    clean({ editingElement }) {
        editingElement.querySelector(CREDIT)?.remove();
    }
}

export class BeforeAfterOptionPlugin extends Plugin {
    static id = "myndarisBeforeAfterOption";
    resources = {
        builder_actions: {
            SwapPhotosAction,
            StartPositionAction,
            CreditAction,
        },
        // A comparison has only images.
        replace_media_dialog_params_processors: (params) =>
            params.node?.matches?.(PHOTO) ? { ...params, visibleTabs: ["IMAGES"] } : params,
        on_will_save_media_dialog_handlers: async (photoEls, { node }) => {
            if (node?.matches?.(PHOTO)) {
                keepDescription(photoEls, node);
            }
        },
        // Allow dropping the block in a column, next to a text.
        so_content_addition_selectors: [COMPARISON],
        clean_for_save_processors: this.removeRepeatedCredits.bind(this),
    };

    /**
     * Duplicating a block also duplicates its credit.
     */
    removeRepeatedCredits(rootEl) {
        [...rootEl.querySelectorAll(CREDIT)].slice(1).forEach((el) => el.remove());
        return rootEl;
    }
}

registry.category("website-plugins").add(BeforeAfterOptionPlugin.id, BeforeAfterOptionPlugin);
