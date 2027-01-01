/** @odoo-module ignore **/
// The page works without this file. It adds the photo button, reduces the photos before sending them and
// copies the private link.
(() => {
    "use strict";

    const PHOTO_SIZE = 1600;

    /** Return a smaller copy of the photo, or the same file if the browser cannot read it. */
    async function reducePhoto(file) {
        try {
            const image = await createImageBitmap(file, { imageOrientation: "from-image" });
            const scale = Math.min(1, PHOTO_SIZE / Math.max(image.width, image.height));
            const canvas = document.createElement("canvas");
            canvas.width = Math.round(image.width * scale);
            canvas.height = Math.round(image.height * scale);
            const context = canvas.getContext("2d");
            context.fillStyle = "#fff";
            context.fillRect(0, 0, canvas.width, canvas.height);
            context.drawImage(image, 0, 0, canvas.width, canvas.height);
            image.close();
            const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.85));
            return blob ? new File([blob], "photo.jpg", { type: "image/jpeg" }) : file;
        } catch {
            return file;
        }
    }

    function startPhotos(field, sendButton) {
        const input = field.querySelector("input[type=file]");
        const list = field.querySelector(".o_issue_photo_list");
        const button = field.querySelector(".o_issue_photo_button");
        const template = field.querySelector(".o_issue_photo_template");
        const max = Number(field.dataset.max);
        let photos = [];

        const refresh = () => {
            const transfer = new DataTransfer();
            photos.forEach((photo) => transfer.items.add(photo.file));
            input.files = transfer.files;
            list.replaceChildren(...photos.map((photo) => photo.element));
            list.hidden = !photos.length;
            button.hidden = photos.length >= max;
        };

        const addPhoto = (file) => {
            const element = template.content.firstElementChild.cloneNode(true);
            const image = element.querySelector("img");
            const photo = { file, element };
            image.src = URL.createObjectURL(file);
            image.addEventListener("load", () => URL.revokeObjectURL(image.src), { once: true });
            element.querySelector("button").addEventListener("click", () => {
                photos = photos.filter((other) => other !== photo);
                refresh();
                button.focus();
            });
            photos.push(photo);
        };

        input.hidden = true;
        refresh();
        button.addEventListener("click", () => input.click());
        field.querySelector("label").addEventListener("click", (ev) => {
            ev.preventDefault();
            button.click();
        });
        input.addEventListener("change", async () => {
            const files = [...input.files].slice(0, max - photos.length);
            refresh();
            button.disabled = sendButton.disabled = true;
            for (const file of files) {
                addPhoto(await reducePhoto(file));
            }
            button.disabled = sendButton.disabled = false;
            refresh();
        });
    }

    function startForm(form) {
        const details = form.elements.details;
        const optional = form.querySelector("label[for=o_issue_details] .o_issue_optional");
        const refresh = () => {
            const isOther = form.querySelector("[name=problem]:checked")?.value === "other";
            details.required = isOther;
            optional.hidden = isOther;
        };
        form.addEventListener("change", refresh);
        refresh();

        const button = form.querySelector(".o_issue_button");
        form.addEventListener("submit", (ev) => {
            if (button.classList.contains("is-sending")) {
                ev.preventDefault();
                return;
            }
            button.classList.add("is-sending");
        });
        // The page comes back from the memory of the browser with the button as it was.
        window.addEventListener("pageshow", () => button.classList.remove("is-sending"));
        startPhotos(form.querySelector(".o_issue_photos"), button);
    }

    function startShare(block) {
        const address = new URL(location.href);
        address.searchParams.delete("sent");
        history.replaceState(null, "", address);
        block.hidden = false;
        block.querySelector("button").addEventListener("click", async () => {
            const url = address.href;
            if (navigator.share) {
                navigator.share({ title: document.title, url }).catch(() => {});
                return;
            }
            try {
                await navigator.clipboard.writeText(url);
                block.querySelector(".o_issue_copied").hidden = false;
            } catch {
                prompt(block.querySelector("button").textContent, url);
            }
        });
    }

    function start() {
        const form = document.querySelector("form.o_issue_form");
        const share = document.querySelector(".o_issue_share");
        if (form) {
            startForm(form);
        }
        if (share) {
            startShare(share);
        }
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", start);
    } else {
        start();
    }
})();
