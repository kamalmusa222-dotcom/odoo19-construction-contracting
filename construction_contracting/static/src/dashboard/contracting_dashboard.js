import { Component, onWillStart, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { formatFloat } from "@web/core/utils/numbers";
import { useService } from "@web/core/utils/hooks";
import { Layout } from "@web/search/layout";

export class ContractingDashboard extends Component {
    static template = "construction_contracting.Dashboard";
    static components = { Layout };
    static props = ["*"];

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = useState({ data: null, loading: true });
        onWillStart(() => this.load());
    }

    async load() {
        this.state.loading = true;
        this.state.data = await this.orm.call("contracting.project", "get_dashboard_data", []);
        this.state.loading = false;
    }

    money(value) {
        const cur = this.state.data.currency;
        const amount = formatFloat(value || 0, { digits: [16, 0] });
        return cur.position === "before" ? `${cur.symbol} ${amount}` : `${amount} ${cur.symbol}`;
    }

    pct(value) {
        return `${formatFloat(value || 0, { digits: [16, 1] })}%`;
    }

    get maxCost() {
        return Math.max(1, ...this.state.data.costs.map((c) => c.amount));
    }

    get collectionRate() {
        const k = this.state.data.kpis;
        return k.invoiced ? (k.collected / k.invoiced) * 100 : 0;
    }

    statusLabel(status) {
        return {
            on_track: _t("On Track"),
            at_risk: _t("At Risk"),
            delayed: _t("Delayed"),
            done: _t("Completed"),
        }[status];
    }

    openProject(id) {
        this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "contracting.project",
            res_id: id,
            views: [[false, "form"]],
        });
    }

    openAction(xmlId, context = {}) {
        this.action.doAction(xmlId, { additionalContext: context });
    }

    openPending(model, name) {
        this.action.doAction({
            type: "ir.actions.act_window",
            name,
            res_model: model,
            views: [[false, "list"], [false, "form"]],
            domain: [["state", "=", "submitted"]],
        });
    }
}

registry.category("actions").add("construction_contracting.dashboard", ContractingDashboard);
