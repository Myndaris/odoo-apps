import { registry } from "@web/core/registry";
import { BusinessHours } from "./business_hours";

/**
 * In the website editor the hours are loaded once: they do not change while the page is edited.
 */
const BusinessHoursEdit = (I) =>
    class extends I {
        dynamicContent = {};

        planRefresh() {}
    };

registry
    .category("public.interactions.edit")
    .add("myndaris_business_hours.business_hours", {
        Interaction: BusinessHours,
        mixin: BusinessHoursEdit,
    });
