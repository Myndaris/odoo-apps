import { Component, onWillUnmount, onWillUpdateProps, useProps } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { ConfirmationDialog } from "@web/core/confirmation_dialog/confirmation_dialog";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";
import { CopyLinesDialog } from "./copy_dialog";
import { PasteLinesDialog } from "./paste_dialog";

// Quantity, price and discount
const NUMBER_COLUMNS = [2, 4, 5];

/** Buttons over the lines of a document: paste, undo the last paste and copy. */
export class PasteLinesWidget extends Component {
    static template = "myndaris_paste_lines.PasteLinesWidget";
    props = useProps({ ...standardWidgetProps });

    setup() {
        this.orm = useService("orm");
        this.dialog = useService("dialog");
        this.notification = useService("notification");
        // The message with the "Undo" button is about one document: it goes away with it
        onWillUpdateProps((nextProps) => nextProps.record.resId !== this.props.record.resId && this.closeNotification?.());
        onWillUnmount(() => this.closeNotification?.());
    }

    get canPaste() {
        return !this.props.readonly && this.props.record.data.myndaris_paste_allowed;
    }

    get undoCount() {
        return this.canPaste ? this.props.record.data.myndaris_paste_count : 0;
    }

    get hasLines() {
        return this.props.record.data.order_line.count > 0;
    }

    /** Function to call the methods of the document that is shown now, also if another one is opened later. */
    getCall() {
        const { resModel, resId } = this.props.record;
        return (method, ...args) => this.orm.call(resModel, method, [[resId], ...args]);
    }

    async openPaste() {
        if (!(await this.props.record.save())) {
            return;
        }
        const call = this.getCall();
        const undo = this.getUndo(call);
        this.dialog.add(PasteLinesDialog, {
            info: await call("myndaris_paste_open"),
            call,
            onAdded: (result) => this.onAdded(result, () => undo(result.number)),
        });
    }

    async onAdded({ lines, texts, created }, undo) {
        await this.props.record.load();
        const messages = [_t("Lines added: %s", lines)];
        if (texts) {
            messages.push(_t("Sections and notes: %s", texts));
        }
        if (created) {
            messages.push(_t("New products: %s", created));
        }
        this.closeNotification?.();
        this.closeNotification = this.notification.add(messages.join(" · "), {
            type: "success",
            autocloseDelay: 10000,
            buttons: [{ name: _t("Undo"), onClick: undo }],
        });
    }

    confirmUndo() {
        const undo = this.getUndo(this.getCall());
        const number = this.props.record.data.myndaris_paste_last;
        this.dialog.add(ConfirmationDialog, {
            title: _t("Undo the last paste"),
            body: _t("The lines of the last paste will be deleted, with the changes you have made in them since then. Lines: %s", this.undoCount),
            confirmLabel: _t("Delete these lines"),
            confirm: () => undo(number),
            cancel: () => {},
        });
    }

    /** Function to undo a paste of the document that is shown now. */
    getUndo(call) {
        const { resId } = this.props.record;
        return async (number) => {
            this.closeNotification?.();
            if (this.props.record.resId === resId && !(await this.props.record.save())) {
                return;
            }
            const count = await call("myndaris_paste_undo", number);
            if (this.props.record.resId === resId) {
                await this.props.record.load();
            }
            this.notification.add(_t("Lines deleted: %s", count), { type: "info" });
        };
    }

    async copy() {
        if (!(await this.props.record.save())) {
            return;
        }
        const { header, rows } = await this.getCall()("myndaris_paste_copy");
        const table = [header, ...rows];
        const text = table.map((row) => row.map(quoteCell).join("\t")).join("\n");
        try {
            await browser.navigator.clipboard.write([
                new ClipboardItem({
                    "text/plain": new Blob([text], { type: "text/plain" }),
                    "text/html": new Blob([buildHtmlTable(table)], { type: "text/html" }),
                }),
            ]);
        } catch {
            // Browsers only give access to the clipboard in secure (https) addresses
            this.dialog.add(CopyLinesDialog, { text });
            return;
        }
        this.notification.add(_t("Lines copied: %s. Paste them in Excel, Google Sheets or an e-mail.", rows.length), { type: "success" });
    }
}

function quoteCell(value) {
    return /[\t\n"]/.test(value) ? `"${value.replaceAll('"', '""')}"` : value;
}

/** The format of Excel for texts keeps the zeros at the beginning of the codes. */
function buildHtmlTable(rows) {
    const table = document.createElement("table");
    for (const row of rows) {
        const line = table.insertRow();
        row.forEach((value, index) => {
            const cell = line.insertCell();
            cell.textContent = value;
            if (!NUMBER_COLUMNS.includes(index)) {
                cell.setAttribute("style", "mso-number-format:'\\@'");
            }
        });
    }
    return table.outerHTML;
}

export const pasteLinesWidget = {
    component: PasteLinesWidget,
    fieldDependencies: [
        { name: "myndaris_paste_allowed", type: "boolean" },
        { name: "myndaris_paste_count", type: "integer" },
        { name: "myndaris_paste_last", type: "integer" },
    ],
};

registry.category("view_widgets").add("myndaris_paste_lines", pasteLinesWidget);
