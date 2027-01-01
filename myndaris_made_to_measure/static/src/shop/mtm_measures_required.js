import { registry } from "@web/core/registry";
import { redirect } from "@web/core/utils/urls";

/**
 * A made-to-measure product can also be added from a button on any page or from the wishlist. The server refuses it
 * without its measures, and here the visitor goes to the page where they are entered.
 */
function measuresRequiredHandler(env, error, originalError) {
    const url = originalError?.data?.context?.mtm_url;
    if (!url) {
        return false;
    }
    error.event?.preventDefault();
    redirect(url);
    return true;
}

// Before the handler of Odoo that hides all the errors from the visitors
registry.category("error_handlers").add("mtmMeasuresRequired", measuresRequiredHandler, { sequence: -1 });
