import { registry } from "@web/core/registry";
import { KanbanController } from "@web/views/kanban/kanban_controller";
import { kanbanView } from "@web/views/kanban/kanban_view";
import { ListController } from "@web/views/list/list_controller";
import { listView } from "@web/views/list/list_view";
import { DownloadsUploadButton } from "./upload_button";

export class DownloadsListController extends ListController {
    static components = { ...ListController.components, DownloadsUploadButton };
}

export class DownloadsKanbanController extends KanbanController {
    static components = { ...KanbanController.components, DownloadsUploadButton };
}

registry.category("views").add("myndaris_downloads_list", {
    ...listView,
    Controller: DownloadsListController,
    buttonTemplate: "myndaris_downloads.ListButtons",
});

registry.category("views").add("myndaris_downloads_kanban", {
    ...kanbanView,
    Controller: DownloadsKanbanController,
    buttonTemplate: "myndaris_downloads.KanbanButtons",
});
