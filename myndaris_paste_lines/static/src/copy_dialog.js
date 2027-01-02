import { Component, onMounted, signal, t, useProps } from "@odoo/owl";
import { Dialog } from "@web/core/dialog/dialog";

/** The lines as text, to copy them by hand when the browser does not allow to use the clipboard. */
export class CopyLinesDialog extends Component {
    static template = "myndaris_paste_lines.CopyLinesDialog";
    static components = { Dialog };
    props = useProps({ close: t.function(), text: t.string() });

    textRef = signal.ref();

    setup() {
        onMounted(() => this.textRef().select());
    }
}
