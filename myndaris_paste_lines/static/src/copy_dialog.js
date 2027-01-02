import { Component, onMounted, useRef } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";

/** The lines as text, to copy them by hand when the browser does not allow to use the clipboard. */
export class CopyLinesDialog extends Component {
    static template = "myndaris_paste_lines.CopyLinesDialog";
    static components = { Dialog };
    static props = { close: Function, text: String };

    setup() {
        this.textRef = useRef("text");
        onMounted(() => this.textRef.el.select());
    }
}
