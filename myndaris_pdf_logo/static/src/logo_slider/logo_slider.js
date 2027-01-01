import { Component, t, useProps } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { standardFieldProps } from "@web/views/fields/standard_field_props";

/** Millimeters chosen with a slider or written in the box beside it. */
export class MyndarisLogoSlider extends Component {
    static template = "myndaris_pdf_logo.LogoSlider";
    props = useProps({
        ...standardFieldProps,
        min: t.number().optional(0),
        max: t.number().optional(100),
    });

    get value() {
        return this.props.record.data[this.props.name];
    }

    onInput(ev) {
        // Show the number while the slider moves: the preview is refreshed when it is released
        ev.target.nextElementSibling.value = ev.target.value;
    }

    onChange(ev) {
        const { min, max, name, record } = this.props;
        const number = Math.round(Number(ev.target.value)) || min;
        const value = Math.min(max, Math.max(min, number));
        ev.target.value = value;
        record.update({ [name]: value });
    }
}

registry.category("fields").add("myndaris_mm_slider", {
    component: MyndarisLogoSlider,
    displayName: _t("Millimeters slider"),
    supportedTypes: ["integer"],
    extractProps: ({ options }) => ({ min: options.min, max: options.max }),
});
