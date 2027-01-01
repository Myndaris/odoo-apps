import { registry } from "@web/core/registry";
import { KanbanRenderer } from "@web/views/kanban/kanban_renderer";
import { kanbanView } from "@web/views/kanban/kanban_view";
import { ListRenderer } from "@web/views/list/list_renderer";
import { listView } from "@web/views/list/list_view";
import { EmailControlHeader } from "./panel_header";

export class EmailControlListRenderer extends ListRenderer {
    static template = "myndaris_email_control.ListRenderer";
    static components = { ...ListRenderer.components, EmailControlHeader };
}

export class EmailControlKanbanRenderer extends KanbanRenderer {
    static template = "myndaris_email_control.KanbanRenderer";
    static components = { ...KanbanRenderer.components, EmailControlHeader };
}

registry.category("views").add("myndaris_email_control_list", { ...listView, Renderer: EmailControlListRenderer });
registry.category("views").add("myndaris_email_control_kanban", { ...kanbanView, Renderer: EmailControlKanbanRenderer });
